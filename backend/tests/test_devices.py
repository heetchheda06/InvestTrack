import re
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import User, UserDevice, UserSession
from app.security import CSRF_COOKIE_NAME, DEVICE_COOKIE_NAME
from app.store import SQLStore


@pytest.fixture()
def dev_env(tmp_path, monkeypatch):
    monkeypatch.setenv("INVESTTRACK_DISABLE_AUTH_DELAY", "true")
    db_file = tmp_path / "devices_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestingSession
    app.dependency_overrides.clear()


def _sign_up_and_login(client: TestClient, email="alex@example.com", username="alexjoseph", pw="StrongPassword!123"):
    s1 = client.post(
        "/api/auth/setup",
        json={"name": "Alex Joseph", "email": email, "username": username, "password": pw},
    ).json()
    s2 = client.post(
        "/api/auth/step2/set-pin",
        json={"step_token": s1["step_token"], "pin": "2580", "confirm_pin": "2580"},
    ).json()
    res = client.post("/api/auth/step3", json={"step_token": s2["step_token"], "password": pw})
    assert res.status_code == 200
    client.headers.update({"X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME, "")})
    return res


def _login_existing(client: TestClient, identifier="alexjoseph", pw="StrongPassword!123", pin="2580", ua="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0"):
    headers = {"User-Agent": ua}
    s1 = client.post("/api/auth/step1", json={"identifier": identifier, "password": pw}, headers=headers)
    assert s1.status_code == 200, s1.text
    s2 = client.post(
        "/api/auth/step2/verify-pin",
        json={"step_token": s1.json()["step_token"], "pin": pin},
        headers=headers,
    )
    assert s2.status_code == 200, s2.text
    s3 = client.post(
        "/api/auth/step3",
        json={"step_token": s2.json()["step_token"], "password": pw},
        headers=headers,
    )
    assert s3.status_code == 200, s3.text
    client.headers.update({"X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME, "")})
    return s3


def test_same_device_multiple_logins_single_entry_and_single_email(dev_env):
    with patch("app.routers.auth.send_security_alert_email") as mock_alert:
        with TestClient(app) as c:
            _sign_up_and_login(c)
            assert c.cookies.get(DEVICE_COOKIE_NAME)
            assert mock_alert.call_count == 1

            # Check Set-Cookie flags on device cookie from step3 response
            devs_after_1 = c.get("/api/auth/sessions").json()
            assert len(devs_after_1) == 1
            first_login_at = devs_after_1[0]["last_login_at"]
            assert devs_after_1[0]["is_current"] is True
            assert "device_id_hash" not in devs_after_1[0]
            assert "ip_masked" not in devs_after_1[0]
            assert re.match(r"^\d{2}-[A-Z][a-z]{2}-\d{4}, \d{2}:\d{2} (AM|PM) IST$", devs_after_1[0]["last_login_ist"])

            # 2nd and 3rd logins from the same browser (keeps DEVICE_COOKIE_NAME)
            _login_existing(c)
            _login_existing(c)

            # Still only 1 device and still only 1 new-device email!
            assert mock_alert.call_count == 1
            devs_after_3 = c.get("/api/auth/sessions").json()
            assert len(devs_after_3) == 1
            assert devs_after_3[0]["last_login_at"] >= first_login_at


def test_new_browser_or_cleared_cookie_creates_second_device_and_sends_email(dev_env):
    with patch("app.routers.auth.send_security_alert_email") as mock_alert:
        with TestClient(app) as c1:
            _sign_up_and_login(c1)
            assert mock_alert.call_count == 1

        # Second browser (fresh TestClient, no device cookie)
        with TestClient(app) as c2:
            _login_existing(c2, ua="Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) Safari/605.1.15")
            assert mock_alert.call_count == 2
            _, kwargs = mock_alert.call_args
            args = mock_alert.call_args[0]
            assert args[1] == "New device signed in"
            body = args[2]
            assert "/api/auth/sessions/revoke-all-from-email?token=" in body
            assert c2.cookies.get(DEVICE_COOKIE_NAME) not in body

            devices = c2.get("/api/auth/sessions").json()
            assert len(devices) == 2
            # Current device must be first
            assert devices[0]["is_current"] is True
            assert devices[1]["is_current"] is False

            # Sign out the other device
            other_id = devices[1]["id"]
            del_res = c2.delete(f"/api/auth/sessions/{other_id}")
            assert del_res.status_code == 200
            devices_after = c2.get("/api/auth/sessions").json()
            assert len(devices_after) == 1
            assert devices_after[0]["is_current"] is True


def test_sign_out_other_devices_everywhere_and_email_link(dev_env):
    with patch("app.routers.auth.send_security_alert_email") as mock_alert:
        with TestClient(app) as c1:
            _sign_up_and_login(c1)
            with TestClient(app) as c2:
                _login_existing(c2)
                devices = c2.get("/api/auth/sessions").json()
                assert len(devices) == 2

                # Sign out other devices from c2
                r_other = c2.post("/api/auth/sessions/revoke-all?keep_current=true")
                assert r_other.status_code == 200
                assert len(c2.get("/api/auth/sessions").json()) == 1
                # c1 is now signed out
                assert c1.get("/api/auth/sessions").status_code == 401

                # Test email "This wasn't me" link revokes all devices
                body = mock_alert.call_args[0][2]
                m = re.search(r"token=([A-Za-z0-9._-]+)", body)
                assert m
                email_res = c2.get(f"/api/auth/sessions/revoke-all-from-email?token={m.group(1)}")
                assert email_res.status_code == 200
                assert "Signed out everywhere" in email_res.text
                assert c2.get("/api/auth/sessions").status_code == 401


def test_idor_device_revoke_blocked(dev_env):
    TestingSession = dev_env
    with patch("app.routers.auth.send_security_alert_email"):
        with TestClient(app) as c1:
            _sign_up_and_login(c1, email="u1@example.com", username="userone1")
            u1_dev_id = c1.get("/api/auth/sessions").json()[0]["id"]

            # Create a second user directly in DB and sign in as user 2
            db = TestingSession()
            from app.security import hash_secret
            u2 = User(
                name="User Two",
                email="u2@example.com",
                username="usertwo2",
                password_hash=hash_secret("StrongPassword!123"),
                pin_hash=hash_secret("2580"),
            )
            db.add(u2)
            db.commit()
            db.close()

            with TestClient(app) as c2:
                _login_existing(c2, identifier="usertwo2")
                res = c2.delete(f"/api/auth/sessions/{u1_dev_id}")
                assert res.status_code == 404


def test_migrate_devices_merges_duplicate_sessions(dev_env):
    TestingSession = dev_env
    db = TestingSession()
    from app.security import hash_secret
    u = User(
        name="Migrate User",
        email="mig@example.com",
        username="migrateuser",
        password_hash=hash_secret("StrongPassword!123"),
        pin_hash=hash_secret("2580"),
    )
    db.add(u)
    db.commit()
    db.refresh(u)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # 3 duplicate active sessions with same device_info and no device_id
    for i in range(3):
        db.add(
            UserSession(
                id=f"sess-active-{i}",
                family_id=f"fam-{i}",
                user_id=u.id,
                refresh_token_hash=f"hash-{i}",
                device_info="Chrome on Windows",
                ip_masked="1.2.3.x",
                created_at=now - timedelta(days=5 - i),
                last_active_at=now - timedelta(hours=3 - i),
                expires_at=now + timedelta(days=7),
                revoked=False,
            )
        )
    # 1 old expired session (>30 days old)
    db.add(
        UserSession(
            id="sess-old",
            family_id="fam-old",
            user_id=u.id,
            refresh_token_hash="hash-old",
            device_info="Firefox on Linux",
            ip_masked="1.2.3.x",
            created_at=now - timedelta(days=45),
            last_active_at=now - timedelta(days=45),
            expires_at=now - timedelta(days=38),
            revoked=False,
        )
    )
    db.commit()

    SQLStore(db).migrate_devices()

    devices = db.query(UserDevice).filter(UserDevice.user_id == u.id).all()
    assert len(devices) == 1
    assert devices[0].label == "Chrome on Windows"

    # Expired session deleted, active sessions linked to the merged device
    assert db.query(UserSession).filter(UserSession.id == "sess-old").first() is None
    active = db.query(UserSession).filter(UserSession.user_id == u.id).all()
    assert len(active) == 3
    assert all(s.device_id == devices[0].id for s in active)
    db.close()
