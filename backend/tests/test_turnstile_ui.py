import json
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def live_server_url(tmp_path):
    dist_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not dist_dir.is_dir():
        pytest.skip("frontend/dist not built")

    db_file = tmp_path / "ui_turnstile.db"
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
    config = uvicorn.Config(app, host="127.0.0.1", port=18765, log_level="warning")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(40):
        if server.started:
            break
        time.sleep(0.1)
    try:
        yield "http://127.0.0.1:18765"
    finally:
        server.should_exit = True
        t.join(timeout=5)
        app.dependency_overrides.clear()


def test_turnstile_widget_renders_on_protected_forms(live_server_url):
    captured_requests = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()

        # Controllable Turnstile stub that tracks render & reset calls
        page.route(
            "https://challenges.cloudflare.com/**",
            lambda route: route.fulfill(
                status=200,
                content_type="application/javascript",
                body="""
                window.__tsResets = 0;
                window.__tsCb = null;
                window.turnstile = {
                  render: (el, opts) => {
                    el.innerHTML = '<div class="cf-stub">Turnstile</div>';
                    window.__tsCb = opts.callback;
                    return 'w1';
                  },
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
                body='{"authenticated": false, "needs_setup": true, "user": null}',
            ),
        )

        def handle_step1(route):
            captured_requests.append(("step1", json.loads(route.request.post_data or "{}")))
            route.fulfill(
                status=401,
                content_type="application/json",
                body='{"detail": "Invalid credentials."}',
            )

        def handle_otp(route):
            captured_requests.append(("otp", json.loads(route.request.post_data or "{}")))
            route.fulfill(
                status=200,
                content_type="application/json",
                body='{"message": "Sent"}',
            )

        page.route("**/api/auth/step1", handle_step1)
        page.route("**/api/auth/forgot/request-otp", handle_otp)
        page.goto(live_server_url, wait_until="domcontentloaded")

        # 1. Sign up renders Turnstile widget and disables submit until token exists
        page.wait_for_selector('[data-testid="turnstile-widget"]', timeout=10000)
        assert page.locator('[data-testid="turnstile-widget"]').is_visible()
        assert page.get_by_role("button", name="Create Account & Continue").is_disabled()

        # 2. Switch to Sign In -> disabled until token, enabled after token, sends token, resets on failure
        page.get_by_role("tab", name="Sign In").click()
        page.wait_for_selector('[data-testid="turnstile-widget"]')
        signin_btn = page.get_by_role("button", name="Continue to PIN")
        assert signin_btn.is_disabled()

        page.evaluate("window.__tsCb('ui-tok-1')")
        assert signin_btn.is_enabled()

        page.fill("#login-id", "alex@example.com")
        page.fill("#login-pw", "StrongPassword!123")
        signin_btn.click()
        page.wait_for_timeout(300)
        assert any(kind == "step1" and body.get("turnstile_token") == "ui-tok-1" for kind, body in captured_requests)
        assert page.evaluate("window.__tsResets") >= 1

        # 3. Forgot password -> renders Turnstile widget & Send OTP gated until token
        page.get_by_role("button", name="Forgot password?").click()
        page.wait_for_selector('[data-testid="turnstile-widget"]')
        otp_btn = page.get_by_role("button", name="Send code")
        assert otp_btn.is_disabled()
        page.evaluate("window.__tsCb('ui-tok-2')")
        assert otp_btn.is_enabled()
        page.fill('input[placeholder="Email or username"]', "alex@example.com")
        otp_btn.click()
        page.wait_for_timeout(300)
        assert any(kind == "otp" and body.get("turnstile_token") == "ui-tok-2" for kind, body in captured_requests)

        # 4. Forgot email/username -> renders Turnstile widget
        page.get_by_role("button", name="Back to sign in").click()
        page.get_by_role("button", name="Forgot email/username?").click()
        page.wait_for_selector('[data-testid="turnstile-widget"]')
        assert page.locator('[data-testid="turnstile-widget"]').is_visible()

        browser.close()
