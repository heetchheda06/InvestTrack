import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.calculations import calculate_fd_maturity
from app.database import Base, get_db
from app.main import app
from app.models import Profile, User
from app.security import CSRF_COOKIE_NAME


@pytest.fixture()
def qa_env(tmp_path):
    db_file = tmp_path / "qa_api.db"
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
        db = TestingSessionLocal()
        try:
            yield c, db
        finally:
            db.close()
    app.dependency_overrides.clear()


def _register_and_login(client: TestClient, pw="Invest#Track2026", pin="4829"):
    s1 = client.post(
        "/api/auth/setup",
        json={
            "name": "QA User",
            "email": "qa@example.com",
            "username": "qauser",
            "password": pw,
        },
    )
    assert s1.status_code == 201
    s2 = client.post(
        "/api/auth/step2/set-pin",
        json={"step_token": s1.json()["step_token"], "pin": pin, "confirm_pin": pin},
    )
    assert s2.status_code == 200
    s3 = client.post(
        "/api/auth/step3",
        json={"step_token": s2.json()["step_token"], "password": pw},
    )
    assert s3.status_code == 200
    client.headers.update({"X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME, "")})
    return s1.json()["recovery_codes"]


def test_security_headers_csrf_unauth_and_hashing(qa_env):
    client, db = qa_env

    # Unauthenticated access returns 401 on all protected endpoints
    for ep in (
        "/api/investments",
        "/api/transactions",
        "/api/portfolio/summary",
        "/api/alerts",
        "/api/profiles",
        "/api/family/overview",
        "/api/smart-import/template",
        "/api/data/transactions/csv",
    ):
        r = client.get(ep)
        assert r.status_code == 401, f"{ep} returned {r.status_code}"

    # Security headers on /api/health
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.headers.get("X-Content-Type-Options") == "nosniff"
    assert h.headers.get("X-Frame-Options") == "DENY"
    assert h.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert h.headers.get("Cache-Control") == "no-store"

    # Weak PINs rejected
    _register_and_login(client)
    for weak_pin in ("1234", "0000", "1111", "4321", "9999"):
        bad_p = client.post(
            "/api/profiles",
            json={"name": "Weak", "relationship": "Spouse", "pin": weak_pin},
        )
        assert bad_p.status_code == 422, f"Weak PIN {weak_pin} was accepted"

    # CSRF enforcement on mutating request
    saved_csrf = client.headers.pop("X-CSRF-Token")
    no_csrf = client.post(
        "/api/investments",
        json={"name": "No CSRF", "asset_type": "other", "current_value": 100},
    )
    assert no_csrf.status_code == 403
    client.headers["X-CSRF-Token"] = saved_csrf

    # Change password & change PIN require current value
    bad_cpw = client.post(
        "/api/auth/change-password",
        json={"current_password": "WrongPassword!1", "new_password": "NewStrong#Password9"},
    )
    assert bad_cpw.status_code == 401
    bad_cpin = client.post(
        "/api/auth/change-pin",
        json={"current_pin": "9998", "new_pin": "7391"},
    )
    assert bad_cpin.status_code == 401

    # Argon2 hashes in DB (no plaintext)
    u = db.query(User).first()
    assert u.password_hash.startswith("$argon2")
    assert u.pin_hash.startswith("$argon2")
    prof = client.post(
        "/api/profiles",
        json={"name": "PinUser", "relationship": "Father", "pin": "7391"},
    ).json()
    p_row = db.query(Profile).filter(Profile.id == prof["id"]).first()
    assert p_row.pin_hash.startswith("$argon2")


def test_fd_five_calculator_cases():
    # 1. ₹2,00,000 @ 7% for 1 year quarterly (standard) -> 214371.81
    m1, _, _, _ = calculate_fd_maturity(200000, 7.0, 1, "years", date(2025, 1, 1), compounding_frequency="quarterly", fd_calc_method="standard")
    assert m1 == 214371.81

    # 2. ₹1,00,000 @ 8% for 2 years yearly (standard) -> 116640.00
    m2, _, _, _ = calculate_fd_maturity(100000, 8.0, 2, "years", date(2025, 1, 1), compounding_frequency="yearly", fd_calc_method="standard")
    assert m2 == 116640.00

    # 3. ₹1,00,000 @ 6% for 6 months monthly (standard): with dates (181/365) -> 103012.41; without dates (6/12) -> 103037.75
    m3, _, _, _ = calculate_fd_maturity(100000, 6.0, 6, "months", date(2025, 1, 1), compounding_frequency="monthly", fd_calc_method="standard")
    assert m3 == 103012.41
    m3_nodate, _, _, _ = calculate_fd_maturity(100000, 6.0, 6, "months", None, compounding_frequency="monthly", fd_calc_method="standard")
    assert m3_nodate == 103037.75

    # 4. ₹1,00,000 @ 7.5% for 2 years half-yearly (standard) -> 115865.04
    m4, _, _, _ = calculate_fd_maturity(100000, 7.5, 2, "years", date(2025, 1, 1), compounding_frequency="half_yearly", fd_calc_method="standard")
    assert m4 == 115865.04

    # 5. ₹1,00,000 @ 7.3% for 100 days simple -> 102000.00
    m5, _, _, _ = calculate_fd_maturity(100000, 7.3, 100, "days", date(2025, 1, 1), compounding_frequency="simple")
    assert m5 == 102000.00


def test_stock_weighted_average_sell_and_empty_price(qa_env):
    client, _ = qa_env
    _register_and_login(client)

    # Stock with empty current_price -> 0 value fallback, no crash
    inv = client.post(
        "/api/investments",
        json={"name": "TCS", "asset_type": "stock_etf", "symbol": "TCS.NS"},
    ).json()
    assert inv["metrics"]["current_value"] == 0.0

    # Buy 10 @ 3000, then buy 10 @ 4000 -> weighted avg = 3500
    client.post(
        "/api/transactions",
        json={"investment_id": inv["id"], "type": "buy", "date": "2025-01-01", "quantity": 10, "price": 3000},
    )
    client.post(
        "/api/transactions",
        json={"investment_id": inv["id"], "type": "buy", "date": "2025-02-01", "quantity": 10, "price": 4000},
    )
    inv_after_buy = client.get(f"/api/investments/{inv['id']}").json()
    assert inv_after_buy["metrics"]["units_held"] == 20.0
    assert inv_after_buy["metrics"]["average_buy_price"] == 3500.0

    # Sell 5 @ 4200 -> realised P&L = 5 * (4200 - 3500) = 3500
    client.post(
        "/api/transactions",
        json={"investment_id": inv["id"], "type": "sell", "date": "2025-03-01", "quantity": 5, "price": 4200},
    )
    inv_after_sell = client.get(f"/api/investments/{inv['id']}").json()
    assert inv_after_sell["metrics"]["units_held"] == 15.0
    assert inv_after_sell["metrics"]["realised_pnl"] == 3500.0


def test_edge_cases_sqli_xss_leap_day_and_500_tx_performance(qa_env):
    client, _ = qa_env
    _register_and_login(client)

    # Special chars, emoji, XSS payload, SQLi in search
    xss_name = "🚀 Nifty & Co. <script>alert(1)</script>"
    inv = client.post(
        "/api/investments",
        json={"name": xss_name, "asset_type": "other", "current_value": 1234567890.55},
    )
    assert inv.status_code == 201
    inv_id = inv.json()["id"]

    sqli_search = client.get("/api/investments", params={"search": "' OR 1=1 --"})
    assert sqli_search.status_code == 200
    assert sqli_search.json() == []

    # Leap-day date + negative validation
    leap_tx = client.post(
        "/api/transactions",
        json={"investment_id": inv_id, "type": "deposit", "date": "2024-02-29", "amount": 50000},
    )
    assert leap_tx.status_code == 201

    neg_tx = client.post(
        "/api/transactions",
        json={"investment_id": inv_id, "type": "deposit", "date": "2025-01-01", "amount": -100},
    )
    assert neg_tx.status_code == 422

    # 500 transactions performance test (< 2.5s for summary)
    for i in range(500):
        d = (date(2024, 1, 1) + timedelta(days=i % 360)).isoformat()
        r = client.post(
            "/api/transactions",
            json={"investment_id": inv_id, "type": "deposit", "date": d, "amount": 1000},
        )
        assert r.status_code == 201

    t0 = time.monotonic()
    summary = client.get("/api/portfolio/summary")
    tx_list = client.get("/api/transactions")
    elapsed = time.monotonic() - t0
    assert summary.status_code == 200
    assert tx_list.status_code == 200
    assert len(tx_list.json()) == 501
    assert elapsed < 2.5, f"Portfolio summary + 501 txs took {elapsed:.2f}s"
