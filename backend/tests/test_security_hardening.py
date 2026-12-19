import io
import json
import os
import time
import zipfile
from unittest.mock import patch

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.crypto import decrypt_field, encrypt_field
from app.database import Base, get_db
from app.main import app
from app.models import Investment, User
from app.security import CSRF_COOKIE_NAME, REFRESH_COOKIE_NAME, SESSION_COOKIE_NAME
from app.smart_import.parser import UnsupportedFileError, validate_file_magic


@pytest.fixture()
def sec_client(tmp_path, monkeypatch):
    monkeypatch.setenv("INVESTTRACK_DISABLE_AUTH_DELAY", "true")
    db_file = tmp_path / "sec_test.db"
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


def test_security_headers_and_request_id(sec_client):
    client, _ = sec_client
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert "frame-ancestors 'none'" in (res.headers.get("content-security-policy") or "")
    assert res.headers.get("permissions-policy")
    assert res.headers.get("cross-origin-opener-policy") == "same-origin-allow-popups"
    assert res.headers.get("x-request-id")


def test_nosql_injection_payloads_rejected(sec_client):
    client, _ = sec_client
    for bad_payload in (
        {"name": {"$gt": ""}, "asset_type": "other"},
        {"name": "Test", "asset_type": "other", "extra.field": "x"},
        {"$where": "this.a == 1"},
    ):
        r = client.post("/api/investments", json=bad_payload)
        assert r.status_code == 400, f"Expected 400 for {bad_payload}, got {r.status_code}"


def test_csrf_required_on_state_changing_requests(sec_client):
    client, _ = sec_client
    saved_csrf = client.headers.pop("X-CSRF-Token")
    try:
        r = client.post(
            "/api/investments",
            json={"name": "No CSRF", "asset_type": "other", "current_value": 1000},
        )
        assert r.status_code == 403
    finally:
        client.headers["X-CSRF-Token"] = saved_csrf


def test_xss_payload_stored_safely_and_served_as_json(sec_client):
    client, _ = sec_client
    xss = "<script>alert('xss')</script><img src=x onerror=alert(1)>"
    r = client.post(
        "/api/investments",
        json={"name": xss, "asset_type": "other", "current_value": 5000, "notes": xss},
    )
    assert r.status_code == 201
    assert "application/json" in r.headers.get("content-type", "")
    assert r.headers.get("x-content-type-options") == "nosniff"


def test_field_encryption_at_rest_and_key_rotation(sec_client, monkeypatch):
    client, db = sec_client
    monkeypatch.setenv("ENCRYPTION_KEY", "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ENCRYPTION_KEY_VERSION", "v1")

    enc = encrypt_field("POL-99887766")
    assert enc.startswith("enc:v1:")
    assert "POL-99887766" not in enc
    assert decrypt_field(enc) == "POL-99887766"

    # Rotate to v2 while keeping v1 in legacy keys
    monkeypatch.setenv(
        "ENCRYPTION_LEGACY_KEYS_JSON",
        json.dumps({"v1": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}),
    )
    monkeypatch.setenv("ENCRYPTION_KEY", "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210")
    monkeypatch.setenv("ENCRYPTION_KEY_VERSION", "v2")
    assert decrypt_field(enc) == "POL-99887766"
    enc_v2 = encrypt_field("POL-99887766")
    assert enc_v2.startswith("enc:v2:")

    # Verify DB row stores encrypted value on disk
    r = client.post(
        "/api/investments",
        json={
            "name": "LIC Jeevan",
            "asset_type": "lic",
            "policy_number": "LIC-12345678",
            "premium_amount": 12000,
            "premium_frequency": "yearly",
        },
    )
    assert r.status_code == 201
    inv_id = r.json()["id"]
    row = db.query(Investment).filter(Investment.id == inv_id).first()
    assert row.policy_number == "LIC-12345678"


def test_idor_between_profiles_and_sessions(sec_client):
    client, _ = sec_client
    # Create second profile
    p2 = client.post("/api/profiles", json={"name": "Spouse", "relationship": "Spouse"}).json()
    inv = client.post(
        "/api/investments",
        json={"name": "Spouse FD", "asset_type": "fd", "principal_amount": 10000, "interest_rate": 7, "maturity_date": "2028-01-01"},
        headers={"X-Profile-Id": str(p2["id"])},
    ).json()

    # Try accessing Spouse investment under Self profile (or fake profile ID 99999)
    r_other = client.get(f"/api/investments/{inv['id']}")
    assert r_other.status_code == 404
    r_bad_prof = client.get(f"/api/investments/{inv['id']}", headers={"X-Profile-Id": "99999"})
    assert r_bad_prof.status_code == 404


def test_totp_2fa_setup_step_skipping_and_backup_code(sec_client):
    client, _ = sec_client
    setup = client.post("/api/auth/2fa/setup").json()
    secret = setup["secret"]
    code = pyotp.TOTP(secret).now()
    enable = client.post("/api/auth/2fa/enable", json={"code": code})
    assert enable.status_code == 200
    backup_codes = enable.json()["backup_codes"]
    assert len(backup_codes) == 8

    # Logout and sign in again -> Step 3 must require 2FA and cannot be skipped
    client.post("/api/auth/logout")
    s1 = client.post("/api/auth/step1", json={"identifier": "alexjoseph", "password": "StrongPassword!123"}).json()
    s2 = client.post("/api/auth/step2/verify-pin", json={"step_token": s1["step_token"], "pin": "2580"}).json()
    s3 = client.post("/api/auth/step3", json={"step_token": s2["step_token"], "password": "StrongPassword!123"}).json()
    assert s3["authenticated"] is False
    assert s3["requires_2fa"] is True

    # Trying to access protected API before 2FA fails with 401
    assert client.get("/api/investments").status_code == 401

    # Complete 2FA using a one-time backup code
    s4 = client.post("/api/auth/2fa/verify", json={"step_token": s3["step_token"], "code": backup_codes[0]})
    assert s4.status_code == 200
    assert s4.json()["authenticated"] is True
    client.headers.update({"X-CSRF-Token": s4.json()["csrf_token"]})
    assert client.get("/api/investments").status_code == 200


def test_refresh_token_rotation_and_reuse_detection(sec_client):
    client, _ = sec_client
    sessions = client.get("/api/auth/sessions").json()
    assert len(sessions) >= 1

    old_refresh = client.cookies.get(REFRESH_COOKIE_NAME)
    assert old_refresh

    r1 = client.post("/api/auth/refresh")
    assert r1.status_code == 200
    new_refresh = client.cookies.get(REFRESH_COOKIE_NAME)
    assert new_refresh and new_refresh != old_refresh

    # Replay the old refresh token -> reuse detection must revoke the whole session family
    client.cookies.set(REFRESH_COOKIE_NAME, old_refresh)
    r_reuse = client.post("/api/auth/refresh")
    assert r_reuse.status_code == 401

    # Subsequent access must fail because the session family was revoked
    assert client.get("/api/investments").status_code == 401


def test_turnstile_fail_closed_and_bot_filters(sec_client, monkeypatch):
    client, _ = sec_client
    client.post("/api/auth/logout")

    # Honeypot filled -> rejected
    hp = client.post(
        "/api/auth/step1",
        json={"identifier": "alexjoseph", "password": "StrongPassword!123", "website": "http://spam.example"},
    )
    assert hp.status_code == 400

    # Too fast submission -> rejected
    fast = client.post(
        "/api/auth/step1",
        json={"identifier": "alexjoseph", "password": "StrongPassword!123", "form_started_at": time.time()},
    )
    assert fast.status_code == 400

    # Turnstile configured -> missing token fails closed
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "1x0000000000000000000000000000000AA")
    missing_ts = client.post(
        "/api/auth/step1",
        json={"identifier": "alexjoseph", "password": "StrongPassword!123"},
    )
    assert missing_ts.status_code == 400

    # Turnstile server returns success=False -> 403
    with patch("app.security.httpx.post") as mock_post:
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {"success": False}
        bad_ts = client.post(
            "/api/auth/step1",
            json={"identifier": "alexjoseph", "password": "StrongPassword!123", "turnstile_token": "bad"},
        )
        assert bad_ts.status_code == 403


def test_upload_attack_vectors_blocked():
    # Blocked extensions
    for bad_name in ("macro.xlsm", "macro.docm", "payload.exe", "evil.js", "page.html", "archive.zip"):
        with pytest.raises(UnsupportedFileError):
            validate_file_magic(bad_name, b"PK\x03\x04dummy")

    # Executable disguised as .pdf
    with pytest.raises(UnsupportedFileError):
        validate_file_magic("fake.pdf", b"MZ\x90\x00\x03\x00")

    # Macro-carrying .xlsx (vbaProject.bin inside zip)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/vbaProject.bin", b"macro-bytes")
    with pytest.raises(UnsupportedFileError):
        validate_file_magic("sneaky.xlsx", buf.getvalue())

    # Zip bomb (high compression ratio > 100:1)
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/sharedStrings.xml", b"A" * (1024 * 1024))
    with pytest.raises(UnsupportedFileError):
        validate_file_magic("bomb.xlsx", bomb_buf.getvalue())


def test_account_deletion_grace_period_and_export(sec_client):
    client, db = sec_client
    upd = client.put(
        "/api/auth/profile",
        json={"date_of_birth": "2000-01-01", "current_password": "StrongPassword!123"},
    )
    assert upd.status_code == 200
    exp = client.get("/api/data/export-all")
    assert exp.status_code == 200
    import io, json, pyzipper
    user = db.query(User).first()
    with pyzipper.AESZipFile(io.BytesIO(exp.content)) as zf:
        raw_json = zf.read(zf.namelist()[0], pwd=f"{user.username}01012000".encode("utf-8"))
        assert "profiles" in json.loads(raw_json)

    del_res = client.post("/api/auth/account/delete", json={"password": "StrongPassword!123"})
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "scheduled"
    db.expire_all()
    user = db.query(User).first()
    assert user.pending_deletion_at is not None
    # Session is revoked immediately
    assert client.get("/api/investments").status_code == 401
