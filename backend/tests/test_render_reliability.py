import importlib
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from pymongo.errors import AutoReconnect

from app import store as store_mod
from app.main import app


def test_health_and_db_health_endpoints():
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}

        rdb = client.get("/api/health/db")
        assert rdb.status_code == 200
        body = rdb.json()
        assert body["status"] == "ok"
        assert body["db"] in ("sqlite", "mongodb")
        assert "latency_ms" in body


def test_mongo_reconnect_after_dropped_connection(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017/test")
    monkeypatch.setenv("MONGODB_DB_NAME", "investtrack_test")

    calls = {"ping": 0, "clients": 0}

    class FakeAdmin:
        def command(self, cmd):
            assert cmd == "ping"
            calls["ping"] += 1
            if calls["ping"] == 1:
                raise AutoReconnect("connection reset by peer")
            return {"ok": 1}

    class FakeCollection:
        def create_index(self, *args, **kwargs):
            return "idx"

    class FakeDB:
        def __getitem__(self, _name):
            return FakeCollection()

    class FakeClient:
        def __init__(self, *args, **kwargs):
            calls["clients"] += 1
            self.admin = FakeAdmin()

        def __getitem__(self, _name):
            return FakeDB()

        def close(self):
            pass

    monkeypatch.setattr(store_mod, "MongoClient", FakeClient)
    store_mod.close_mongo()
    try:
        store_mod.ping_mongo()
        assert calls["ping"] == 2
        assert calls["clients"] == 2
    finally:
        store_mod.close_mongo()


def test_require_mongodb_missing_fails_clearly(monkeypatch):
    monkeypatch.setenv("REQUIRE_MONGODB", "true")
    monkeypatch.delenv("MONGODB_URI", raising=False)
    with pytest.raises(RuntimeError, match="MONGODB_URI is required"):
        with TestClient(app):
            pass


def test_session_survives_app_restart(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base, get_db
    import app.security as sec_mod

    db_file = tmp_path / "restart_persist.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setenv("MONGODB_URI", "")
    monkeypatch.setenv("INVESTTRACK_SECRET_KEY", "super-stable-render-secret-key-2026")
    importlib.reload(sec_mod)

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client1:
            pw = "StrongPassword!123"
            s1 = client1.post(
                "/api/auth/setup",
                json={
                    "name": "Alex Joseph",
                    "email": "alex@example.com",
                    "username": "alexjoseph",
                    "password": pw,
                },
            ).json()
            s2 = client1.post(
                "/api/auth/step2/set-pin",
                json={"step_token": s1["step_token"], "pin": "2580", "confirm_pin": "2580"},
            ).json()
            client1.post("/api/auth/step3", json={"step_token": s2["step_token"], "password": pw})
            cookies = dict(client1.cookies)

        # Simulate process restart: reload security module with same env secret and new client
        importlib.reload(sec_mod)
        with TestClient(app, cookies=cookies) as client2:
            me = client2.get("/api/auth/me")
            assert me.status_code == 200
            assert me.json()["authenticated"] is True
            invs = client2.get("/api/investments")
            assert invs.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_frontend_cold_start_wakeup_and_timeout(tmp_path):
    backend_dir = Path(__file__).resolve().parents[1]
    db_path = tmp_path / "coldstart_e2e.db"
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["MONGODB_URI"] = ""
    env["INVESTTRACK_COOKIE_SECURE"] = "false"
    env["INVESTTRACK_ALLOWED_ORIGINS"] = f"http://127.0.0.1:{port},http://localhost:{port}"

    log_file = open(tmp_path / "uvicorn.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(backend_dir),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        import httpx

        for _ in range(40):
            try:
                if httpx.get(f"{base_url}/api/health", timeout=1.0).status_code == 200:
                    break
            except Exception:
                time.sleep(0.3)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()

            js_cache = {}

            def _rewrite_api_base(route):
                url = route.request.url
                if url not in js_cache:
                    resp = route.fetch()
                    js_cache[url] = (
                        resp.status,
                        resp.text().replace("https://investtrack-67xu.onrender.com/api", "/api"),
                    )
                status, body = js_cache[url]
                route.fulfill(status=status, content_type="application/javascript; charset=utf-8", body=body)

            page.route("**/assets/*.js", _rewrite_api_base)

            # Case 1: 503 for >3s from first /api/auth/me call then 200 -> shows "Waking up the server..." then recovers
            first_call = {"ts": None}

            def _slow_then_ok(route):
                if first_call["ts"] is None:
                    first_call["ts"] = time.monotonic()
                if time.monotonic() - first_call["ts"] < 4.5:
                    route.fulfill(status=503, body="Service Unavailable")
                else:
                    route.continue_()

            page.route("**/api/auth/me", _slow_then_ok)
            page.goto(base_url)
            page.get_by_text("Waking up the server, this can take up to a minute").wait_for(timeout=10000)
            page.locator("#setup-name").wait_for(timeout=15000)
            page.unroute("**/api/auth/me")

            # Case 2: 503 past wake budget -> shows "Server is taking too long" + Retry
            page.add_init_script("window.__INVESTTRACK_WAKE_BUDGET_MS = 3500;")
            page.route("**/api/auth/me", lambda route: route.fulfill(status=503, body="Asleep"))
            page.goto(base_url)
            page.get_by_text("Server is taking too long").wait_for(timeout=10000)
            assert page.get_by_role("button", name="Retry").is_visible()

            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.close()
