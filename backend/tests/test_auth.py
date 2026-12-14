import io
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import OtpCode, User
from app.security import CSRF_COOKIE_NAME, hash_secret


STRONG_PW = "Invest#Track2026"
STRONG_PW_2 = "NewSecure#2027"
VALID_PIN = "4829"
VALID_PIN_2 = "7391"


@pytest.fixture()
def db_and_client(tmp_path):
    db_file = tmp_path / "auth_test.db"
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
        yield TestingSessionLocal, c
    app.dependency_overrides.clear()
    engine.dispose()


def _complete_setup_and_login(client: TestClient):
    setup = client.post(
        "/api/auth/setup",
        json={
            "name": "Heet",
            "email": "heet@example.com",
            "username": "heet",
            "password": STRONG_PW,
        },
    )
    assert setup.status_code == 201
    data = setup.json()
    assert len(data["recovery_codes"]) == 8

    s2 = client.post(
        "/api/auth/step2/set-pin",
        json={
            "step_token": data["step_token"],
            "pin": VALID_PIN,
            "confirm_pin": VALID_PIN,
        },
    )
    assert s2.status_code == 200

    s3 = client.post(
        "/api/auth/step3",
        json={"step_token": s2.json()["step_token"], "password": STRONG_PW},
    )
    assert s3.status_code == 200
    assert s3.json()["authenticated"] is True
    return data["recovery_codes"]


def test_unauthenticated_access_returns_401(db_and_client):
    _, client = db_and_client
    for path in (
        "/api/investments",
        "/api/transactions",
        "/api/portfolio/summary",
        "/api/alerts",
        "/api/data/transactions/csv",
    ):
        res = client.get(path)
        assert res.status_code == 401


def test_step_order_enforcement_and_weak_inputs(db_and_client):
    _, client = db_and_client

    # Weak password rejected
    bad_pw = client.post(
        "/api/auth/setup",
        json={
            "name": "Heet",
            "email": "heet@example.com",
            "username": "heet",
            "password": "weak",
        },
    )
    assert bad_pw.status_code == 422

    setup = client.post(
        "/api/auth/setup",
        json={
            "name": "Heet",
            "email": "heet@example.com",
            "username": "heet",
            "password": STRONG_PW,
        },
    ).json()
    step1_token = setup["step_token"]

    # Trying step 3 with step 1 token must be refused (403)
    skip_step2 = client.post(
        "/api/auth/step3",
        json={"step_token": step1_token, "password": STRONG_PW},
    )
    assert skip_step2.status_code == 403

    # Weak PINs rejected (0000, 1234, 1212)
    for weak_pin in ("0000", "1234", "4321", "1212"):
        res = client.post(
            "/api/auth/step2/set-pin",
            json={
                "step_token": step1_token,
                "pin": weak_pin,
                "confirm_pin": weak_pin,
            },
        )
        assert res.status_code == 422


def test_lockout_after_5_failed_attempts(db_and_client):
    _, client = db_and_client
    _complete_setup_and_login(client)

    csrf = client.cookies.get(CSRF_COOKIE_NAME)
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})

    # 5 failed step1 attempts -> 6th returns 429
    for _ in range(5):
        r = client.post(
            "/api/auth/step1",
            json={"identifier": "heet", "password": "WrongPassword!1"},
        )
        assert r.status_code == 401

    locked = client.post(
        "/api/auth/step1",
        json={"identifier": "heet", "password": STRONG_PW},
    )
    assert locked.status_code == 429
    assert "Retry-After" in locked.headers


def test_otp_expiry_and_single_use(db_and_client):
    SessionLocal, client = db_and_client
    _complete_setup_and_login(client)

    db = SessionLocal()
    user = db.query(User).first()
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # Expired OTP
    db.add(
        OtpCode(
            user_id=user.id,
            purpose="reset_password",
            code_hash=hash_secret("111222"),
            expires_at=now - timedelta(minutes=1),
        )
    )
    # Valid OTP
    db.add(
        OtpCode(
            user_id=user.id,
            purpose="reset_password",
            code_hash=hash_secret("654321"),
            expires_at=now + timedelta(minutes=10),
        )
    )
    db.commit()
    db.close()

    # Expired OTP fails
    res_exp = client.post(
        "/api/auth/reset/password",
        json={
            "identifier": "heet@example.com",
            "code": "111222",
            "new_password": STRONG_PW_2,
        },
    )
    assert res_exp.status_code == 400

    # Valid OTP works once
    res_ok = client.post(
        "/api/auth/reset/password",
        json={
            "identifier": "heet@example.com",
            "code": "654321",
            "new_password": STRONG_PW_2,
        },
    )
    assert res_ok.status_code == 200

    # Reusing same OTP fails
    res_reuse = client.post(
        "/api/auth/reset/password",
        json={
            "identifier": "heet@example.com",
            "code": "654321",
            "new_password": STRONG_PW,
        },
    )
    assert res_reuse.status_code == 400


def test_recovery_code_single_use_and_pin_reset(db_and_client):
    _, client = db_and_client
    recovery_codes = _complete_setup_and_login(client)
    first_code = recovery_codes[0]

    # Use recovery code to reset PIN
    res = client.post(
        "/api/auth/reset/pin",
        json={
            "identifier": "heet",
            "verification_type": "recovery",
            "credential": first_code,
            "new_pin": VALID_PIN_2,
        },
    )
    assert res.status_code == 200

    # Reusing same recovery code fails
    reuse = client.post(
        "/api/auth/reset/pin",
        json={
            "identifier": "heet",
            "verification_type": "recovery",
            "credential": first_code,
            "new_pin": VALID_PIN,
        },
    )
    assert reuse.status_code == 400


def test_lock_app_and_encrypted_backup_restore(db_and_client):
    _, client = db_and_client
    _complete_setup_and_login(client)
    csrf = client.cookies.get(CSRF_COOKIE_NAME)

    # Create an investment
    inv = client.post(
        "/api/investments",
        json={"name": "Nifty ETF", "asset_type": "stock_etf", "current_price": 250},
        headers={"X-CSRF-Token": csrf},
    )
    assert inv.status_code == 201

    # Encrypted backup
    bkp = client.post(
        "/api/data/backup",
        json={"password": "BackupSecret#99"},
        headers={"X-CSRF-Token": csrf},
    )
    assert bkp.status_code == 200
    enc_bytes = bkp.content

    # Wrong account password on restore fails (401)
    bad_acct = client.post(
        "/api/data/restore",
        data={
            "backup_password": "BackupSecret#99",
            "account_password": "WrongAccountPassword!1",
        },
        files={"file": ("bkp.enc", io.BytesIO(enc_bytes), "application/octet-stream")},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_acct.status_code == 401

    # Valid restore succeeds
    ok_restore = client.post(
        "/api/data/restore",
        data={
            "backup_password": "BackupSecret#99",
            "account_password": STRONG_PW,
        },
        files={"file": ("bkp.enc", io.BytesIO(enc_bytes), "application/octet-stream")},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok_restore.status_code == 200
    assert ok_restore.json()["restored_investments"] == 1

    # Lock app -> clears session cookie, returns step1_done token
    locked = client.post("/api/auth/lock", headers={"X-CSRF-Token": csrf})
    assert locked.status_code == 200
    assert client.get("/api/investments").status_code == 401

    # Unlock via step 2 + step 3
    s2 = client.post(
        "/api/auth/step2/verify-pin",
        json={"step_token": locked.json()["step_token"], "pin": VALID_PIN},
    )
    assert s2.status_code == 200
    s3 = client.post(
        "/api/auth/step3",
        json={"step_token": s2.json()["step_token"], "password": STRONG_PW},
    )
    assert s3.status_code == 200
    assert client.get("/api/investments").status_code == 200
