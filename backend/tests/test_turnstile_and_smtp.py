import smtplib
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import security as sec_mod
from app.database import Base, get_db
from app.main import app
from app.security import CSRF_COOKIE_NAME


@pytest.fixture()
def auth_client(tmp_path, monkeypatch):
    monkeypatch.setenv("INVESTTRACK_DISABLE_AUTH_DELAY", "true")
    sec_mod._USED_TURNSTILE_TOKENS.clear()
    sec_mod._EMAIL_RATE_BUCKETS.clear()

    db_file = tmp_path / "ts_smtp.db"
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
        yield c
    app.dependency_overrides.clear()


def test_turnstile_success_failure_missing_replay_unreachable_and_prod(auth_client, monkeypatch, caplog):
    client = auth_client
    client.post("/api/auth/logout")
    secret_val = "1x0000000000000000000000000000000AA"
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", secret_val)

    # 1. Missing token on /step1 and /forgot/request-otp -> 400
    r_missing = client.post(
        "/api/auth/step1",
        json={"identifier": "alexjoseph", "password": "StrongPassword!123"},
    )
    assert r_missing.status_code == 400
    assert r_missing.json()["detail"] == "Verification failed, please try again"

    r_otp_missing = client.post(
        "/api/auth/forgot/request-otp",
        json={"identifier": "alexjoseph", "purpose": "reset_password"},
    )
    assert r_otp_missing.status_code == 400
    assert r_otp_missing.json()["detail"] == "Verification failed, please try again"

    # 2. Failure (success=False) -> 403 + logs error-codes, request_id, route (never secret/token)
    with caplog.at_level("WARNING", logger="investtrack.security"):
        with patch("app.security.httpx.post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.json.return_value = {"success": False, "error-codes": ["invalid-input-response"]}
            r_fail = client.post(
                "/api/auth/step1",
                json={"identifier": "alexjoseph", "password": "StrongPassword!123", "turnstile_token": "tok-fail-secret"},
            )
            assert r_fail.status_code == 403
            assert r_fail.json()["detail"] == "Verification failed, please try again"
    log_text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "invalid-input-response" in log_text
    assert "/api/auth/step1" in log_text
    assert "request_id=" in log_text
    assert secret_val not in log_text
    assert "tok-fail-secret" not in log_text

    # 2b. Hostname mismatch -> 403
    with patch("app.security.httpx.post") as mock_post:
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {"success": True, "hostname": "evil.example.org"}
        r_host = client.post(
            "/api/auth/step1",
            json={"identifier": "alexjoseph", "password": "StrongPassword!123", "turnstile_token": "tok-badhost"},
        )
        assert r_host.status_code == 403
        assert r_host.json()["detail"] == "Verification failed, please try again"

    # 2c. Reliable public IP is forwarded; loopback/testclient is omitted
    with patch("app.security.httpx.post") as mock_post:
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {"success": True, "hostname": "investtrack-3a015.web.app"}
        r_pub = client.post(
            "/api/auth/forgot/request-otp",
            json={"identifier": "alexjoseph", "purpose": "reset_pin"},
            headers={"X-Forwarded-For": "8.8.8.8"},
        )
        assert r_pub.status_code == 400  # missing token

        r_pub_ok = client.post(
            "/api/auth/forgot/request-otp",
            json={"identifier": "alexjoseph", "purpose": "reset_pin", "turnstile_token": "tok-otp"},
            headers={"X-Forwarded-For": "8.8.8.8"},
        )
        assert r_pub_ok.status_code == 200
        assert mock_post.call_args.kwargs["data"].get("remoteip") == "8.8.8.8"

    # 3. Cloudflare unreachable -> 503
    with patch("app.security.httpx.post", side_effect=httpx.ConnectError("network down")):
        r_err = client.post(
            "/api/auth/step1",
            json={"identifier": "alexjoseph", "password": "StrongPassword!123", "turnstile_token": "tok-net"},
        )
        assert r_err.status_code == 503
        assert r_err.json()["detail"] == "Verification failed, please try again"

    # 4. Success -> 200, then replay of SAME token -> 403
    with patch("app.security.httpx.post") as mock_post:
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {"success": True}
        r_ok = client.post(
            "/api/auth/step1",
            json={"identifier": "alexjoseph", "password": "StrongPassword!123", "turnstile_token": "tok-once"},
        )
        assert r_ok.status_code == 200
        r_replay = client.post(
            "/api/auth/step1",
            json={"identifier": "alexjoseph", "password": "StrongPassword!123", "turnstile_token": "tok-once"},
        )
        assert r_replay.status_code == 403
        assert r_replay.json()["detail"] == "Verification failed, please try again"

    # 5. Missing TURNSTILE_SECRET_KEY in production fails closed; ENV=development skips
    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    monkeypatch.setenv("ENV", "production")
    r_prod = client.post(
        "/api/auth/step1",
        json={"identifier": "alexjoseph", "password": "StrongPassword!123", "turnstile_token": "tok-x"},
    )
    assert r_prod.status_code == 503

    monkeypatch.setenv("ENV", "development")
    r_dev = client.post(
        "/api/auth/step1",
        json={"identifier": "alexjoseph", "password": "StrongPassword!123"},
    )
    assert r_dev.status_code == 200


def test_brevo_smtp_test_email_and_alert_behavior(auth_client, monkeypatch):
    client = auth_client

    # 1. Missing SMTP config -> graceful fallback
    monkeypatch.delenv("SMTP_HOST", raising=False)
    res_no_smtp = client.post("/api/auth/test-email")
    assert res_no_smtp.status_code == 200
    assert res_no_smtp.json()["sent"] is False

    # Configure Brevo SMTP env
    monkeypatch.setenv("SMTP_HOST", "smtp-relay.brevo.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "c8706c001@smtp-brevo.com")
    monkeypatch.setenv("SMTP_PASSWORD", "dummy-smtp-secret")
    monkeypatch.setenv("SMTP_FROM", "alerts@example.com")

    # 2. Success with STARTTLS + IST time + "This wasn't me"
    mock_smtp_inst = MagicMock()
    with patch("app.security.smtplib.SMTP") as mock_smtp_cls:
        mock_smtp_cls.return_value.__enter__.return_value = mock_smtp_inst
        res_ok = client.post("/api/auth/test-email")
        assert res_ok.status_code == 200
        assert res_ok.json()["sent"] is True
        assert mock_smtp_inst.starttls.called
        sent_msg = mock_smtp_inst.send_message.call_args[0][0]
        body = sent_msg.get_content()
        assert "IST" in body
        assert "This wasn't me" in body

    # 3. Auth failure -> retries once (2 attempts), returns 502 without leaking secret, logs audit
    with patch("app.security.smtplib.SMTP") as mock_smtp_cls:
        inst = MagicMock()
        inst.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Invalid SMTP key")
        mock_smtp_cls.return_value.__enter__.return_value = inst
        res_auth_fail = client.post("/api/auth/test-email")
        assert res_auth_fail.status_code == 502
        assert "Invalid SMTP key" not in res_auth_fail.text
        assert inst.login.call_count == 2

    # 4. Timeout -> retries once, logs email_delivery_failed
    with patch("app.security.smtplib.SMTP", side_effect=TimeoutError("timed out")) as mock_smtp_cls:
        res_timeout = client.post("/api/auth/test-email")
        assert res_timeout.status_code == 502
        assert mock_smtp_cls.call_count == 2

    logs = client.get("/api/auth/security-activity").json()
    assert any(l["action"] == "email_delivery_failed" and l["result"] == "failed" for l in logs)

    # 5. Per-account rate limit (5/hr/type)
    sec_mod._EMAIL_RATE_BUCKETS.clear()
    with patch("app.security.smtplib.SMTP") as mock_smtp_cls:
        mock_smtp_cls.return_value.__enter__.return_value = MagicMock()
        for _ in range(5):
            assert sec_mod.send_security_alert_email(
                "alex@example.com", "New Device Login", "Login detected", async_send=False
            ) is True
        assert sec_mod.send_security_alert_email(
            "alex@example.com", "New Device Login", "Login detected", async_send=False
        ) is False
