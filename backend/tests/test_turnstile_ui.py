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
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        # Stub Cloudflare Turnstile script so test runs offline without external network
        page.route(
            "https://challenges.cloudflare.com/**",
            lambda route: route.fulfill(
                status=200,
                content_type="application/javascript",
                body="window.turnstile = { render: (el, opts) => { el.innerHTML = '<div class=\"cf-stub\">Turnstile</div>'; opts.callback('stub-tok'); return 'w1'; }, remove: () => {} };",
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
        page.on("console", lambda msg: print("BROWSER CONSOLE:", msg.type, msg.text))
        page.on("pageerror", lambda err: print("BROWSER PAGEERROR:", err))
        page.goto(live_server_url, wait_until="domcontentloaded")

        # 1. Sign up (first-launch) renders Turnstile widget
        try:
            page.wait_for_selector('[data-testid="turnstile-widget"]', timeout=10000)
        except Exception:
            print("BODY TEXT:", page.inner_text("body")[:500])
            raise
        assert page.locator('[data-testid="turnstile-widget"]').is_visible()

        # 2. Switch to Sign In tab -> renders Turnstile widget
        page.get_by_role("tab", name="Sign In").click()
        page.wait_for_selector('[data-testid="turnstile-widget"]')
        assert page.locator('[data-testid="turnstile-widget"]').is_visible()

        # 3. Forgot password -> renders Turnstile widget
        page.get_by_role("button", name="Forgot password?").click()
        page.wait_for_selector('[data-testid="turnstile-widget"]')
        assert page.locator('[data-testid="turnstile-widget"]').is_visible()

        # 4. Back -> Forgot email/username -> renders Turnstile widget
        page.get_by_role("button", name="Back to sign in").click()
        page.get_by_role("button", name="Forgot email/username?").click()
        page.wait_for_selector('[data-testid="turnstile-widget"]')
        assert page.locator('[data-testid="turnstile-widget"]').is_visible()

        browser.close()
