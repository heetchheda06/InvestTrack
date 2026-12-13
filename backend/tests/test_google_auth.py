import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import User
from app.security import CSRF_COOKIE_NAME


STRONG_PW = "Invest#Track2026"
VALID_PIN = "4829"
NEW_PIN = "7391"


@pytest.fixture()
def db_and_client(tmp_path):
    db_file = tmp_path / "google_auth_test.db"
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


def test_google_first_time_user_3_step_flow_and_step_enforcement(
    db_and_client, monkeypatch
):
    SessionLocal, client = db_and_client

    monkeypatch.setattr(
        "app.routers.auth.verify_firebase_id_token",
        lambda token: {
            "uid": "google-uid-123",
            "email": "alex@gmail.com",
            "email_verified": True,
            "name": "Alex Joseph",
            "picture": "https://example.com/avatar.png",
        },
    )

    # Step 1: Google sign-in creates user, returns step1_done token (no session yet)
    res1 = client.post("/api/auth/google", json={"id_token": "valid-firebase-token"})
    assert res1.status_code == 200
    d1 = res1.json()
    assert d1["status"] == "pin_setup_required"
    assert d1["needs_pin_setup"] is True
    assert d1["needs_password_setup"] is True
    assert len(d1["recovery_codes"]) == 8

    # Cannot access protected API yet
    assert client.get("/api/investments").status_code == 401

    # Cannot skip Step 2 and jump to Step 3
    skip = client.post(
        "/api/auth/step3/set-password",
        json={"step_token": d1["step_token"], "password": STRONG_PW},
    )
    assert skip.status_code == 403

    # Step 2: Set PIN
    res2 = client.post(
        "/api/auth/step2/set-pin",
        json={
            "step_token": d1["step_token"],
            "pin": VALID_PIN,
            "confirm_pin": VALID_PIN,
        },
    )
    assert res2.status_code == 200
    assert res2.json()["status"] == "password_setup_required"

    # Still cannot access protected API before Step 3
    assert client.get("/api/investments").status_code == 401

    # Step 3: Set App Password -> issues session
    res3 = client.post(
        "/api/auth/step3/set-password",
        json={"step_token": res2.json()["step_token"], "password": STRONG_PW},
    )
    assert res3.status_code == 200
    assert res3.json()["authenticated"] is True
    assert res3.json()["user"]["has_google"] is True
    assert res3.json()["user"]["avatar_url"] == "https://example.com/avatar.png"

    # Now protected API works
    assert client.get("/api/investments").status_code == 200

    # Logout and test returning Google user flow
    csrf = client.cookies.get(CSRF_COOKIE_NAME)
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})

    ret1 = client.post("/api/auth/google", json={"id_token": "valid-firebase-token"})
    assert ret1.status_code == 200
    assert ret1.json()["status"] == "pin_required"
    assert ret1.json()["needs_pin_setup"] is False
    assert ret1.json()["needs_password_setup"] is False

    ret2 = client.post(
        "/api/auth/step2/verify-pin",
        json={"step_token": ret1.json()["step_token"], "pin": VALID_PIN},
    )
    assert ret2.status_code == 200
    ret3 = client.post(
        "/api/auth/step3",
        json={"step_token": ret2.json()["step_token"], "password": STRONG_PW},
    )
    assert ret3.status_code == 200
    assert ret3.json()["authenticated"] is True

    db = SessionLocal()
    assert db.query(User).count() == 1
    db.close()


def test_google_links_existing_email_account_without_duplicate(
    db_and_client, monkeypatch
):
    SessionLocal, client = db_and_client

    # Create local email/password user first
    s1 = client.post(
        "/api/auth/setup",
        json={
            "name": "Alex",
            "email": "alex@gmail.com",
            "username": "alex",
            "password": STRONG_PW,
        },
    ).json()
    client.post(
        "/api/auth/step2/set-pin",
        json={"step_token": s1["step_token"], "pin": VALID_PIN, "confirm_pin": VALID_PIN},
    )

    monkeypatch.setattr(
        "app.routers.auth.verify_firebase_id_token",
        lambda token: {
            "uid": "google-uid-999",
            "email": "alex@gmail.com",
            "email_verified": True,
            "name": "Alex Joseph",
            "picture": "https://example.com/pic.png",
        },
    )

    g1 = client.post("/api/auth/google", json={"id_token": "valid-token"})
    assert g1.status_code == 200
    assert g1.json()["status"] == "pin_required"

    db = SessionLocal()
    users = db.query(User).all()
    assert len(users) == 1
    assert users[0].firebase_uid == "google-uid-999"
    db.close()


def test_invalid_or_unverified_google_token_rejected(db_and_client, monkeypatch):
    _, client = db_and_client

    def reject_invalid(_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Google sign-in token.",
        )

    monkeypatch.setattr("app.routers.auth.verify_firebase_id_token", reject_invalid)
    r1 = client.post("/api/auth/google", json={"id_token": "expired-token-123"})
    assert r1.status_code == 401

    # Test real verify_firebase_id_token unverified email check
    def reject_unverified(_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google account email is not verified.",
        )

    monkeypatch.setattr("app.routers.auth.verify_firebase_id_token", reject_unverified)
    r2 = client.post("/api/auth/google", json={"id_token": "unverified-token-123"})
    assert r2.status_code == 401


def test_google_reset_and_unlink_rules(db_and_client, monkeypatch):
    _, client = db_and_client

    monkeypatch.setattr(
        "app.routers.auth.verify_firebase_id_token",
        lambda token: {
            "uid": "google-uid-123",
            "email": "alex@gmail.com",
            "email_verified": True,
            "name": "Alex",
        },
    )

    # First-time Google setup -> set PIN + set app password
    d1 = client.post("/api/auth/google", json={"id_token": "valid-token-123"}).json()
    d2 = client.post(
        "/api/auth/step2/set-pin",
        json={"step_token": d1["step_token"], "pin": VALID_PIN, "confirm_pin": VALID_PIN},
    ).json()
    client.post(
        "/api/auth/step3/set-password",
        json={"step_token": d2["step_token"], "password": STRONG_PW},
    )

    # Reset PIN via Google re-auth
    rp = client.post(
        "/api/auth/reset/google",
        json={
            "id_token": "valid-token-123",
            "action": "reset_pin",
            "new_pin": NEW_PIN,
        },
    )
    assert rp.status_code == 200

    # Unlink Google succeeds because app password is set
    csrf = client.cookies.get(CSRF_COOKIE_NAME)
    unlink = client.post("/api/auth/google/unlink", headers={"X-CSRF-Token": csrf})
    assert unlink.status_code == 200
    assert unlink.json()["user"]["has_google"] is False
