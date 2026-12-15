from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.alerts import compute_alerts
from app.database import Base, get_db
from app.main import app
from app.security import CSRF_COOKIE_NAME


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "test_privacy.db"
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
                "name": "Privacy User",
                "email": "privacy@example.com",
                "username": "privacyuser",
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
            yield c, db
        finally:
            db.close()
    app.dependency_overrides.clear()


def test_privacy_settings_persistence_and_pin_reveal(client_and_db):
    client, _ = client_and_db

    # 1. Defaults
    res = client.get("/api/auth/privacy-settings")
    assert res.status_code == 200
    assert res.json() == {
        "hide_amounts_auto_seconds": 60,
        "pin_to_reveal_amounts": False,
        "also_hide_percentages": False,
        "include_insurance_in_invested": False,
    }

    # 2. Update & persist
    upd = client.put(
        "/api/auth/privacy-settings",
        json={
            "hide_amounts_auto_seconds": 30,
            "pin_to_reveal_amounts": True,
            "also_hide_percentages": True,
        },
    )
    assert upd.status_code == 200
    assert upd.json() == {
        "hide_amounts_auto_seconds": 30,
        "pin_to_reveal_amounts": True,
        "also_hide_percentages": True,
        "include_insurance_in_invested": False,
    }
    assert client.get("/api/auth/privacy-settings").json()["hide_amounts_auto_seconds"] == 30

    # 3. Correct PIN reveal succeeds and logs "amounts_shown"
    ok_pin = client.post("/api/auth/verify-pin-reveal", json={"pin": "2580"})
    assert ok_pin.status_code == 200
    assert ok_pin.json()["verified"] is True

    act = client.get("/api/auth/security-activity").json()
    assert any(item["action"] == "amounts_shown" for item in act)

    # 4. Repeated wrong PINs lock out after 5 attempts
    for _ in range(5):
        bad = client.post("/api/auth/verify-pin-reveal", json={"pin": "9999"})
        assert bad.status_code == 401
    locked = client.post("/api/auth/verify-pin-reveal", json={"pin": "9999"})
    assert locked.status_code == 429


def test_alerts_do_not_leak_amounts():
    fd = {
        "id": 1,
        "name": "HDFC FD",
        "asset_type": "fd",
        "status": "active",
        "principal_amount": 213297,
        "interest_rate": 7.0,
        "start_date": date.today() - timedelta(days=358),
        "maturity_date": date.today() + timedelta(days=7),
        "transactions": [],
    }
    alerts = compute_alerts([fd], as_of_date=date.today())
    assert len(alerts) >= 1
    for a in alerts:
        assert "₹" not in a["message"]
        assert "2,13,297" not in a["message"]
        assert "213297" not in a["message"]
