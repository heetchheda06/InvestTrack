import io
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import store as store_mod
from app.database import Base, get_db
from app.main import app
from app.security import CSRF_COOKIE_NAME


@pytest.fixture()
def api_client(tmp_path):
    db_file = tmp_path / "rate_limit_test.db"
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
    with TestClient(app) as c:
        pw = "StrongPassword!123"
        s1 = c.post(
            "/api/auth/setup",
            json={
                "name": "Alex Joseph",
                "email": "alex@example.com",
                "username": "alexjoseph",
                "password": pw,
            },
        ).json()
        s2 = c.post(
            "/api/auth/step2/set-pin",
            json={"step_token": s1["step_token"], "pin": "2580", "confirm_pin": "2580"},
        ).json()
        c.post("/api/auth/step3", json={"step_token": s2["step_token"], "password": pw})
        c.headers.update({"X-CSRF-Token": c.cookies.get(CSRF_COOKIE_NAME, "")})
        db = TestingSession()
        try:
            yield c, db
        finally:
            db.close()
    app.dependency_overrides.clear()


def test_check_and_record_rate_limit_sql_and_mongo(tmp_path, monkeypatch):
    # 1. SQLStore with controllable clock
    db_file = tmp_path / "rl_sql.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    now = [datetime(2026, 12, 14, 10, 0, 0)]
    monkeypatch.setattr(store_mod, "_utc_now", lambda: now[0])

    db = TestingSession()
    try:
        sql_store = store_mod.SQLStore(db)
        assert sql_store.check_and_record_rate_limit("k1", max_calls=3, window_seconds=60) is True
        assert sql_store.check_and_record_rate_limit("k1", max_calls=3, window_seconds=60) is True
        assert sql_store.check_and_record_rate_limit("k1", max_calls=3, window_seconds=60) is True
        # 4th call within 60s window is blocked
        assert sql_store.check_and_record_rate_limit("k1", max_calls=3, window_seconds=60) is False

        # Advance clock past window -> resets
        now[0] = now[0] + timedelta(seconds=61)
        assert sql_store.check_and_record_rate_limit("k1", max_calls=3, window_seconds=60) is True
    finally:
        db.close()

    # 2. MongoStore.check_and_record_rate_limit with fake collection (covers timedelta import!)
    class FakeRateCollection:
        def __init__(self):
            self.docs = {}

        def find_one(self, q):
            return self.docs.get(q["key"])

        def update_one(self, q, upd, upsert=False):
            key = q["key"]
            if "$inc" in upd:
                self.docs[key]["count"] += upd["$inc"]["count"]
            elif "$set" in upd:
                self.docs[key] = dict(upd["$set"])

    fake_col = FakeRateCollection()
    mst = store_mod.MongoStore.__new__(store_mod.MongoStore)
    mst.db = {"rate_limits": fake_col}

    now[0] = datetime(2026, 12, 14, 11, 0, 0)
    assert mst.check_and_record_rate_limit("ip:1", max_calls=2, window_seconds=60) is True
    assert mst.check_and_record_rate_limit("ip:1", max_calls=2, window_seconds=60) is True
    assert mst.check_and_record_rate_limit("ip:1", max_calls=2, window_seconds=60) is False
    now[0] = now[0] + timedelta(seconds=65)
    assert mst.check_and_record_rate_limit("ip:1", max_calls=2, window_seconds=60) is True


def test_smart_import_upload_returns_200_not_500(api_client):
    client, _ = api_client
    csv_bytes = b"name,asset_type,invested,current\nHDFC Bank,stock_etf,50000,55000\n"
    res = client.post(
        "/api/smart-import/upload",
        files=[("files", ("portfolio.csv", io.BytesIO(csv_bytes), "text/csv"))],
    )
    assert res.status_code in (200, 202), res.text
    body = res.json()
    assert "job_id" in body


def test_global_500_handler_includes_request_id_and_cors(monkeypatch):
    # Ensure unhandled exceptions return structured JSON + CORS headers
    def _boom():
        raise RuntimeError("Simulated crash")

    for route in app.router.routes:
        if getattr(route, "path", None) == "/api/health":
            monkeypatch.setattr(route, "endpoint", _boom)
            monkeypatch.setattr(route.dependant, "call", _boom)
            break

    with TestClient(app, raise_server_exceptions=False) as client:
        res = client.get(
            "/api/health",
            headers={"Origin": "https://investtrack-3a015.web.app"},
        )
        assert res.status_code == 500
        data = res.json()
        assert data["detail"] == "Internal server error"
        assert isinstance(data.get("request_id"), str) and len(data["request_id"]) >= 8
        assert res.headers.get("access-control-allow-origin") == "https://investtrack-3a015.web.app"


def test_auth_lockout_regression_login_pin_otp_google(api_client):
    client, _ = api_client
    client.post("/api/auth/logout")

    # 1. Step 2 PIN lockout after 5 wrong PINs
    s1 = client.post("/api/auth/step1", json={"identifier": "alexjoseph", "password": "StrongPassword!123"})
    assert s1.status_code == 200
    step_token = s1.json()["step_token"]
    for _ in range(5):
        p = client.post("/api/auth/step2/verify-pin", json={"step_token": step_token, "pin": "9999"})
        assert p.status_code == 401
    p_locked = client.post("/api/auth/step2/verify-pin", json={"step_token": step_token, "pin": "2580"})
    assert p_locked.status_code == 429

    # 2. Step 1 login lockout after 5 wrong passwords
    for _ in range(5):
        r = client.post("/api/auth/step1", json={"identifier": "alexjoseph", "password": "WrongPassword!99"})
        assert r.status_code == 401
    locked = client.post("/api/auth/step1", json={"identifier": "alexjoseph", "password": "StrongPassword!123"})
    assert locked.status_code == 429

    # 3. Google sign-in lockout check while step1 is locked
    with patch("app.routers.auth.verify_firebase_id_token") as mock_verify:
        mock_verify.return_value = {
            "email": "alex@example.com",
            "uid": "uid-123",
            "email_verified": True,
            "name": "Alex Joseph",
        }
        g_res = client.post("/api/auth/google", json={"id_token": "valid-mock-token"})
        assert g_res.status_code == 429

    # 4. OTP / forgot password lockout after 5 failed attempts
    req_otp = client.post(
        "/api/auth/forgot/request-otp",
        json={"identifier": "alex@example.com", "purpose": "forgot_identity"},
    )
    assert req_otp.status_code == 200
    for _ in range(5):
        o = client.post(
            "/api/auth/forgot/verify-identity",
            json={"identifier": "alex@example.com", "code": "000000"},
        )
        assert o.status_code == 400
    o_locked = client.post(
        "/api/auth/forgot/verify-identity",
        json={"identifier": "alex@example.com", "code": "000000"},
    )
    assert o_locked.status_code == 429
