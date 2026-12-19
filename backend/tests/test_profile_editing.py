import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import User
from app.security import CSRF_COOKIE_NAME


@pytest.fixture()
def prof_client(tmp_path):
    db_file = tmp_path / "profile_edit_test.db"
    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _pragma(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        pw = "StrongPassword!123"
        s1 = c.post(
            "/api/auth/setup",
            json={
                "name": "Alex Joseph",
                "email": "alex@example.com",
                "username": "alexj",
                "password": pw,
            },
        ).json()
        s2 = c.post(
            "/api/auth/step2/set-pin",
            json={"step_token": s1["step_token"], "pin": "2580", "confirm_pin": "2580"},
        ).json()
        c.post(
            "/api/auth/step3",
            json={"step_token": s2["step_token"], "password": pw},
        )
        c.headers.update({"X-CSRF-Token": c.cookies.get(CSRF_COOKIE_NAME, "")})
        db = TestingSessionLocal()
        try:
            yield c, db, pw
        finally:
            db.close()
    app.dependency_overrides.clear()


def test_profile_edit_validation_no_changes_and_combined_email(prof_client, monkeypatch):
    client, db, pw = prof_client
    alerts_sent = []
    otps_sent = []
    monkeypatch.setattr(
        "app.routers.auth.send_security_alert_email",
        lambda to_email, subj, body, **kw: alerts_sent.append((to_email, subj, body)) or True,
    )
    monkeypatch.setattr(
        "app.routers.auth.send_otp_email",
        lambda to_email, otp, purpose: otps_sent.append((to_email, otp, purpose)),
    )

    # Reserved username & format check
    chk_res = client.get("/api/auth/check-username?username=admin").json()
    assert chk_res["available"] is False
    chk_ok = client.get("/api/auth/check-username?username=alex.new").json()
    assert chk_ok["available"] is True

    # Wrong password rejected
    bad = client.put(
        "/api/auth/profile",
        json={"name": "Alex New", "current_password": "WrongPassword!1"},
    )
    assert bad.status_code == 401

    # No changes -> no save, no email
    nc = client.put(
        "/api/auth/profile",
        json={"name": "Alex Joseph", "username": "alexj", "current_password": pw},
    )
    assert nc.status_code == 200
    assert nc.json()["status"] == "no_changes"
    assert len(alerts_sent) == 0

    # Combined edit: name + username + DOB
    upd = client.put(
        "/api/auth/profile",
        json={
            "name": "Alex K Joseph",
            "username": "alexk",
            "date_of_birth": "1998-05-14",
            "current_pin": "2580",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "saved"
    assert len(alerts_sent) == 1
    to_email, subj, body = alerts_sent[0]
    assert to_email == "alex@example.com"
    assert "Name, Username, Date of birth" in body
    assert "Your download password has changed too." in body
    assert "1998-05-14" not in body  # Never include DOB in email!

    # Activity log never includes DOB
    act = client.get("/api/auth/security-activity").json()
    prof_logs = [a for a in act if a["action"] == "profile_updated"]
    assert len(prof_logs) >= 1
    assert "1998-05-14" not in prof_logs[0]["details"]


def test_email_change_verify_and_24h_revert(prof_client, monkeypatch):
    client, db, pw = prof_client
    alerts_sent = []
    otps_sent = []
    monkeypatch.setattr(
        "app.routers.auth.send_security_alert_email",
        lambda to_email, subj, body, **kw: alerts_sent.append((to_email, subj, body)) or True,
    )
    monkeypatch.setattr(
        "app.routers.auth.send_otp_email",
        lambda to_email, otp, purpose: otps_sent.append((to_email, otp, purpose)),
    )

    # Reveal email requires confirmation
    rev = client.post("/api/auth/profile/reveal-email", json={"current_password": pw})
    assert rev.status_code == 200
    assert rev.json()["email"] == "alex@example.com"

    # Start email change
    chg = client.put(
        "/api/auth/profile",
        json={"email": "newalex@example.com", "current_password": pw},
    )
    assert chg.status_code == 200
    assert chg.json()["status"] == "pending_email"
    assert len(otps_sent) == 1
    assert otps_sent[0][0] == "newalex@example.com"
    otp_code = otps_sent[0][1]

    # Old email received "This wasn't me" link
    assert len(alerts_sent) == 1
    m = re.search(r"/api/auth/profile/revert-email\?token=([A-Za-z0-9_-]+)", alerts_sent[0][2])
    assert m is not None
    revert_token = m.group(1)

    # Wrong OTP fails
    bad_otp = client.post("/api/auth/profile/verify-email", json={"code": "000000"})
    assert bad_otp.status_code == 400

    # Valid OTP completes change & emails both old and new addresses
    ok_otp = client.post("/api/auth/profile/verify-email", json={"code": otp_code})
    assert ok_otp.status_code == 200
    db.expire_all()
    assert db.query(User).first().email == "newalex@example.com"
    notified_addrs = {a[0] for a in alerts_sent[-2:]}
    assert notified_addrs == {"alex@example.com", "newalex@example.com"}

    # Revert link restores old email, logs out all devices, and works only once
    rev_res = client.get(f"/api/auth/profile/revert-email?token={revert_token}")
    assert rev_res.status_code == 200
    db.expire_all()
    assert db.query(User).first().email == "alex@example.com"
    assert client.get("/api/investments").status_code == 401

    rev_again = client.get(f"/api/auth/profile/revert-email?token={revert_token}")
    assert rev_again.status_code == 400
