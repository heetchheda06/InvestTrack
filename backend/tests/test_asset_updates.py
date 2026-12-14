from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.calculations import (
    ASSET_TYPE_LABELS,
    add_tenure,
    calculate_fd_accrued_value,
    calculate_fd_maturity,
    calculate_investment_metrics,
    diff_tenure,
    normalize_tenure,
)
from app.database import Base, get_db
from app.main import app
from app.models import ASSET_TYPES, Investment, Transaction
from app.security import CSRF_COOKIE_NAME
from app.store import SQLStore


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "test_updates.db"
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
        pw = "StrongPassword!123"
        s1 = c.post(
            "/api/auth/setup",
            json={
                "name": "Test User",
                "email": "test@example.com",
                "username": "testuser",
                "password": pw,
            },
        ).json()
        s2 = c.post(
            "/api/auth/step2/set-pin",
            json={"step_token": s1["step_token"], "pin": "2580", "confirm_pin": "2580"},
        ).json()
        c.post(
            "/api/auth/step3",
            json={"step_token": s2["step_token"], "password": pw},
        )
        c.headers.update({"X-CSRF-Token": c.cookies.get(CSRF_COOKIE_NAME, "")})
        db = TestingSessionLocal()
        try:
            yield c, db
        finally:
            db.close()
    app.dependency_overrides.clear()


def test_fd_maturity_calculations_and_manual_override():
    # Quarterly compounding: ₹2,00,000 at 7% for 1 year
    mat_q, int_q, yield_q, mat_date_y = calculate_fd_maturity(
        principal=200000,
        interest_rate=7.0,
        tenure_value=1,
        tenure_unit="years",
        start_date=date(2025, 1, 1),
        compounding_frequency="quarterly",
    )
    assert mat_date_y == date(2026, 1, 1)
    assert abs(mat_q - 214371.81) < 1.0
    assert abs(int_q - 14371.81) < 1.0
    assert abs(yield_q - 7.19) < 0.05

    # Monthly compounding
    mat_m, int_m, _, mat_date_m = calculate_fd_maturity(
        principal=100000,
        interest_rate=6.0,
        tenure_value=6,
        tenure_unit="months",
        start_date=date(2025, 1, 15),
        compounding_frequency="monthly",
    )
    assert mat_date_m == date(2025, 7, 15)
    assert mat_m > 103000.0
    assert int_m == round(mat_m - 100000.0, 2)

    # Yearly compounding
    mat_y, _, _, _ = calculate_fd_maturity(
        principal=100000,
        interest_rate=8.0,
        tenure_value=2,
        tenure_unit="years",
        start_date=date(2025, 1, 1),
        compounding_frequency="yearly",
    )
    assert mat_y == 116640.0

    # Simple interest with tenure in days
    mat_s, int_s, _, mat_date_d = calculate_fd_maturity(
        principal=100000,
        interest_rate=7.3,
        tenure_value=100,
        tenure_unit="days",
        start_date=date(2025, 1, 1),
        compounding_frequency="simple",
    )
    assert mat_date_d == date(2025, 4, 11)
    assert abs(int_s - 2000.0) < 1.0
    assert abs(mat_s - 102000.0) < 1.0

    # Accrued value stops growing at maturity
    v_at_mat = calculate_fd_accrued_value(
        [(date(2024, 1, 1), 100000.0)],
        interest_rate=7.0,
        as_of_date=date(2025, 1, 1),
        maturity_date=date(2025, 1, 1),
        compounding_frequency="quarterly",
    )
    v_after_mat = calculate_fd_accrued_value(
        [(date(2024, 1, 1), 100000.0)],
        interest_rate=7.0,
        as_of_date=date(2026, 6, 1),
        maturity_date=date(2025, 1, 1),
        compounding_frequency="quarterly",
    )
    assert v_at_mat == v_after_mat

    # Manual maturity override respected in metrics
    fd_inv = {
        "id": 1,
        "name": "Bank FD",
        "asset_type": "fd",
        "principal_amount": 200000.0,
        "interest_rate": 7.0,
        "tenure_value": 1,
        "tenure_unit": "years",
        "compounding_frequency": "quarterly",
        "start_date": date(2025, 1, 1),
        "maturity_date": date(2026, 1, 1),
        "maturity_amount": 214500.0,
        "maturity_amount_is_manual": True,
    }
    m = calculate_investment_metrics(fd_inv, [], as_of_date=date(2026, 2, 1))
    assert m.fd_maturity_amount == 214500.0
    assert m.fd_interest_earned == 14500.0
    assert m.current_value == 214500.0


def test_mutual_fund_math_sip_transitions_and_portfolio_total(client_and_db):
    client, _ = client_and_db

    # Active SIP without sip_amount should be rejected
    bad = client.post(
        "/api/investments",
        json={
            "name": "Bad MF",
            "asset_type": "mutual_fund",
            "invested_amount": 50000,
            "current_value": 55000,
            "sip_status": "active",
        },
    )
    assert bad.status_code == 422

    # Valid active MF without transactions -> approximate XIRR & gain/loss math
    res = client.post(
        "/api/investments",
        json={
            "name": "Nifty 50 Index Fund",
            "asset_type": "mutual_fund",
            "platform": "HDFC AMC",
            "invested_amount": 100000,
            "current_value": 115000,
            "sip_status": "active",
            "sip_amount": 5000,
            "sip_frequency": "monthly",
            "sip_day": 10,
            "sip_start_date": (date.today() - timedelta(days=200)).isoformat(),
        },
    )
    assert res.status_code == 201
    mf = res.json()
    assert mf["metrics"]["total_invested"] == 100000.0
    assert mf["metrics"]["current_value"] == 115000.0
    assert mf["metrics"]["total_pnl"] == 15000.0
    assert mf["metrics"]["return_pct"] == 15.0
    assert mf["metrics"]["xirr_is_approximate"] is True
    assert mf["metrics"]["xirr"] is not None
    assert mf["metrics"]["next_sip_date"] is not None

    # Portfolio summary active SIPs card data
    summary = client.get("/api/portfolio/summary").json()
    assert summary["summary"]["active_sips_count"] == 1
    assert summary["summary"]["active_sips_monthly_total"] == 5000.0

    # Stop SIP -> records stop date and drops active SIP count to 0
    stop_res = client.patch(
        f"/api/investments/{mf['id']}/sip-status",
        json={"sip_status": "stopped"},
    )
    assert stop_res.status_code == 200
    assert stop_res.json()["sip_status"] == "stopped"
    assert stop_res.json()["sip_stop_date"] == date.today().isoformat()

    summary2 = client.get("/api/portfolio/summary").json()
    assert summary2["summary"]["active_sips_count"] == 0
    assert summary2["summary"]["active_sips_monthly_total"] == 0.0

    # Resume SIP
    resume_res = client.patch(
        f"/api/investments/{mf['id']}/sip-status",
        json={"sip_status": "active"},
    )
    assert resume_res.status_code == 200
    assert resume_res.json()["sip_status"] == "active"
    assert resume_res.json()["sip_stop_date"] is None


def test_stock_cannot_sell_more_than_held(client_and_db):
    client, _ = client_and_db
    inv = client.post(
        "/api/investments",
        json={"name": "Infosys", "asset_type": "stock_etf", "current_price": 1800},
    ).json()
    client.post(
        "/api/transactions",
        json={
            "investment_id": inv["id"],
            "type": "buy",
            "date": date.today().isoformat(),
            "quantity": 10,
            "price": 1600,
        },
    )
    oversell = client.post(
        "/api/transactions",
        json={
            "investment_id": inv["id"],
            "type": "sell",
            "date": date.today().isoformat(),
            "quantity": 12,
            "price": 1800,
        },
    )
    assert oversell.status_code == 422
    assert "only 10 units held" in oversell.json()["detail"]


def test_gold_crypto_removed_and_migrated_to_other(client_and_db):
    assert "gold" not in ASSET_TYPES
    assert "crypto" not in ASSET_TYPES
    assert "gold" not in ASSET_TYPE_LABELS
    assert "crypto" not in ASSET_TYPE_LABELS

    client, db_session = client_and_db

    # API rejects gold and crypto
    for legacy_type in ("gold", "crypto"):
        r = client.post(
            "/api/investments",
            json={"name": "Legacy Asset", "asset_type": legacy_type},
        )
        assert r.status_code == 422

    # Simulate legacy DB rows before migration
    gold_inv = Investment(name="Sovereign Gold Bond", asset_type="gold", current_price=7800.0)
    crypto_inv = Investment(name="Bitcoin", asset_type="crypto", current_price=7000000.0)
    db_session.add_all([gold_inv, crypto_inv])
    db_session.flush()
    db_session.add(
        Transaction(
            investment_id=gold_inv.id,
            type="buy",
            date=date(2024, 1, 1),
            quantity=10,
            price=6200.0,
            amount=62000.0,
            fees=0.0,
        )
    )
    db_session.commit()

    moved = SQLStore(db_session).migrate_removed_asset_types()
    assert len(moved) == 2

    db_session.refresh(gold_inv)
    db_session.refresh(crypto_inv)
    assert gold_inv.asset_type == "other"
    assert crypto_inv.asset_type == "other"
    assert gold_inv.current_value == 78000.0
    assert len(gold_inv.transactions) == 1

    # One-time notice appears in summary and can be acknowledged
    summary = client.get("/api/portfolio/summary").json()
    notices = summary["migration_notices"]
    assert len(notices) == 1
    assert "Sovereign Gold Bond" in notices[0]["message"]
    assert "Bitcoin" in notices[0]["message"]

    ack = client.post(f"/api/portfolio/notices/{notices[0]['id']}/ack")
    assert ack.status_code == 200
    summary_after = client.get("/api/portfolio/summary").json()
    assert summary_after["migration_notices"] == []


def test_fd_tenure_ymd_and_worked_examples(client_and_db):
    client, _ = client_and_db

    # 1. Maturity dates for 1y, 6m, 10d, 1y 2m 10d, and month-end starts
    assert add_tenure(date(2025, 1, 1), years=1) == date(2026, 1, 1)
    assert add_tenure(date(2025, 1, 1), months=6) == date(2025, 7, 1)
    assert add_tenure(date(2025, 1, 1), days=10) == date(2025, 1, 11)
    assert add_tenure(date(2025, 1, 1), years=1, months=2, days=10) == date(2026, 3, 11)
    assert add_tenure(date(2025, 1, 31), months=1) == date(2025, 2, 28)
    assert add_tenure(date(2024, 1, 31), months=1) == date(2024, 2, 29)
    assert add_tenure(date(2024, 2, 29), years=1) == date(2025, 2, 28)

    # 2. Dates -> Y/M/D -> dates round trip gives identical dates
    for start, end in [
        (date(2025, 1, 1), date(2026, 3, 11)),
        (date(2024, 1, 31), date(2024, 3, 1)),
        (date(2024, 2, 29), date(2025, 2, 28)),
        (date(2026, 12, 13), date(2028, 2, 23)),
    ]:
        y, m, d = diff_tenure(start, end)
        assert add_tenure(start, y, m, d) == end

    # 3. Normalisation + validation errors
    y_n, m_n, d_n, adjusted = normalize_tenure(0, 14, 0)
    assert (y_n, m_n, d_n, adjusted) == (1, 2, 0, True)

    missing_mat = client.post(
        "/api/investments",
        json={
            "name": "Missing Maturity FD",
            "asset_type": "fd",
            "principal_amount": 100000,
            "interest_rate": 7.0,
            "start_date": "2026-01-01",
        },
    )
    assert missing_mat.status_code == 422

    bad_dates = client.post(
        "/api/investments",
        json={
            "name": "Bad Dates FD",
            "asset_type": "fd",
            "principal_amount": 100000,
            "interest_rate": 7.0,
            "tenure_years": 1,
            "tenure_months": 0,
            "tenure_days": 0,
            "start_date": "2026-06-01",
            "maturity_date": "2026-05-01",
        },
    )
    assert bad_dates.status_code == 422

    # 4. Standard formula worked examples (to the rupee)
    # Example 1: P ₹2,00,000, R 7%, T = 1 year, quarterly (n = 4) -> ₹2,14,371.81, interest ₹14,371.81
    m1, i1, _, _ = calculate_fd_maturity(
        principal=200000,
        interest_rate=7.0,
        tenure_years=1,
        tenure_months=0,
        tenure_days=0,
        start_date=date(2025, 1, 1),
        compounding_frequency="quarterly",
        fd_calc_method="standard",
    )
    assert m1 == 214371.81
    assert i1 == 14371.81

    # Example 2: P ₹1,00,000, R 6.5%, T = 1.5 years, quarterly -> ₹1,10,154.78
    m2, _, _, _ = calculate_fd_maturity(
        principal=100000,
        interest_rate=6.5,
        tenure_years=1,
        tenure_months=6,
        tenure_days=0,
        compounding_frequency="quarterly",
        fd_calc_method="standard",
    )
    assert m2 == 110154.78

    # Example 3: P ₹50,000, R 7.25%, T = 2 years, monthly (n = 12) -> ₹57,776.77
    m3, _, _, _ = calculate_fd_maturity(
        principal=50000,
        interest_rate=7.25,
        tenure_years=2,
        tenure_months=0,
        tenure_days=0,
        start_date=date(2025, 1, 1),
        compounding_frequency="monthly",
        fd_calc_method="standard",
    )
    assert m3 == 57776.77

    # Example 4: P ₹1,00,000, R 7%, 181 days, simple interest -> ₹1,03,471.23
    m4, _, _, _ = calculate_fd_maturity(
        principal=100000,
        interest_rate=7.0,
        tenure_years=0,
        tenure_months=0,
        tenure_days=181,
        start_date=date(2025, 1, 1),
        compounding_frequency="simple",
    )
    assert m4 == 103471.23


def test_fd_optional_start_date_and_required_maturity_date(client_and_db):
    client, _ = client_and_db
    soon_mat = (date.today() + timedelta(days=20)).isoformat()

    # Case 3: Only Principal, Rate, and Maturity Date (no Start Date, no Tenure)
    res = client.post(
        "/api/investments",
        json={
            "name": "No Start Date FD",
            "asset_type": "fd",
            "principal_amount": 150000,
            "interest_rate": 7.0,
            "maturity_date": soon_mat,
            "compounding_frequency": "quarterly",
        },
    )
    assert res.status_code == 201
    data = res.json()
    assert data["start_date"] is None
    assert data["metrics"]["current_value"] == 150000.0
    assert data["metrics"]["xirr"] is None

    # Maturity alert still fires without a start date
    alerts_resp = client.get("/api/alerts")
    assert alerts_resp.status_code == 200
    assert any(a["investment_id"] == data["id"] for a in alerts_resp.json()["alerts"])

    # Case 2: Maturity Date + Tenure entered, no Start Date -> calculates maturity amount from tenure, keeps principal as current value
    res2 = client.post(
        "/api/investments",
        json={
            "name": "Tenure Without Start FD",
            "asset_type": "fd",
            "principal_amount": 200000,
            "interest_rate": 7.0,
            "tenure_years": 1,
            "tenure_months": 0,
            "tenure_days": 0,
            "maturity_date": (date.today() + timedelta(days=200)).isoformat(),
            "compounding_frequency": "quarterly",
        },
    )
    assert res2.status_code == 201
    d2 = res2.json()
    assert d2["start_date"] is None
    assert d2["metrics"]["fd_maturity_amount"] == 214372.0
    assert d2["metrics"]["current_value"] == 200000.0
    assert d2["metrics"]["xirr"] is None


def test_fd_bank_style_calculations(client_and_db):
    client, _ = client_and_db

    # 1. Real bank receipt: P=40423, R=6.60%, quarterly, 12M 11D -> unrounded 43243.52, shown 43244
    raw_val, _, _, _ = calculate_fd_maturity(
        principal=40423,
        interest_rate=6.60,
        tenure_years=1,
        tenure_months=0,
        tenure_days=11,
        start_date=date(2025, 11, 3),
        compounding_frequency="quarterly",
        fd_calc_method="bank_style",
        rounding_mode="none",
    )
    assert raw_val == 43243.52

    nearest_val, _, _, _ = calculate_fd_maturity(
        principal=40423,
        interest_rate=6.60,
        tenure_years=1,
        tenure_months=0,
        tenure_days=11,
        start_date=date(2025, 11, 3),
        compounding_frequency="quarterly",
        fd_calc_method="bank_style",
        rounding_mode="nearest",
    )
    assert nearest_val == 43244.0

    floor_val, _, _, _ = calculate_fd_maturity(
        principal=40423,
        interest_rate=6.60,
        tenure_years=1,
        tenure_months=0,
        tenure_days=11,
        start_date=date(2025, 11, 3),
        compounding_frequency="quarterly",
        fd_calc_method="bank_style",
        rounding_mode="floor",
    )
    assert floor_val == 43243.0

    # 2. P=2,00,000, R=7%, quarterly, exactly 12 months -> ₹2,14,372
    m_12m, _, _, _ = calculate_fd_maturity(
        principal=200000,
        interest_rate=7.0,
        tenure_years=1,
        tenure_months=0,
        tenure_days=0,
        start_date=date(2025, 1, 1),
        compounding_frequency="quarterly",
        fd_calc_method="bank_style",
    )
    assert m_12m == 214372.0

    # 3. Less than one period (60 days, quarterly) -> simple interest only
    m_60d, _, _, _ = calculate_fd_maturity(
        principal=100000,
        interest_rate=7.0,
        tenure_years=0,
        tenure_months=0,
        tenure_days=60,
        start_date=date(2025, 1, 1),
        compounding_frequency="quarterly",
        fd_calc_method="bank_style",
        rounding_mode="none",
    )
    assert m_60d == round(100000 * (1 + 0.07 * 60 / 365), 2)

    # 4. 2 quarters (6M 0D) and 6M 15D
    m_6m, _, _, _ = calculate_fd_maturity(
        principal=100000, interest_rate=7.0, tenure_months=6, tenure_days=0,
        start_date=date(2025, 1, 1), compounding_frequency="quarterly", fd_calc_method="bank_style", rounding_mode="none",
    )
    assert m_6m == round(100000 * ((1 + 0.07 / 4) ** 2), 2)

    m_6m15d, _, _, _ = calculate_fd_maturity(
        principal=100000, interest_rate=7.0, tenure_months=6, tenure_days=15,
        start_date=date(2025, 1, 1), compounding_frequency="quarterly", fd_calc_method="bank_style", rounding_mode="none",
    )
    assert m_6m15d == round((100000 * ((1 + 0.07 / 4) ** 2)) * (1 + 0.07 * 15 / 365), 2)

    # 5. Monthly, half-yearly, yearly with leftover days
    for comp, n, pm in [("monthly", 12, 1), ("half_yearly", 2, 6), ("yearly", 1, 12)]:
        res_v, _, _, _ = calculate_fd_maturity(
            principal=100000, interest_rate=7.2, tenure_years=1, tenure_months=1, tenure_days=5,
            start_date=date(2025, 1, 1), compounding_frequency=comp, fd_calc_method="bank_style", rounding_mode="none",
        )
        assert res_v > 107200.0

    # 6. Month-end start (31 Jan + 4 months -> 1 quarter + 1 month leftover days)
    m_monthend, _, _, mat_me = calculate_fd_maturity(
        principal=100000, interest_rate=7.0, tenure_months=4, tenure_days=0,
        start_date=date(2025, 1, 31), compounding_frequency="quarterly", fd_calc_method="bank_style", rounding_mode="none",
    )
    assert mat_me == date(2025, 5, 31)
    # 1 quarter (31 Jan -> 30 Apr), then 31 days (30 Apr -> 31 May)
    expected_me = round((100000 * (1 + 0.07 / 4)) * (1 + 0.07 * 31 / 365), 2)
    assert m_monthend == expected_me

    # 7. Manual override preserved on bank-style FD via API
    created = client.post(
        "/api/investments",
        json={
            "name": "Bank Override FD",
            "asset_type": "fd",
            "principal_amount": 40423,
            "interest_rate": 6.60,
            "tenure_years": 1,
            "tenure_months": 0,
            "tenure_days": 11,
            "start_date": "2025-11-03",
            "maturity_amount": 43250,
            "maturity_amount_is_manual": True,
        },
    )
    assert created.status_code == 201
    assert created.json()["metrics"]["fd_maturity_amount"] == 43250.0
    assert created.json()["fd_calc_method"] == "bank_style"
