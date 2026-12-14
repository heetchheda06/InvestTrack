import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
SAMPLES_DIR = ROOT_DIR / "samples"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_server(url: str, timeout: float = 25.0) -> None:
    import httpx

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.4)
    raise RuntimeError(f"Server did not start at {url} within {timeout}s")


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("e2e_db")
    db_path = tmp_dir / "e2e_test.db"
    port = _free_port()

    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["MONGODB_URI"] = ""  # Force isolated SQLite test DB
    env["INVESTTRACK_COOKIE_SECURE"] = "false"
    env["INVESTTRACK_ALLOWED_ORIGINS"] = f"http://127.0.0.1:{port},http://localhost:{port}"
    env["GEMINI_API_KEY"] = ""
    env["ANTHROPIC_API_KEY"] = ""

    log_file = open(tmp_dir / "uvicorn.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_for_server(f"{base_url}/api/health")
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.close()


def test_full_browser_e2e_journey(live_server, tmp_path):
    console_errors = []
    page_errors = []
    server_5xx = []
    api_4xx = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 840})
        page = context.new_page()

        page.on(
            "console",
            lambda msg: console_errors.append(msg.text)
            if msg.type == "error"
            else None,
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        api_calls = []
        page.on(
            "request",
            lambda req: api_calls.append(f"{req.method} {req.url}")
            if "/api/" in req.url
            else None,
        )
        page.on(
            "response",
            lambda res: (
                server_5xx.append(f"{res.status} {res.url}")
                if res.status >= 500
                else (
                    api_4xx.append(f"{res.status} {res.url}")
                    if res.status >= 400 and "/api/" in res.url
                    else None
                )
            ),
        )

        js_cache = {}

        def _rewrite_api_base(route):
            url = route.request.url
            if url not in js_cache:
                resp = route.fetch()
                js_cache[url] = (
                    resp.status,
                    resp.text().replace(
                        "https://investtrack-67xu.onrender.com/api", "/api"
                    ),
                )
            status, body = js_cache[url]
            route.fulfill(
                status=status,
                content_type="application/javascript; charset=utf-8",
                body=body,
            )

        page.route("**/assets/*.js", _rewrite_api_base)

        # 1. Verify loading screen error state when /api/auth/me fails
        page.route("**/api/auth/me", lambda route: route.abort())
        page.goto(live_server)
        page.get_by_text("Can't reach the server").wait_for(timeout=10000)
        assert page.get_by_role("button", name="Retry").is_visible()
        page.unroute("**/api/auth/me")
        console_errors.clear()

        # 2. Reload & complete 3-step first-time setup
        try:
            page.goto(live_server)
            page.locator("#setup-name").wait_for(timeout=15000)
            page.locator("#setup-name").fill("Alex Joseph")
            page.locator("#setup-email").fill("alex@example.com")
            page.locator("#setup-username").fill("alexjoseph")
            page.locator("#setup-password").fill("Invest#Track2026")
            page.get_by_role("button", name="Create Account & Continue").click()

            # Recovery codes screen
            page.get_by_text("Save your recovery codes").wait_for(timeout=35000)
        except Exception:
            txt = page.locator("body").inner_text()
            print("STEP2 BODY:", txt[-500:], "API_CALLS:", api_calls, "4XX:", api_4xx, "CONSOLE:", console_errors)
            raise
        page.get_by_role("button", name="I saved them — Continue to Step 2").click()

        # Step 2: Set PIN using the two PinKeypad widgets
        page.get_by_text("Set your 4–6 digit PIN").wait_for(timeout=10000)
        keypads = page.locator("[aria-label='Security PIN'], [aria-label='Confirm Security PIN']")
        for kp_idx in range(2):
            kp = keypads.nth(kp_idx)
            for digit in ("4", "8", "2", "9"):
                kp.get_by_role("button", name=digit, exact=True).click()
        page.get_by_role("button", name="Save PIN & Continue").click()

        # Step 3: Password confirm
        page.get_by_text("Confirm your password").wait_for(timeout=10000)
        page.locator("#step3-pw").fill("Invest#Track2026")
        page.get_by_role("button", name="Unlock InvestTrack").click()

        # Dashboard loaded
        page.get_by_text("Active Profile:").wait_for(timeout=12000)
        assert "Self" in page.locator("body").inner_text()

        # 3. Investments: Verify Gold & Crypto are gone, Add Stock with live preview
        page.get_by_role("link", name="Investments").click()
        page.get_by_role("tablist").wait_for(timeout=10000)
        tab_text = page.get_by_role("tablist").inner_text()
        assert "Gold" not in tab_text
        assert "Crypto" not in tab_text

        page.get_by_role("button", name="Add Investment").first.click()
        page.get_by_placeholder("e.g. Tata Consultancy Services").fill("Coal India")
        page.get_by_placeholder("e.g. Zerodha Kite").fill("Groww")
        # Current price, Quantity, Average Buy Price
        drawer = page.locator(".drawer-panel")
        drawer.locator("input[type='number']").nth(0).fill("390")
        drawer.locator("input[type='number']").nth(1).fill("4")
        drawer.locator("input[type='number']").nth(2).fill("403")
        assert "1,612.00" in drawer.inner_text()
        assert "1,560.00" in drawer.inner_text()
        drawer.get_by_role("button", name="Add Investment").click()
        page.get_by_text("Coal India").wait_for(timeout=10000)

        # 4. Add FD & verify automatic maturity + warning note
        page.get_by_role("button", name="Add Investment").first.click()
        drawer = page.locator(".drawer-panel")
        drawer.locator("select").first.select_option("fd")
        drawer.get_by_placeholder("e.g. HDFC Bank 1-Year FD").fill("HDFC 1-Year FD")
        drawer.get_by_placeholder("e.g. 200000").fill("200000")
        drawer.get_by_placeholder("e.g. 7.0").fill("7")
        # Verify FD tenure grid layout & no overlap/overflow across 360px, 768px, 1280px
        drawer.locator("#fd-tenure-years").fill("0")
        drawer.locator("#fd-tenure-months").fill("14")
        drawer.get_by_text("Adjusted to 1 year, 2 months").wait_for(timeout=3000)
        drawer.locator("#fd-tenure-days").fill("30")
        for vp in ({"width": 360, "height": 800}, {"width": 768, "height": 1024}, {"width": 1280, "height": 840}, {"width": 844, "height": 390}):
            page.set_viewport_size(vp)
            geom = page.evaluate("""() => {
                const d = document.querySelector('.drawer-panel');
                const mb = document.querySelector('.modal-body');
                const mf = document.querySelector('.modal-footer');
                const y = document.getElementById('fd-tenure-years').getBoundingClientRect();
                const m = document.getElementById('fd-tenure-months').getBoundingClientRect();
                const da = document.getElementById('fd-tenure-days').getBoundingClientRect();
                const meta = document.querySelector('.tenure-meta').getBoundingClientRect();
                const dr = d.getBoundingClientRect();
                const mfr = mf.getBoundingClientRect();
                return {
                    drawerOverflow: d.scrollWidth - d.clientWidth,
                    bodyOverflow: mb.scrollWidth - mb.clientWidth,
                    footerVisible: mfr.bottom <= window.innerHeight + 1 && mfr.height >= 44,
                    mfrTop: Math.round(mfr.top), mfrBottom: Math.round(mfr.bottom), mfrH: Math.round(mfr.height),
                    drTop: Math.round(dr.top), drBottom: Math.round(dr.bottom), drH: Math.round(dr.height),
                    winH: window.innerHeight,
                    yTop: Math.round(y.top), mTop: Math.round(m.top), dTop: Math.round(da.top),
                    yH: Math.round(y.height), mH: Math.round(m.height), dH: Math.round(da.height),
                    yRight: y.right, mLeft: m.left, mRight: m.right, dLeft: da.left, dRight: da.right,
                    drRight: dr.right, metaTop: meta.top, dBottom: da.bottom
                };
            }""")
            assert geom["drawerOverflow"] <= 1, f"Drawer horizontal scroll at {vp}: {geom}"
            assert geom["bodyOverflow"] <= 1, f"Modal body horizontal scroll at {vp}: {geom}"
            assert geom["footerVisible"], f"Sticky footer not visible at {vp}: {geom}"
            assert abs(geom["yTop"] - geom["mTop"]) <= 1 and abs(geom["mTop"] - geom["dTop"]) <= 1
            assert abs(geom["yH"] - geom["mH"]) <= 1 and abs(geom["mH"] - geom["dH"]) <= 1
            assert geom["yRight"] < geom["mLeft"] and geom["mRight"] < geom["dLeft"]
            assert geom["dRight"] <= geom["drRight"] + 1
            assert geom["metaTop"] >= geom["dBottom"] - 1
        page.set_viewport_size({"width": 1280, "height": 840})
        # Reset back to 1 year 0 months 0 days for worked example assertion
        drawer.locator("#fd-tenure-years").fill("1")
        drawer.locator("#fd-tenure-months").fill("0")
        drawer.locator("#fd-tenure-days").fill("0")
        drawer.get_by_text("Please double-check the maturity amount").wait_for(timeout=5000)
        assert "2,14,372" in drawer.inner_text()
        drawer.get_by_role("button", name="Add Investment").click()
        page.get_by_text("HDFC 1-Year FD").wait_for(timeout=10000)

        # 5. Family Profiles: create Spouse, verify BUG-01 reload persistence & Family Overview
        page.goto(f"{live_server}/profiles")
        page.get_by_text("Manage Family Profiles").wait_for(timeout=10000)
        page.get_by_role("button", name="Add Family Member").first.click()
        p_drawer = page.locator(".drawer-panel")
        p_drawer.get_by_placeholder("e.g. Priya").fill("Priya")
        p_drawer.get_by_role("button", name="Save Profile").click()
        page.get_by_text("Priya").wait_for(timeout=10000)

        # Reload page to verify BUG-01 fix (stays logged in without ProfilePicker re-appearing)
        page.reload()
        page.get_by_text("Manage Family Profiles").wait_for(timeout=12000)

        page.get_by_role("link", name="Family").click()
        page.get_by_role("heading", name="Family Overview").wait_for(timeout=10000)
        assert "Priya" in page.locator("body").inner_text()

        # 6. Smart Import: upload CSV sample and review
        page.get_by_role("link", name="Smart Import").click()
        page.get_by_text("Drag & drop investment files here").wait_for(timeout=10000)
        page.locator("input[type='file']").set_input_files(
            str(SAMPLES_DIR / "portfolio_sample.csv")
        )
        page.locator("input[type='checkbox']").check()
        page.get_by_role("button", name="Scan with AI").click()
        page.get_by_text("items found").wait_for(timeout=15000)
        page.get_by_role("button", name="Select all high-confidence").click()

        # 7. Transactions & Responsive checks (360px, 768px, 1280px)
        page.get_by_role("link", name="Transactions").click()
        page.get_by_role("link", name="Coal India").wait_for(timeout=10000)

        for vp in (
            {"width": 320, "height": 640},
            {"width": 360, "height": 800},
            {"width": 390, "height": 844},
            {"width": 430, "height": 932},
            {"width": 768, "height": 1024},
            {"width": 1024, "height": 768},
            {"width": 1280, "height": 800},
            {"width": 1920, "height": 1080},
            {"width": 844, "height": 390},
        ):
            page.set_viewport_size(vp)
            overflow = page.evaluate(
                "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            assert overflow <= 4, f"Horizontal overflow {overflow}px at {vp}"
        # Verify mobile bottom nav is visible on phones (<640px)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.locator(".mobile-bottom-nav").is_visible()

        # 8. Settings: Reduce Effects & Logout
        page.set_viewport_size({"width": 1280, "height": 840})
        page.get_by_role("link", name="Settings").click()
        page.get_by_text("3D Visuals & Audio").wait_for(timeout=10000)
        page.get_by_label("Reduce effects").check()
        assert page.evaluate("() => localStorage.getItem('investtrack_reduce_effects')") == "true"

        browser.close()

    assert not page_errors, f"Uncaught page errors: {page_errors}"
    assert not server_5xx, f"Server 5xx errors: {server_5xx}"
    assert not console_errors, f"Browser console errors: {console_errors}"
