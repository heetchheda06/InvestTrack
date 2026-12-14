import json
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import OtpCode
from app.security import CSRF_COOKIE_NAME, hash_secret


@pytest.fixture()
def otp_client(tmp_path, monkeypatch):
    monkeypatch.setenv("INVESTTRACK_DISABLE_AUTH_DELAY", "true")
    db_file = tmp_path / "otp_err.db"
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


def test_wrong_otp_returns_400_counts_attempts_and_invalidates_after_5(otp_client):
    client, db = otp_client
    client.post("/api/auth/logout")

    # Seed a known valid OTP for reset_pin
    from datetime import datetime, timedelta, timezone
    otp_row = OtpCode(
        user_id=1,
        purpose="reset_pin",
        code_hash=hash_secret("654321"),
        expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=10),
    )
    db.add(otp_row)
    db.commit()

    # Unknown account (from separate IP so it doesn't consume alex's IP quota) -> generic 400 JSON, no attempts_left enumeration
    unk = client.post(
        "/api/auth/reset/pin",
        json={
            "identifier": "nobody@example.com",
            "verification_type": "otp",
            "credential": "000000",
            "new_pin": "7410",
        },
        headers={"X-Forwarded-For": "10.0.0.99"},
    )
    assert unk.status_code == 400
    assert unk.json()["code"] == "INVALID_OTP"
    assert "attempts_left" not in unk.json()

    # 4 wrong attempts count down 4, 3, 2, 1
    for expected_left in (4, 3, 2, 1):
        res = client.post(
            "/api/auth/reset/pin",
            json={
                "identifier": "alex@example.com",
                "verification_type": "otp",
                "credential": "000000",
                "new_pin": "7410",
            },
        )
        assert res.status_code == 400
        body = res.json()
        assert body["code"] == "INVALID_OTP"
        assert "That code is incorrect or has expired" in body["detail"]
        assert body["attempts_left"] == expected_left

    # 5th wrong attempt invalidates the OTP
    res5 = client.post(
        "/api/auth/reset/pin",
        json={
            "identifier": "alex@example.com",
            "verification_type": "otp",
            "credential": "000000",
            "new_pin": "7410",
        },
    )
    assert res5.status_code == 400
    assert res5.json()["attempts_left"] == 0

    # Even the previously valid OTP (654321) is now invalidated (6th attempt hits 429 lockout)
    db.expire_all()
    refreshed = db.query(OtpCode).filter(OtpCode.id == otp_row.id).first()
    assert refreshed.used_at is not None


def test_frontend_error_handling_4xx_vs_503_reconnecting(tmp_path):
    dist_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not dist_dir.is_dir():
        pytest.skip("frontend/dist not built")

    db_file = tmp_path / "ui_err.db"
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
    config = uvicorn.Config(app, host="127.0.0.1", port=18766, log_level="warning")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(40):
        if server.started:
            break
        time.sleep(0.1)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()

            page.route(
                "https://challenges.cloudflare.com/**",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/javascript",
                    body="""
                    window.__tsResets = 0;
                    window.__tsCb = null;
                    window.turnstile = {
                      render: (el, opts) => { el.innerHTML = '<div class="cf-stub">Turnstile</div>'; window.__tsCb = opts.callback; return 'w1'; },
                      reset: () => { window.__tsResets += 1; },
                      remove: () => {}
                    };
                    """,
                ),
            )
            page.route(
                "**/api/auth/me",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body='{"authenticated": false, "needs_setup": false, "user": null}',
                ),
            )
            page.goto("http://127.0.0.1:18766", wait_until="domcontentloaded")
            page.wait_for_selector('[data-testid="turnstile-widget"]', timeout=10000)

            def make_step1_handler(sc, d):
                return lambda route: route.fulfill(
                    status=sc,
                    content_type="application/json",
                    body=json.dumps({"detail": d}),
                )

            # Test 401, 403, 409, 429 on step1 -> never shows reconnecting, shows real message
            for status_code, detail, expected_sub in (
                (401, "Incorrect details", "Incorrect details"),
                (403, "Verification failed, please try again", "We couldn't confirm the security check. Please try again."),
                (409, "Account conflict", "Account conflict"),
                (429, "Too many failed attempts. Locked for 14m 59s.", "Too many attempts"),
            ):
                page.unroute("**/api/auth/step1")
                page.route("**/api/auth/step1", make_step1_handler(status_code, detail))
                page.evaluate("window.__tsCb('tok-1')")
                page.fill("#login-id", "alex@example.com")
                page.fill("#login-pw", "WrongPassword!123")
                page.get_by_role("button", name="Continue to PIN").click()
                page.wait_for_timeout(250)
                body_text = page.inner_text("body")
                assert expected_sub in body_text
                assert "Waking up" not in body_text
                assert "Reconnecting" not in body_text

            # Test wrong OTP on Forgot Password -> 400 INVALID_OTP shows invalid-code message, resets Turnstile, keeps email
            page.route(
                "**/api/auth/reset/password",
                lambda route: route.fulfill(
                    status=400,
                    content_type="application/json",
                    body=json.dumps({
                        "code": "INVALID_OTP",
                        "detail": "That code is incorrect or has expired. Check the code or request a new one.",
                        "attempts_left": 4,
                    }),
                ),
            )
            page.get_by_role("button", name="Forgot password?").click()
            page.wait_for_selector('[data-testid="turnstile-widget"]')
            resets_before = page.evaluate("window.__tsResets")
            page.evaluate("window.__tsCb('tok-otp')")
            page.fill('input[placeholder="Email or username"]', "alex@example.com")
            page.fill('input[placeholder*="482910"]', "000000")
            page.fill('input[autocomplete="new-password"]', "NewStrongPass!123")
            page.get_by_role("button", name="Reset Password").click()
            page.wait_for_timeout(250)
            body_text = page.inner_text("body")
            assert "That code is incorrect or has expired" in body_text
            assert "4 attempts left" in body_text
            assert "Waking up" not in body_text
            assert page.input_value('input[placeholder="Email or username"]') == "alex@example.com"
            assert page.evaluate("window.__tsResets") > resets_before

            # Test 503 on /api/auth/me -> shows cold-start retry/loader state
            me_calls = {"count": 0}
            page.unroute("**/api/auth/me")

            def handle_me_503(route):
                me_calls["count"] += 1
                if me_calls["count"] == 1:
                    route.fulfill(status=503, content_type="application/json", body='{"detail":"Starting"}')
                else:
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body='{"authenticated": false, "needs_setup": false, "user": null}',
                    )

            page.route("**/api/auth/me", handle_me_503)
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(3000)
            assert me_calls["count"] >= 2

            browser.close()
    finally:
        server.should_exit = True
        t.join(timeout=5)
        app.dependency_overrides.clear()
