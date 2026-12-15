import json
from datetime import date
from types import SimpleNamespace

from app.calculations import calculate_investment_metrics, calculate_portfolio_summary


def _make_lic(**kwargs):
    defaults = {
        "id": 1,
        "name": "LIC Jeevan Anand",
        "asset_type": "lic",
        "symbol": None,
        "platform": "LIC",
        "current_price": None,
        "current_value": None,
        "principal_amount": None,
        "interest_rate": None,
        "start_date": None,
        "maturity_date": None,
        "maturity_amount": None,
        "tenure_years": None,
        "tenure_months": None,
        "tenure_days": None,
        "compounding_frequency": "quarterly",
        "fd_calc_method": "bank",
        "fd_day_count": "365",
        "fd_rounding": "nearest",
        "maturity_amount_is_manual": False,
        "tds_note": None,
        "policy_number": "123456789",
        "sum_assured": 500000.0,
        "premium_amount": None,
        "premium_frequency": None,
        "premium_due_months_json": None,
        "premium_due_day": None,
        "premium_paid_up_to": None,
        "premium_manual_total": None,
        "premium_overrides_json": None,
        "status": "active",
        "transactions": [],
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


AS_OF = date(2026, 12, 15)


def test_quarterly_worked_example():
    inv = _make_lic(
        start_date=date(2012, 4, 21),
        premium_amount=1335.0,
        premium_frequency="quarterly",
        premium_due_months_json=json.dumps([1, 4, 7, 10]),
        premium_due_day=21,
    )
    m = calculate_investment_metrics(inv, [], as_of_date=AS_OF)
    assert m.premiums_paid_count == 59
    assert m.total_invested == 78765.0
    assert m.last_premium_paid_date == date(2026, 10, 21)
    assert m.has_current_value is False
    assert m.current_value is None
    assert m.total_pnl is None
    assert m.return_pct is None
    assert m.xirr is None


def test_yearly_worked_example():
    inv = _make_lic(
        id=2,
        start_date=date(2018, 2, 28),
        premium_amount=2591.0,
        premium_frequency="yearly",
    )
    m = calculate_investment_metrics(inv, [], as_of_date=AS_OF)
    assert m.premiums_paid_count == 9
    assert m.total_invested == 23319.0
    assert m.last_premium_paid_date == date(2026, 2, 28)
    assert m.current_value is None


def test_portfolio_exclusion_and_opt_in_sum():
    policies = [
        _make_lic(
            id=i,
            start_date=date(2012, 4, 21),
            premium_amount=1335.0,
            premium_frequency="quarterly",
            premium_due_months_json=json.dumps([1, 4, 7, 10]),
        )
        for i in range(1, 6)
    ]
    policies.append(
        _make_lic(
            id=6,
            start_date=date(2018, 2, 28),
            premium_amount=2591.0,
            premium_frequency="yearly",
        )
    )

    res_off = calculate_portfolio_summary(policies, as_of_date=AS_OF, include_insurance_in_invested=False)
    assert res_off["summary"]["insurance_premiums_paid"] == 417144.0
    assert res_off["summary"]["total_invested"] == 0.0
    assert res_off["summary"]["current_value"] == 0.0
    assert res_off["summary"]["total_pnl"] == 0.0
    assert res_off["summary"]["return_pct"] == 0.0
    assert res_off["summary"]["xirr"] is None
    assert res_off["allocation"] == []

    res_on = calculate_portfolio_summary(policies, as_of_date=AS_OF, include_insurance_in_invested=True)
    assert res_on["summary"]["insurance_premiums_paid"] == 417144.0
    assert res_on["summary"]["total_invested"] == 417144.0
    assert res_on["summary"]["current_value"] == 0.0
    assert res_on["summary"]["total_pnl"] == 0.0


def test_future_ended_single_monthly_and_unequal():
    future_pol = _make_lic(start_date=date(2027, 1, 15), premium_amount=2000.0, premium_frequency="monthly")
    assert calculate_investment_metrics(future_pol, [], as_of_date=AS_OF).total_invested == 0.0

    ended_pol = _make_lic(
        start_date=date(2018, 4, 21),
        maturity_date=date(2020, 4, 21),
        premium_amount=1000.0,
        premium_frequency="yearly",
    )
    m_ended = calculate_investment_metrics(ended_pol, [], as_of_date=AS_OF)
    assert m_ended.premiums_paid_count == 3  # 2018, 2019, 2020
    assert m_ended.total_invested == 3000.0

    single_pol = _make_lic(start_date=date(2024, 5, 10), premium_amount=50000.0, premium_frequency="single")
    m_single = calculate_investment_metrics(single_pol, [], as_of_date=AS_OF)
    assert m_single.premiums_paid_count == 1
    assert m_single.total_invested == 50000.0

    month_end_pol = _make_lic(start_date=date(2025, 1, 31), premium_amount=1000.0, premium_frequency="monthly")
    m_me = calculate_investment_metrics(month_end_pol, [], as_of_date=date(2025, 4, 30))
    assert m_me.premiums_paid_count == 4
    assert m_me.total_invested == 4000.0
    assert m_me.last_premium_paid_date == date(2025, 4, 30)

    unequal_pol = _make_lic(
        start_date=date(2025, 1, 10),
        premium_frequency="half-yearly",
        premium_due_months_json=json.dumps({"1": 1000.0, "7": 2500.0}),
    )
    m_un = calculate_investment_metrics(unequal_pol, [], as_of_date=date(2026, 8, 1))
    # 2025-01 (1000), 2025-07 (2500), 2026-01 (1000), 2026-07 (2500)
    assert m_un.total_invested == 7000.0


def test_missing_data_overrides_paid_up_to_manual_and_value():
    missing_pol = _make_lic()
    m_miss = calculate_investment_metrics(missing_pol, [], as_of_date=AS_OF)
    assert m_miss.missing_premium_data is True
    assert m_miss.total_invested == 0.0

    # Paid up to + missed override + recorded tx
    pol = _make_lic(
        start_date=date(2025, 1, 10),
        premium_amount=1000.0,
        premium_frequency="quarterly",
        premium_paid_up_to=date(2025, 12, 31),
        premium_overrides_json=json.dumps({"2025-04-10": {"status": "missed"}}),
    )
    txs = [SimpleNamespace(id=1, type="premium", date=date(2026, 1, 10), quantity=None, price=None, amount=1200.0, fees=0.0)]
    m_ov = calculate_investment_metrics(pol, txs, as_of_date=date(2026, 5, 1))
    # 2025-01 (1000 assumed), 2025-04 (missed), 2025-07 (1000 assumed), 2025-10 (1000 assumed), 2026-01 (1200 paid), 2026-04 (missed because > paid_up_to)
    assert m_ov.total_invested == 4200.0
    assert m_ov.premiums_paid_count == 4

    # Manual total override
    pol_man = _make_lic(start_date=date(2020, 1, 1), premium_amount=1000.0, premium_frequency="yearly", premium_manual_total=12345.0)
    m_man = calculate_investment_metrics(pol_man, [], as_of_date=AS_OF)
    assert m_man.premium_is_manual is True
    assert m_man.total_invested == 12345.0

    # Policy WITH user-entered current_value
    pol_val = _make_lic(
        start_date=date(2012, 4, 21),
        premium_amount=1335.0,
        premium_frequency="quarterly",
        premium_due_months_json=json.dumps([1, 4, 7, 10]),
        current_value=110000.0,
    )
    m_val = calculate_investment_metrics(pol_val, [], as_of_date=AS_OF)
    assert m_val.has_current_value is True
    assert m_val.current_value == 110000.0
    assert m_val.total_pnl == round(110000.0 - 78765.0, 2)
    assert m_val.xirr is not None
