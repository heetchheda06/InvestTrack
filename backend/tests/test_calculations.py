from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.calculations import (
    calculate_fd_accrued_value,
    calculate_investment_metrics,
    calculate_portfolio_summary,
    calculate_xirr,
)


def make_inv(**kwargs):
    defaults = {
        "id": 1,
        "name": "Test Asset",
        "asset_type": "stock_etf",
        "symbol": "TEST",
        "current_price": None,
        "current_value": None,
        "interest_rate": None,
        "start_date": None,
        "maturity_date": None,
        "policy_number": None,
        "sum_assured": None,
        "premium_frequency": None,
        "transactions": [],
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def make_tx(**kwargs):
    defaults = {
        "id": 1,
        "type": "buy",
        "date": date(2025, 1, 1),
        "quantity": None,
        "price": None,
        "amount": 0.0,
        "fees": 0.0,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_average_cost_and_realised_pnl():
    inv = make_inv(id=1, asset_type="stock_etf", current_price=150.0)
    txs = [
        # Buy 10 @ 100 + 20 fee = 1020
        make_tx(id=1, type="buy", date=date(2025, 1, 1), quantity=10, price=100, amount=1000, fees=20),
        # Buy 10 @ 120 + 0 fee = 1200 -> total 20 units, cost 2220, avg = 111.0
        make_tx(id=2, type="buy", date=date(2025, 2, 1), quantity=10, price=120, amount=1200, fees=0),
        # Sell 5 @ 150 - 15 fee -> net inflow 735; cost of 5 = 5 * 111 = 555 -> realised = 180
        make_tx(id=3, type="sell", date=date(2025, 3, 1), quantity=5, price=150, amount=750, fees=15),
        # Dividend 100
        make_tx(id=4, type="dividend", date=date(2025, 4, 1), amount=100, fees=0),
    ]

    m = calculate_investment_metrics(inv, txs, as_of_date=date(2025, 6, 1))
    assert m.total_invested == 2220.0
    assert m.total_returned == 835.0
    assert m.units_held == 15.0
    assert m.average_buy_price == 111.0
    assert m.cost_basis == 1665.0
    assert m.current_value == 2250.0  # 15 * 150
    assert m.realised_pnl == 280.0  # 180 + 100
    assert m.unrealised_pnl == 585.0  # 2250 - 1665
    assert m.total_pnl == 865.0
    assert m.return_pct == round(865.0 / 2220.0 * 100, 2)


def test_fd_quarterly_compounding_and_manual_override():
    # 1,00,000 at 8% p.a. compounded quarterly for 365 days = 1,00,000 * (1.02)^4 = 1,08,243.22
    val = calculate_fd_accrued_value(
        [(date(2025, 1, 1), 100000.0)],
        interest_rate=8.0,
        as_of_date=date(2026, 1, 1),
    )
    assert val == pytest.approx(108243.22, abs=0.05)

    # Capped at maturity_date
    val_capped = calculate_fd_accrued_value(
        [(date(2025, 1, 1), 100000.0)],
        interest_rate=8.0,
        as_of_date=date(2027, 1, 1),
        maturity_date=date(2026, 1, 1),
    )
    assert val_capped == val

    # Manual value overrides accrual
    inv = make_inv(
        id=2,
        asset_type="fd",
        interest_rate=8.0,
        start_date=date(2025, 1, 1),
        current_value=109000.0,
    )
    txs = [make_tx(id=1, type="deposit", date=date(2025, 1, 1), amount=100000.0)]
    m = calculate_investment_metrics(inv, txs, as_of_date=date(2026, 1, 1))
    assert m.current_value == 109000.0
    assert m.unrealised_pnl == 9000.0


def test_lic_and_other_fallback_to_invested():
    inv_no_manual = make_inv(id=3, asset_type="lic", current_value=None)
    txs = [
        make_tx(id=1, type="premium", date=date(2024, 1, 1), amount=25000.0),
        make_tx(id=2, type="premium", date=date(2025, 1, 1), amount=25000.0),
    ]
    m1 = calculate_investment_metrics(inv_no_manual, txs, as_of_date=date(2025, 6, 1))
    assert m1.current_value is None
    assert m1.total_pnl is None
    assert m1.total_invested == 50000.0

    inv_manual = make_inv(id=4, asset_type="lic", current_value=56000.0)
    m2 = calculate_investment_metrics(inv_manual, txs, as_of_date=date(2025, 6, 1))
    assert m2.current_value == 56000.0
    assert m2.unrealised_pnl == 6000.0


def test_xirr_under_30_days_returns_none():
    flows = [
        (date(2026, 1, 1), -10000.0),
        (date(2026, 1, 20), 10500.0),
    ]
    assert calculate_xirr(flows, as_of_date=date(2026, 1, 20)) is None


def test_xirr_exact_one_year_return():
    flows = [
        (date(2025, 1, 1), -100000.0),
        (date(2026, 1, 1), 112000.0),
    ]
    xirr = calculate_xirr(flows, as_of_date=date(2026, 1, 1))
    assert xirr == pytest.approx(12.0, abs=0.05)


def test_portfolio_summary_and_alerts():
    today = date(2026, 6, 1)
    stock = make_inv(
        id=1,
        name="TCS",
        asset_type="stock_etf",
        current_price=4000.0,
        transactions=[
            make_tx(id=1, type="buy", date=date(2025, 1, 10), quantity=10, price=3500, amount=35000)
        ],
    )
    fd = make_inv(
        id=2,
        name="HDFC FD",
        asset_type="fd",
        interest_rate=7.0,
        start_date=date(2025, 7, 15),
        maturity_date=today + timedelta(days=45),
        transactions=[
            make_tx(id=2, type="deposit", date=date(2025, 7, 15), amount=100000)
        ],
    )
    lic = make_inv(
        id=3,
        name="LIC Jeevan Anand",
        asset_type="lic",
        policy_number="LIC123",
        premium_frequency="yearly",
        start_date=date(2024, 7, 1),
        maturity_date=date(2040, 7, 1),
        transactions=[
            make_tx(id=3, type="premium", date=date(2025, 7, 1), amount=30000)
        ],
    )

    summary = calculate_portfolio_summary([stock, fd, lic], as_of_date=today)
    assert summary["summary"]["investment_count"] == 3
    assert summary["summary"]["total_invested"] == 135000.0
    summary_with_ins = calculate_portfolio_summary([stock, fd, lic], as_of_date=today, include_insurance_in_invested=True)
    assert summary_with_ins["summary"]["total_invested"] == 165000.0
    assert len(summary["top_gainers"]) == 2
    assert summary["top_gainers"][0]["name"] == "HDFC FD"
    assert summary["top_gainers"][1]["name"] == "TCS"

    # FD matures in 45 days -> should appear in upcoming_maturities
    maturities = summary["alerts"]["upcoming_maturities"]
    assert len(maturities) == 1
    assert maturities[0]["name"] == "HDFC FD"
    assert maturities[0]["days_remaining"] == 45

    # LIC last premium was 2025-07-01, yearly -> next due 2026-07-01 (30 days from 2026-06-01)
    premiums = summary["alerts"]["upcoming_premiums"]
    assert len(premiums) == 1
    assert premiums[0]["due_date"] == "2026-07-01"
    assert premiums[0]["days_until_due"] == 30
    assert premiums[0]["is_overdue"] is False
