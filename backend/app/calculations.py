from __future__ import annotations

import calendar
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable, Optional, Sequence


OUTFLOW_TYPES = frozenset({"buy", "sip", "deposit", "premium"})
INFLOW_TYPES = frozenset({"sell", "maturity", "dividend", "interest", "withdrawal"})
UNIT_BASED_ASSET_TYPES = frozenset({"stock_etf"})

ASSET_TYPE_LABELS = {
    "stock_etf": "Stocks & ETFs",
    "mutual_fund": "Mutual Funds",
    "fd": "Fixed Deposits",
    "lic": "LIC / Insurance",
    "other": "Other",
}

FD_COMPOUNDING_N = {
    "quarterly": 4,
    "monthly": 12,
    "half_yearly": 2,
    "yearly": 1,
    "payout_at_maturity": 4,
}

FREQUENCY_MONTHS = {
    "monthly": 1,
    "quarterly": 3,
    "half-yearly": 6,
    "yearly": 12,
}


@dataclass
class InvestmentMetrics:
    investment_id: int
    total_invested: float
    total_returned: float
    units_held: float
    average_buy_price: Optional[float]
    cost_basis: float
    current_value: Optional[float]
    realised_pnl: float
    unrealised_pnl: Optional[float]
    total_pnl: Optional[float]
    return_pct: Optional[float]
    xirr: Optional[float]
    xirr_is_approximate: bool = False
    has_current_value: bool = True
    next_premium_due: Optional[date] = None
    premium_due_months: Optional[dict[str, float]] = None
    premium_due_day: Optional[int] = None
    premium_per_year: Optional[float] = None
    premiums_remaining: Optional[int] = None
    premiums_paid_count: Optional[int] = None
    last_premium_paid_date: Optional[date] = None
    premium_is_manual: bool = False
    missing_premium_data: bool = False
    next_sip_date: Optional[date] = None
    fd_maturity_amount: Optional[float] = None
    fd_interest_earned: Optional[float] = None
    fd_effective_yield: Optional[float] = None


IST = timezone(timedelta(hours=5, minutes=30))


def today_ist() -> date:
    return datetime.now(IST).date()


def _to_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val[:10])
        except ValueError:
            return None
    return None


def compute_insurance_schedule(
    investment: Any,
    transactions: Iterable[Any] = (),
    as_of_date: Optional[date] = None,
) -> dict[str, Any]:
    """Compute due months, due day, yearly premium, next due date (IST), remaining count, and paid-so-far history."""
    ref_date = as_of_date or today_ist()
    freq = (_get(investment, "premium_frequency") or "").lower()
    start_d = _to_date(_get(investment, "start_date"))
    maturity_d = _to_date(_get(investment, "maturity_date"))
    prem_amt = _get(investment, "premium_amount")
    due_day = _get(investment, "premium_due_day") or (start_d.day if start_d else 1)
    due_day = max(1, min(31, int(due_day)))
    paid_up_to_d = _to_date(_get(investment, "premium_paid_up_to"))
    manual_total_raw = _get(investment, "premium_manual_total")
    manual_total = float(manual_total_raw) if manual_total_raw is not None else None

    raw_overrides = _get(investment, "premium_overrides_json")
    overrides: dict[str, dict[str, Any]] = {}
    if raw_overrides:
        try:
            parsed_ov = json.loads(raw_overrides) if isinstance(raw_overrides, str) else raw_overrides
            if isinstance(parsed_ov, dict):
                for k, v in parsed_ov.items():
                    if isinstance(v, dict):
                        overrides[str(k)[:10]] = v
        except Exception:
            overrides = {}

    raw_json = _get(investment, "premium_due_months_json")
    due_months_map: dict[int, float] = {}
    if raw_json:
        try:
            parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    m = int(k)
                    if 1 <= m <= 12:
                        due_months_map[m] = float(v) if v is not None else float(prem_amt or 0.0)
            elif isinstance(parsed, list):
                for k in parsed:
                    m = int(k)
                    if 1 <= m <= 12:
                        due_months_map[m] = float(prem_amt or 0.0)
        except Exception:
            due_months_map = {}

    if not due_months_map and freq in FREQUENCY_MONTHS and start_d is not None:
        if prem_amt is None or float(prem_amt) > 0:
            step = FREQUENCY_MONTHS[freq]
            if step > 0:
                cur_m = start_d.month
                for _ in range(12 // max(1, step)):
                    m = ((cur_m - 1) % 12) + 1
                    due_months_map[m] = float(prem_amt or 0.0)
                    cur_m += step

    # Map recorded "premium" transactions by date
    recorded_tx_by_date: dict[str, float] = {}
    recorded_dates: list[date] = []
    for tx in transactions:
        if _get(tx, "type") == "premium":
            tx_d = _to_date(_get(tx, "date"))
            if tx_d is not None:
                amt = float(_get(tx, "amount") or 0.0) + float(_get(tx, "fees") or 0.0)
                iso = tx_d.isoformat()
                recorded_tx_by_date[iso] = recorded_tx_by_date.get(iso, 0.0) + amt
                recorded_dates.append(tx_d)
    recorded_dates.sort()

    def _build_single_history() -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        used_dates: set[str] = set()
        if start_d is not None and start_d <= ref_date and (maturity_d is None or start_d <= maturity_d):
            iso = start_d.isoformat()
            used_dates.add(iso)
            if iso in recorded_tx_by_date:
                items.append({"date": iso, "amount": round(recorded_tx_by_date[iso], 2), "status": "paid"})
            elif iso in overrides:
                ov = overrides[iso]
                st = ov.get("status") or "assumed_paid"
                amt = float(ov["amount"]) if ov.get("amount") is not None else float(prem_amt or 0.0)
                items.append({"date": iso, "amount": round(amt, 2), "status": st})
            elif paid_up_to_d is not None and start_d > paid_up_to_d:
                items.append({"date": iso, "amount": round(float(prem_amt or 0.0), 2), "status": "missed"})
            else:
                items.append({"date": iso, "amount": round(float(prem_amt or 0.0), 2), "status": "assumed_paid"})
        for iso, amt in sorted(recorded_tx_by_date.items()):
            if iso not in used_dates:
                items.append({"date": iso, "amount": round(amt, 2), "status": "paid"})
        items.sort(key=lambda x: x["date"])
        return items

    if freq == "single" or (prem_amt is not None and float(prem_amt) == 0 and not due_months_map):
        history = _build_single_history() if freq == "single" else []
        paid_items = [h for h in history if h["status"] in ("paid", "assumed_paid")]
        calc_total = round(sum(h["amount"] for h in paid_items), 2)
        final_total = round(manual_total, 2) if manual_total is not None else calc_total
        last_paid_d = _to_date(paid_items[-1]["date"]) if paid_items else None
        missing_data = bool(
            freq == "single"
            and manual_total is None
            and start_d is None
            and not recorded_tx_by_date
        )
        return {
            "due_months": {},
            "due_day": due_day,
            "premium_per_year": 0.0,
            "next_premium_due": None,
            "premiums_remaining": 0,
            "total_invested": final_total,
            "premiums_paid_count": len(paid_items),
            "last_premium_paid_date": last_paid_d,
            "premium_is_manual": manual_total is not None,
            "missing_premium_data": missing_data,
            "premium_history": history,
        }

    prem_per_year = round(sum(due_months_map.values()), 2) if due_months_map else None

    # Build virtual premium history from start_d up to min(ref_date, maturity_d)
    history: list[dict[str, Any]] = []
    used_dates: set[str] = set()
    end_bound = min(ref_date, maturity_d) if maturity_d is not None else ref_date
    if start_d is not None and due_months_map and start_d <= end_bound:
        cy, cm = start_d.year, start_d.month
        while (cy, cm) <= (end_bound.year, end_bound.month):
            if cm in due_months_map:
                last_dom = calendar.monthrange(cy, cm)[1]
                cand = date(cy, cm, min(due_day, last_dom))
                if cand >= start_d and cand <= end_bound:
                    iso = cand.isoformat()
                    used_dates.add(iso)
                    default_amt = float(due_months_map[cm])
                    if iso in recorded_tx_by_date:
                        history.append({"date": iso, "amount": round(recorded_tx_by_date[iso], 2), "status": "paid"})
                    elif iso in overrides:
                        ov = overrides[iso]
                        ov_status = ov.get("status")
                        amt = float(ov["amount"]) if ov.get("amount") is not None else default_amt
                        st = ov_status if ov_status in ("missed", "paid", "assumed_paid") else "assumed_paid"
                        history.append({"date": iso, "amount": round(amt, 2), "status": st})
                    elif paid_up_to_d is not None and cand > paid_up_to_d:
                        history.append({"date": iso, "amount": round(default_amt, 2), "status": "missed"})
                    else:
                        history.append({"date": iso, "amount": round(default_amt, 2), "status": "assumed_paid"})
            cm += 1
            if cm > 12:
                cm = 1
                cy += 1

    # Include any recorded premium transactions outside scheduled dates
    for iso, amt in sorted(recorded_tx_by_date.items()):
        if iso not in used_dates:
            history.append({"date": iso, "amount": round(amt, 2), "status": "paid"})
    history.sort(key=lambda x: x["date"])

    paid_items = [h for h in history if h["status"] in ("paid", "assumed_paid")]
    calc_total = round(sum(h["amount"] for h in paid_items), 2)
    final_total = round(manual_total, 2) if manual_total is not None else calc_total
    last_paid_d = _to_date(paid_items[-1]["date"]) if paid_items else None
    missing_data = bool(
        manual_total is None
        and not recorded_tx_by_date
        and (start_d is None or not due_months_map)
    )

    next_due: Optional[date] = None
    remaining: Optional[int] = None
    if due_months_map and (maturity_d is None or maturity_d >= ref_date):
        search_from = ref_date
        if recorded_dates:
            last_paid = recorded_dates[-1]
            if last_paid >= ref_date:
                search_from = last_paid + timedelta(days=1)

        y, m = search_from.year, search_from.month
        for _ in range(36):
            if m in due_months_map:
                last_dom = calendar.monthrange(y, m)[1]
                cand = date(y, m, min(due_day, last_dom))
                if cand >= search_from and (start_d is None or cand >= start_d):
                    if maturity_d is None or cand <= maturity_d:
                        next_due = cand
                    break
            m += 1
            if m > 12:
                m = 1
                y += 1

        if next_due is not None and maturity_d is not None:
            cnt = 0
            cy, cm = next_due.year, next_due.month
            for _ in range(1200):
                if cm in due_months_map:
                    last_dom = calendar.monthrange(cy, cm)[1]
                    cand = date(cy, cm, min(due_day, last_dom))
                    if cand >= next_due:
                        if cand > maturity_d:
                            break
                        cnt += 1
                cm += 1
                if cm > 12:
                    cm = 1
                    cy += 1
            remaining = cnt

    return {
        "due_months": {str(k): round(v, 2) for k, v in sorted(due_months_map.items())},
        "due_day": due_day,
        "premium_per_year": prem_per_year,
        "next_premium_due": next_due,
        "premiums_remaining": remaining,
        "total_invested": final_total,
        "premiums_paid_count": len(paid_items),
        "last_premium_paid_date": last_paid_d,
        "premium_is_manual": manual_total is not None,
        "missing_premium_data": missing_data,
        "premium_history": history,
    }


def add_months(d: date, months: int) -> date:
    """Add calendar months to a date, clamping day to month end."""
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def calculate_xirr(
    cash_flows: Sequence[tuple[date, float]],
    as_of_date: Optional[date] = None,
) -> Optional[float]:
    """
    Calculate annualized XIRR (as a percentage, e.g., 12.5 for 12.5%)
    from dated cash flows (outflows negative, inflows positive).
    Returns None if holding period < 30 days, cash flows lack both signs,
    or solver fails to converge.
    """
    if not cash_flows:
        return None

    ref_date = as_of_date or date.today()
    non_zero = [(d, amt) for d, amt in cash_flows if abs(amt) > 1e-9]
    if len(non_zero) < 2:
        return None

    has_neg = any(amt < 0 for _, amt in non_zero)
    has_pos = any(amt > 0 for _, amt in non_zero)
    if not (has_neg and has_pos):
        return None

    first_date = min(d for d, _ in non_zero)
    if (ref_date - first_date).days < 30:
        return None

    d0 = first_date
    years = [((d - d0).days / 365.0, amt) for d, amt in non_zero]

    def npv(rate: float) -> float:
        if rate <= -1.0:
            return float("inf")
        total = 0.0
        base = 1.0 + rate
        for t, cf in years:
            total += cf / (base ** t)
        return total

    def d_npv(rate: float) -> float:
        if rate <= -1.0:
            return float("inf")
        total = 0.0
        base = 1.0 + rate
        for t, cf in years:
            if t != 0:
                total -= t * cf / (base ** (t + 1.0))
        return total

    # Newton-Raphson first
    rate = 0.1
    for _ in range(100):
        f_val = npv(rate)
        if abs(f_val) < 1e-6:
            return round(rate * 100.0, 2)
        df_val = d_npv(rate)
        if abs(df_val) < 1e-12:
            break
        next_rate = rate - f_val / df_val
        if next_rate <= -0.9999 or next_rate > 100.0:
            break
        if abs(next_rate - rate) < 1e-8:
            return round(next_rate * 100.0, 2)
        rate = next_rate

    # Bisection fallback over [-0.99, 10.0]
    low, high = -0.99, 10.0
    f_low, f_high = npv(low), npv(high)
    if f_low * f_high > 0:
        return None

    for _ in range(200):
        mid = (low + high) / 2.0
        f_mid = npv(mid)
        if abs(f_mid) < 1e-6 or (high - low) < 1e-8:
            return round(mid * 100.0, 2)
        if f_low * f_mid <= 0:
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid

    return None


def normalize_tenure(years: int = 0, months: int = 0, days: int = 0) -> tuple[int, int, int, bool]:
    """Normalise (years, months, days) into (0-30, 0-11, 0-30). Returns (y, m, d, adjusted)."""
    y = max(0, int(years or 0))
    m = max(0, int(months or 0))
    d = max(0, int(days or 0))
    orig = (y, m, d)
    if d > 30:
        m += d // 30
        d = d % 30
    if m > 11:
        y += m // 12
        m = m % 12
    if y > 30:
        y = 30
    return y, m, d, (y, m, d) != orig


def add_tenure(
    start_date: Optional[date],
    years: int = 0,
    months: int = 0,
    days: int = 0,
) -> Optional[date]:
    """Add years, then calendar months (clamping to month end), then days."""
    if not start_date:
        return None
    y = int(years or 0)
    m = int(months or 0)
    d = int(days or 0)
    if y == 0 and m == 0 and d == 0:
        return None
    anchor = add_months(start_date, y * 12 + m)
    return anchor + timedelta(days=d)


def diff_tenure(start_date: date, maturity_date: date) -> tuple[int, int, int]:
    """Decompose (start_date -> maturity_date) into (years, months, days) with exact round-trip."""
    if maturity_date <= start_date:
        return 0, 0, 0
    years = maturity_date.year - start_date.year
    months = maturity_date.month - start_date.month
    if months < 0:
        years -= 1
        months += 12
    anchor = add_months(start_date, years * 12 + months)
    if anchor > maturity_date:
        if months == 0:
            years -= 1
            months = 11
        else:
            months -= 1
        anchor = add_months(start_date, years * 12 + months)
    days = (maturity_date - anchor).days
    return max(0, years), max(0, months), max(0, days)


def calculate_fd_maturity_date(
    start_date: Optional[date],
    tenure_value: Optional[int] = None,
    tenure_unit: Optional[str] = None,
    tenure_years: Optional[int] = None,
    tenure_months: Optional[int] = None,
    tenure_days: Optional[int] = None,
) -> Optional[date]:
    if not start_date:
        return None
    if tenure_years is not None or tenure_months is not None or tenure_days is not None:
        y = int(tenure_years or 0)
        m = int(tenure_months or 0)
        d = int(tenure_days or 0)
        if y + m + d > 0:
            return add_tenure(start_date, y, m, d)
        return None
    if not tenure_value or tenure_value <= 0:
        return None
    unit = (tenure_unit or "years").lower()
    if unit == "years":
        return add_months(start_date, int(tenure_value) * 12)
    if unit == "months":
        return add_months(start_date, int(tenure_value))
    if unit == "days":
        return start_date + timedelta(days=int(tenure_value))
    return None


FD_PERIOD_MONTHS = {
    "monthly": 1,
    "quarterly": 3,
    "half_yearly": 6,
    "yearly": 12,
    "payout_at_maturity": 3,
}


def _apply_fd_rounding(value: float, rounding_mode: str = "nearest") -> float:
    mode = (rounding_mode or "nearest").lower()
    if mode == "floor":
        return float(math.floor(value))
    if mode == "none":
        return round(value, 2)
    return float(int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)))


def _fd_day_denom(start_date: Optional[date], end_date: Optional[date], day_count_basis: str = "365") -> float:
    if str(day_count_basis or "365").lower() == "actual":
        ref = end_date or start_date
        if ref and calendar.isleap(ref.year):
            return 366.0
        if start_date and calendar.isleap(start_date.year):
            return 366.0
    return 365.0


def calculate_fd_maturity(
    principal: Optional[float],
    interest_rate: Optional[float],
    tenure_value: Optional[int] = None,
    tenure_unit: Optional[str] = None,
    start_date: Optional[date] = None,
    maturity_date: Optional[date] = None,
    compounding_frequency: Optional[str] = "quarterly",
    tenure_years: Optional[int] = None,
    tenure_months: Optional[int] = None,
    tenure_days: Optional[int] = None,
    fd_calc_method: Optional[str] = "bank_style",
    day_count_basis: Optional[str] = "365",
    rounding_mode: Optional[str] = None,
) -> tuple[Optional[float], Optional[float], Optional[float], Optional[date]]:
    """
    Compute (maturity_amount, interest_earned, effective_annual_yield, computed_maturity_date).
    Supports:
      - bank_style (default): compound full periods k, then simple interest on leftover days; default nearest rupee.
      - standard: FD = P * (1 + r/n)^(n * T), T = days / denom; default 2 decimals.
      - simple: FD = P * (1 + r * T); default 2 decimals.
    """
    computed_mat_date = maturity_date or calculate_fd_maturity_date(
        start_date,
        tenure_value=tenure_value,
        tenure_unit=tenure_unit,
        tenure_years=tenure_years,
        tenure_months=tenure_months,
        tenure_days=tenure_days,
    )
    if principal is None or principal <= 0:
        return None, None, None, computed_mat_date

    rate_pct = float(interest_rate or 0.0)
    r = rate_pct / 100.0
    comp = (compounding_frequency or "quarterly").lower()
    method = (fd_calc_method or "bank_style").lower()
    if comp == "simple":
        method = "simple"
    r_mode = rounding_mode or ("nearest" if method == "bank_style" else "none")
    denom = _fd_day_denom(start_date, computed_mat_date, day_count_basis or "365")
    p = float(principal)

    if method == "bank_style":
        total_months = 0
        extra_days = 0
        has_ymd = tenure_years is not None or tenure_months is not None or tenure_days is not None
        if has_ymd and (int(tenure_years or 0) + int(tenure_months or 0) + int(tenure_days or 0) > 0):
            total_months = int(tenure_years or 0) * 12 + int(tenure_months or 0)
            extra_days = int(tenure_days or 0)
        elif start_date and computed_mat_date and computed_mat_date > start_date:
            dy, dm, dd = diff_tenure(start_date, computed_mat_date)
            total_months = dy * 12 + dm
            extra_days = dd
        elif tenure_value and tenure_value > 0:
            unit = (tenure_unit or "years").lower()
            if unit == "years":
                total_months = int(tenure_value) * 12
            elif unit == "months":
                total_months = int(tenure_value)
            else:
                extra_days = int(tenure_value)
        else:
            return round(p, 2), 0.0, 0.0, computed_mat_date

        period_m = FD_PERIOD_MONTHS.get(comp, 3)
        n = FD_COMPOUNDING_N.get(comp, 4)
        k = total_months // period_m
        rem_m = total_months % period_m
        if rem_m > 0:
            ref_start = start_date or date(2025, 1, 1)
            k_end = add_months(ref_start, k * period_m)
            rem_end = add_months(ref_start, total_months)
            leftover_days = (rem_end - k_end).days + extra_days
        else:
            leftover_days = extra_days

        compounded_amt = p * ((1.0 + r / n) ** k)
        raw_maturity = compounded_amt * (1.0 + r * (leftover_days / denom))
        maturity_amt = _apply_fd_rounding(raw_maturity, r_mode)
        interest_earned = round(maturity_amt - p, 2)
        eff_yield = (((1.0 + r / n) ** n) - 1.0) * 100.0 if r > 0 else 0.0
        return maturity_amt, interest_earned, round(eff_yield, 2), computed_mat_date

    # Standard or Simple
    if start_date and computed_mat_date and computed_mat_date > start_date:
        t = (computed_mat_date - start_date).days / denom
    elif tenure_years is not None or tenure_months is not None or tenure_days is not None:
        y = int(tenure_years or 0)
        m = int(tenure_months or 0)
        d = int(tenure_days or 0)
        if y + m + d <= 0:
            return round(p, 2), 0.0, 0.0, computed_mat_date
        t = float(y) + float(m) / 12.0 + float(d) / denom
    elif tenure_value and tenure_value > 0:
        unit = (tenure_unit or "years").lower()
        if unit == "years":
            t = float(tenure_value)
        elif unit == "months":
            t = float(tenure_value) / 12.0
        else:
            t = float(tenure_value) / denom
    else:
        return round(p, 2), 0.0, 0.0, computed_mat_date

    if method == "simple":
        raw_maturity = p * (1.0 + r * t)
        maturity_amt = _apply_fd_rounding(raw_maturity, r_mode)
        interest_earned = round(maturity_amt - p, 2)
        eff_yield = ((interest_earned / p / t) * 100.0) if (p > 0 and t > 0) else rate_pct
    else:
        n = FD_COMPOUNDING_N.get(comp, 4)
        raw_maturity = p * ((1.0 + r / n) ** (n * t))
        maturity_amt = _apply_fd_rounding(raw_maturity, r_mode)
        interest_earned = round(maturity_amt - p, 2)
        eff_yield = (((1.0 + r / n) ** n) - 1.0) * 100.0 if r > 0 else 0.0

    return (
        maturity_amt,
        interest_earned,
        round(eff_yield, 2),
        computed_mat_date,
    )


def calculate_fd_accrued_value(
    principal_flows: Sequence[tuple[date, float]],
    interest_rate: Optional[float],
    as_of_date: date,
    maturity_date: Optional[date] = None,
    compounding_frequency: Optional[str] = "quarterly",
    fd_calc_method: Optional[str] = "bank_style",
    day_count_basis: Optional[str] = "365",
) -> float:
    """
    Calculate accrued FD value up to min(as_of_date, maturity_date).
    Under bank_style, compounds full periods completed so far and adds simple interest for days since the last period.
    """
    if not principal_flows:
        return 0.0

    end_date = min(as_of_date, maturity_date) if maturity_date else as_of_date
    rate = (interest_rate or 0.0) / 100.0
    comp = (compounding_frequency or "quarterly").lower()
    method = (fd_calc_method or "bank_style").lower()
    if comp == "simple":
        method = "simple"
    n = FD_COMPOUNDING_N.get(comp, 4)
    period_m = FD_PERIOD_MONTHS.get(comp, 3)
    total_accrued = 0.0

    for start_d, amount in principal_flows:
        if amount <= 0:
            continue
        days = max(0, (end_date - start_d).days)
        if rate <= 0 or days == 0:
            total_accrued += amount
        elif method == "bank_style":
            denom = _fd_day_denom(start_d, end_date, day_count_basis or "365")
            ey, em, _ = diff_tenure(start_d, end_date)
            k = (ey * 12 + em) // period_m
            k_end = add_months(start_d, k * period_m)
            leftover = max(0, (end_date - k_end).days)
            compounded = amount * ((1.0 + rate / n) ** k)
            total_accrued += compounded * (1.0 + rate * (leftover / denom))
        else:
            denom = _fd_day_denom(start_d, end_date, day_count_basis or "365")
            t = days / denom
            if method == "simple":
                total_accrued += amount * (1.0 + rate * t)
            else:
                total_accrued += amount * ((1.0 + rate / n) ** (n * t))

    return round(total_accrued, 2)


def calculate_next_sip_date(
    sip_status: Optional[str],
    sip_day: Optional[int],
    sip_frequency: Optional[str],
    sip_start_date: Optional[date],
    sip_end_date: Optional[date],
    as_of_date: date,
) -> Optional[date]:
    if sip_status != "active" or not sip_day:
        return None
    day_clamped = max(1, min(31, int(sip_day)))
    step_months = FREQUENCY_MONTHS.get((sip_frequency or "monthly").lower(), 1)
    anchor = sip_start_date or as_of_date
    last_dom = calendar.monthrange(anchor.year, anchor.month)[1]
    candidate = date(anchor.year, anchor.month, min(day_clamped, last_dom))
    if candidate < anchor:
        candidate = add_months(candidate, step_months)
        last_dom = calendar.monthrange(candidate.year, candidate.month)[1]
        candidate = date(candidate.year, candidate.month, min(day_clamped, last_dom))

    guard = 0
    while candidate < as_of_date and guard < 600:
        candidate = add_months(candidate, step_months)
        last_dom = calendar.monthrange(candidate.year, candidate.month)[1]
        candidate = date(candidate.year, candidate.month, min(day_clamped, last_dom))
        guard += 1

    if sip_end_date and candidate > sip_end_date:
        return None
    return candidate


def _get(obj: Any, attr: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


def calculate_investment_metrics(
    investment: Any,
    transactions: Iterable[Any],
    as_of_date: Optional[date] = None,
) -> InvestmentMetrics:
    """Compute all financial metrics for a single investment."""
    ref_date = as_of_date or date.today()
    inv_id = _get(investment, "id", 0)
    asset_type = _get(investment, "asset_type", "other")
    is_unit_based = asset_type in UNIT_BASED_ASSET_TYPES

    sorted_txs = sorted(
        transactions,
        key=lambda tx: (_get(tx, "date"), _get(tx, "id", 0) or 0),
    )

    total_invested = 0.0
    total_returned = 0.0
    units_held = 0.0
    cost_basis = 0.0
    realised_pnl = 0.0
    cash_flows: list[tuple[date, float]] = []
    fd_deposit_lots: list[tuple[date, float]] = []

    for tx in sorted_txs:
        tx_type = _get(tx, "type")
        tx_date = _get(tx, "date")
        qty = _get(tx, "quantity")
        amount = float(_get(tx, "amount") or 0.0)
        fees = float(_get(tx, "fees") or 0.0)

        if tx_type in OUTFLOW_TYPES:
            outflow = amount + fees
            total_invested += outflow
            cash_flows.append((tx_date, -outflow))

            if is_unit_based:
                if qty is not None and qty > 0:
                    units_held += float(qty)
                    cost_basis += outflow
                else:
                    cost_basis += outflow
            else:
                cost_basis += outflow
                if asset_type == "fd":
                    fd_deposit_lots.append((tx_date, outflow))

        elif tx_type in INFLOW_TYPES:
            net_inflow = amount - fees
            total_returned += net_inflow
            cash_flows.append((tx_date, net_inflow))

            if tx_type == "sell" and is_unit_based:
                if qty is not None and qty > 0 and units_held > 0:
                    avg_cost = cost_basis / units_held
                    sold_qty = min(float(qty), units_held)
                    cost_of_sold = avg_cost * sold_qty
                    realised_pnl += net_inflow - cost_of_sold
                    units_held -= sold_qty
                    cost_basis -= cost_of_sold
                    if units_held <= 1e-12:
                        units_held = 0.0
                        cost_basis = 0.0
                else:
                    realised_pnl += net_inflow
            elif tx_type in ("dividend", "interest"):
                realised_pnl += net_inflow
            elif tx_type in ("maturity", "withdrawal"):
                if is_unit_based and qty is not None and qty > 0 and units_held > 0:
                    avg_cost = cost_basis / units_held
                    removed_qty = min(float(qty), units_held)
                    cost_of_removed = avg_cost * removed_qty
                    realised_pnl += net_inflow - cost_of_removed
                    units_held -= removed_qty
                    cost_basis -= cost_of_removed
                    if units_held <= 1e-12:
                        units_held = 0.0
                        cost_basis = 0.0
                else:
                    # Non-unit principal recovery then realised gain
                    if net_inflow <= cost_basis:
                        cost_basis -= net_inflow
                    else:
                        realised_pnl += net_inflow - cost_basis
                        cost_basis = 0.0

                    if asset_type == "fd":
                        # Reduce FD deposit lots FIFO for accrual
                        remaining_to_reduce = net_inflow
                        new_lots: list[tuple[date, float]] = []
                        for lot_date, lot_amt in fd_deposit_lots:
                            if remaining_to_reduce <= 0:
                                new_lots.append((lot_date, lot_amt))
                            elif lot_amt <= remaining_to_reduce:
                                remaining_to_reduce -= lot_amt
                            else:
                                new_lots.append((lot_date, lot_amt - remaining_to_reduce))
                                remaining_to_reduce = 0.0
                        fd_deposit_lots = new_lots

    xirr_is_approximate = False
    fd_maturity_amount: Optional[float] = None
    fd_interest_earned: Optional[float] = None
    fd_effective_yield: Optional[float] = None
    next_sip_date: Optional[date] = None

    if asset_type == "mutual_fund":
        inv_amt = _get(investment, "invested_amount")
        if not sorted_txs and inv_amt is not None and float(inv_amt) > 0:
            total_invested = float(inv_amt)
            cost_basis = total_invested
            xirr_is_approximate = True
            start_ref = _get(investment, "sip_start_date") or _get(investment, "start_date")
            if start_ref is not None:
                cash_flows.append((start_ref, -total_invested))
        manual_units = _get(investment, "units_held_manual")
        if units_held <= 0 and manual_units is not None and float(manual_units) > 0:
            units_held = float(manual_units)
        next_sip_date = calculate_next_sip_date(
            _get(investment, "sip_status"),
            _get(investment, "sip_day"),
            _get(investment, "sip_frequency"),
            _get(investment, "sip_start_date"),
            _get(investment, "sip_end_date"),
            ref_date,
        )

    if asset_type == "fd":
        p_amt = _get(investment, "principal_amount")
        fd_start = _get(investment, "start_date")
        if not sorted_txs and p_amt is not None and float(p_amt) > 0:
            total_invested = float(p_amt)
            cost_basis = total_invested
            if fd_start is not None:
                fd_deposit_lots = [(fd_start, total_invested)]
                cash_flows.append((fd_start, -total_invested))

        principal_for_mat = float(p_amt) if p_amt is not None else (total_invested if total_invested > 0 else cost_basis)
        saved_method = _get(investment, "fd_calc_method")
        eff_method = saved_method or ("standard" if _get(investment, "maturity_amount") is not None else "bank_style")
        eff_basis = _get(investment, "fd_day_count_basis") or "365"
        eff_round = _get(investment, "fd_rounding_mode")
        calc_mat, calc_int, calc_yield, _ = calculate_fd_maturity(
            principal=principal_for_mat,
            interest_rate=_get(investment, "interest_rate"),
            tenure_value=_get(investment, "tenure_value"),
            tenure_unit=_get(investment, "tenure_unit"),
            start_date=_get(investment, "start_date"),
            maturity_date=_get(investment, "maturity_date"),
            compounding_frequency=_get(investment, "compounding_frequency") or "quarterly",
            tenure_years=_get(investment, "tenure_years"),
            tenure_months=_get(investment, "tenure_months"),
            tenure_days=_get(investment, "tenure_days"),
            fd_calc_method=eff_method,
            day_count_basis=eff_basis,
            rounding_mode=eff_round,
        )
        if _get(investment, "maturity_amount_is_manual") and _get(investment, "maturity_amount") is not None:
            fd_maturity_amount = round(float(_get(investment, "maturity_amount")), 2)
            fd_interest_earned = round(fd_maturity_amount - principal_for_mat, 2)
            fd_effective_yield = calc_yield
        else:
            fd_maturity_amount = calc_mat
            fd_interest_earned = calc_int
            fd_effective_yield = calc_yield

    average_buy_price: Optional[float] = None
    if is_unit_based:
        average_buy_price = round(cost_basis / units_held, 4) if units_held > 0 else 0.0
    elif asset_type == "mutual_fund" and units_held > 0 and cost_basis > 0:
        average_buy_price = round(cost_basis / units_held, 4)

    # Current value calculation
    manual_value = _get(investment, "current_value")
    current_price = _get(investment, "current_price")

    if is_unit_based:
        current_value = units_held * float(current_price or 0.0)
    elif asset_type == "mutual_fund":
        if manual_value is not None:
            current_value = float(manual_value)
        elif units_held > 0 and current_price is not None:
            current_value = units_held * float(current_price)
        else:
            current_value = cost_basis
    elif asset_type == "fd":
        if manual_value is not None:
            current_value = float(manual_value)
        elif cost_basis <= 1e-9:
            current_value = 0.0
        else:
            mat_d = _get(investment, "maturity_date")
            fd_start = _get(investment, "start_date")
            if (
                mat_d is not None
                and ref_date >= mat_d
                and _get(investment, "maturity_amount_is_manual")
                and fd_maturity_amount is not None
            ):
                current_value = fd_maturity_amount
            elif fd_start is None and not fd_deposit_lots:
                # Without a start date (and no dated deposit txs), show principal without growing it
                current_value = cost_basis
            else:
                lots = fd_deposit_lots
                if not lots:
                    lots = [(fd_start or ref_date, cost_basis)]
                current_value = calculate_fd_accrued_value(
                    lots,
                    _get(investment, "interest_rate"),
                    ref_date,
                    mat_d,
                    _get(investment, "compounding_frequency") or "quarterly",
                    fd_calc_method=eff_method,
                    day_count_basis=eff_basis,
                )
    has_current_value = True
    next_premium_due: Optional[date] = None
    premium_due_months: Optional[dict[str, float]] = None
    premium_due_day: Optional[int] = None
    premium_per_year: Optional[float] = None
    premiums_remaining: Optional[int] = None
    premiums_paid_count: Optional[int] = None
    last_premium_paid_date: Optional[date] = None
    premium_is_manual: bool = False
    missing_premium_data: bool = False

    if asset_type == "lic":
        sched = compute_insurance_schedule(investment, sorted_txs, as_of_date=ref_date)
        total_invested = float(sched["total_invested"])
        cost_basis = max(0.0, total_invested - total_returned)
        next_premium_due = sched["next_premium_due"]
        premium_due_months = sched["due_months"] or None
        premium_due_day = sched["due_day"]
        premium_per_year = sched["premium_per_year"]
        premiums_remaining = sched["premiums_remaining"]
        premiums_paid_count = sched["premiums_paid_count"]
        last_premium_paid_date = sched["last_premium_paid_date"]
        premium_is_manual = sched["premium_is_manual"]
        missing_premium_data = sched["missing_premium_data"]

        if manual_value is not None:
            current_value: Optional[float] = float(manual_value)
            unrealised_pnl: Optional[float] = current_value - cost_basis
            total_pnl: Optional[float] = realised_pnl + unrealised_pnl
            return_pct: Optional[float] = (total_pnl / total_invested * 100.0) if total_invested > 0 else 0.0
            xirr_flows = list(cash_flows)
            if not xirr_flows and sched["premium_history"]:
                for h in sched["premium_history"]:
                    if h["status"] in ("paid", "assumed_paid") and h["amount"] > 0:
                        hd = _to_date(h["date"])
                        if hd is not None:
                            xirr_flows.append((hd, -float(h["amount"])))
            if current_value > 0:
                xirr_flows.append((ref_date, current_value))
            xirr_val = calculate_xirr(xirr_flows, as_of_date=ref_date)
        else:
            has_current_value = False
            current_value = None
            unrealised_pnl = None
            total_pnl = None
            return_pct = None
            xirr_val = None
    else:
        if asset_type == "other":
            # Other: manual value, falling back to remaining invested (cost_basis)
            if manual_value is not None:
                current_value = float(manual_value)
            else:
                current_value = cost_basis

        unrealised_pnl = current_value - cost_basis
        total_pnl = realised_pnl + unrealised_pnl
        return_pct = (total_pnl / total_invested * 100.0) if total_invested > 0 else 0.0

        # XIRR with today's current value as final inflow
        xirr_flows = list(cash_flows)
        if asset_type == "fd" and _get(investment, "start_date") is None and not fd_deposit_lots:
            xirr_val = None
        else:
            if current_value is not None and current_value > 0:
                xirr_flows.append((ref_date, current_value))
            xirr_val = calculate_xirr(xirr_flows, as_of_date=ref_date)

    return InvestmentMetrics(
        investment_id=inv_id,
        total_invested=round(total_invested, 2),
        total_returned=round(total_returned, 2),
        units_held=round(units_held, 6),
        average_buy_price=average_buy_price,
        cost_basis=round(cost_basis, 2),
        current_value=round(current_value, 2) if current_value is not None else None,
        realised_pnl=round(realised_pnl, 2),
        unrealised_pnl=round(unrealised_pnl, 2) if unrealised_pnl is not None else None,
        total_pnl=round(total_pnl, 2) if total_pnl is not None else None,
        return_pct=round(return_pct, 2) if return_pct is not None else None,
        xirr=xirr_val,
        xirr_is_approximate=xirr_is_approximate,
        has_current_value=has_current_value,
        next_premium_due=next_premium_due,
        premium_due_months=premium_due_months,
        premium_due_day=premium_due_day,
        premium_per_year=premium_per_year,
        premiums_remaining=premiums_remaining,
        premiums_paid_count=premiums_paid_count,
        last_premium_paid_date=last_premium_paid_date,
        premium_is_manual=premium_is_manual,
        missing_premium_data=missing_premium_data,
        next_sip_date=next_sip_date,
        fd_maturity_amount=fd_maturity_amount,
        fd_interest_earned=fd_interest_earned,
        fd_effective_yield=fd_effective_yield,
    )


def calculate_portfolio_summary(
    investments: Sequence[Any],
    as_of_date: Optional[date] = None,
    include_insurance_in_invested: bool = False,
) -> dict[str, Any]:
    """Compute portfolio-wide totals, allocation, gainers/losers, monthly invested, and alerts."""
    ref_date = as_of_date or date.today()

    total_invested = 0.0
    total_returned = 0.0
    total_current_value = 0.0
    total_realised_pnl = 0.0
    total_unrealised_pnl = 0.0
    all_cash_flows: list[tuple[date, float]] = []

    allocation_map: dict[str, dict[str, float]] = {}
    monthly_map: dict[str, float] = {}
    enriched_items: list[dict[str, Any]] = []

    upcoming_maturities: list[dict[str, Any]] = []
    upcoming_premiums: list[dict[str, Any]] = []
    active_sips_count = 0
    active_sips_monthly_total = 0.0
    insurance_premiums_paid = 0.0
    insurance_yearly_premium = 0.0

    for inv in investments:
        txs = _get(inv, "transactions", []) or []
        metrics = calculate_investment_metrics(inv, txs, as_of_date=ref_date)

        asset_type = _get(inv, "asset_type", "other")
        if asset_type == "lic":
            insurance_premiums_paid += metrics.total_invested
            if (_get(inv, "status", "active") or "active") != "closed" and metrics.premium_per_year:
                insurance_yearly_premium += metrics.premium_per_year

            if metrics.has_current_value and metrics.current_value is not None:
                total_invested += metrics.total_invested
                total_returned += metrics.total_returned
                total_current_value += metrics.current_value
                total_realised_pnl += metrics.realised_pnl
                total_unrealised_pnl += metrics.unrealised_pnl or 0.0
                if asset_type not in allocation_map:
                    allocation_map[asset_type] = {"current_value": 0.0, "total_invested": 0.0}
                allocation_map[asset_type]["current_value"] += metrics.current_value
                allocation_map[asset_type]["total_invested"] += metrics.total_invested
            elif include_insurance_in_invested:
                total_invested += metrics.total_invested
                if asset_type not in allocation_map:
                    allocation_map[asset_type] = {"current_value": 0.0, "total_invested": 0.0}
                allocation_map[asset_type]["total_invested"] += metrics.total_invested
        else:
            total_invested += metrics.total_invested
            total_returned += metrics.total_returned
            total_current_value += metrics.current_value or 0.0
            total_realised_pnl += metrics.realised_pnl
            total_unrealised_pnl += metrics.unrealised_pnl or 0.0
            if asset_type not in allocation_map:
                allocation_map[asset_type] = {"current_value": 0.0, "total_invested": 0.0}
            allocation_map[asset_type]["current_value"] += metrics.current_value or 0.0
            allocation_map[asset_type]["total_invested"] += metrics.total_invested

        if (
            asset_type == "mutual_fund"
            and _get(inv, "sip_status") == "active"
            and (_get(inv, "status", "active") or "active") != "closed"
        ):
            sip_amt = float(_get(inv, "sip_amount") or 0.0)
            if sip_amt > 0:
                active_sips_count += 1
                sip_freq = (_get(inv, "sip_frequency") or "monthly").lower()
                months_per_sip = FREQUENCY_MONTHS.get(sip_freq, 1)
                active_sips_monthly_total += sip_amt / months_per_sip

        include_flows = asset_type != "lic" or metrics.has_current_value
        if include_flows and not txs and metrics.total_invested > 0:
            synth_date = (
                _get(inv, "sip_start_date") or _get(inv, "start_date") or ref_date
            )
            all_cash_flows.append((synth_date, -metrics.total_invested))
            m_key = synth_date.strftime("%Y-%m")
            monthly_map[m_key] = monthly_map.get(m_key, 0.0) + metrics.total_invested

        last_premium_date: Optional[date] = None
        last_premium_amount: Optional[float] = None

        for tx in txs:
            tx_type = _get(tx, "type")
            tx_date = _get(tx, "date")
            amount = float(_get(tx, "amount") or 0.0)
            fees = float(_get(tx, "fees") or 0.0)

            if tx_type in OUTFLOW_TYPES:
                outflow = amount + fees
                if include_flows:
                    all_cash_flows.append((tx_date, -outflow))
                    month_key = tx_date.strftime("%Y-%m")
                    monthly_map[month_key] = monthly_map.get(month_key, 0.0) + outflow
                if tx_type == "premium":
                    if last_premium_date is None or tx_date >= last_premium_date:
                        last_premium_date = tx_date
                        last_premium_amount = amount
            elif tx_type in INFLOW_TYPES:
                if include_flows:
                    all_cash_flows.append((tx_date, amount - fees))

        if asset_type != "lic" or metrics.has_current_value:
            enriched_items.append(
                {
                    "id": _get(inv, "id"),
                    "name": _get(inv, "name"),
                    "asset_type": asset_type,
                    "symbol": _get(inv, "symbol"),
                    "current_value": metrics.current_value,
                    "total_invested": metrics.total_invested,
                    "total_pnl": metrics.total_pnl,
                    "return_pct": metrics.return_pct,
                }
            )

        # Alerts: FD / LIC maturities in next 90 days
        maturity_date = _get(inv, "maturity_date")
        if asset_type in ("fd", "lic") and maturity_date is not None:
            days_remaining = (maturity_date - ref_date).days
            if 0 <= days_remaining <= 90:
                upcoming_maturities.append(
                    {
                        "investment_id": _get(inv, "id"),
                        "name": _get(inv, "name"),
                        "asset_type": asset_type,
                        "maturity_date": maturity_date.isoformat(),
                        "days_remaining": days_remaining,
                        "current_value": metrics.current_value,
                    }
                )

        # Alerts: Next LIC premium due date
        freq = _get(inv, "premium_frequency")
        if asset_type == "lic" and freq in FREQUENCY_MONTHS:
            # Stop alerting if policy has already matured
            if maturity_date is None or maturity_date >= ref_date:
                base_date = last_premium_date or _get(inv, "start_date")
                if base_date is not None:
                    step_months = FREQUENCY_MONTHS[freq]
                    due_date = add_months(base_date, step_months)
                    # If due date is within next 90 days or overdue (up to 60 days)
                    days_until_due = (due_date - ref_date).days
                    if -60 <= days_until_due <= 90:
                        upcoming_premiums.append(
                            {
                                "investment_id": _get(inv, "id"),
                                "name": _get(inv, "name"),
                                "policy_number": _get(inv, "policy_number"),
                                "premium_frequency": freq,
                                "due_date": due_date.isoformat(),
                                "days_until_due": days_until_due,
                                "is_overdue": days_until_due < 0,
                                "estimated_amount": round(last_premium_amount, 2)
                                if last_premium_amount is not None
                                else None,
                            }
                        )

    total_pnl = total_realised_pnl + total_unrealised_pnl
    return_pct = (total_pnl / total_invested * 100.0) if total_invested > 0 else 0.0

    if total_current_value > 0:
        all_cash_flows.append((ref_date, total_current_value))
    portfolio_xirr = calculate_xirr(all_cash_flows, as_of_date=ref_date)

    allocation = []
    for asset_type, vals in allocation_map.items():
        val = round(vals["current_value"], 2)
        pct = round((val / total_current_value * 100.0), 2) if total_current_value > 0 else 0.0
        allocation.append(
            {
                "asset_type": asset_type,
                "label": ASSET_TYPE_LABELS.get(asset_type, asset_type),
                "current_value": val,
                "total_invested": round(vals["total_invested"], 2),
                "percentage": pct,
            }
        )
    allocation.sort(key=lambda x: x["current_value"], reverse=True)

    gainers = sorted(
        [item for item in enriched_items if item["total_pnl"] > 0],
        key=lambda x: x["total_pnl"],
        reverse=True,
    )[:5]
    losers = sorted(
        [item for item in enriched_items if item["total_pnl"] < 0],
        key=lambda x: x["total_pnl"],
    )[:5]

    monthly_invested = [
        {"month": m, "amount": round(amt, 2)}
        for m, amt in sorted(monthly_map.items())
    ]

    upcoming_maturities.sort(key=lambda x: x["days_remaining"])
    upcoming_premiums.sort(key=lambda x: x["days_until_due"])

    return {
        "summary": {
            "total_invested": round(total_invested, 2),
            "total_returned": round(total_returned, 2),
            "current_value": round(total_current_value, 2),
            "realised_pnl": round(total_realised_pnl, 2),
            "unrealised_pnl": round(total_unrealised_pnl, 2),
            "total_pnl": round(total_pnl, 2),
            "return_pct": round(return_pct, 2),
            "xirr": portfolio_xirr,
            "investment_count": len(investments),
            "active_sips_count": active_sips_count,
            "active_sips_monthly_total": round(active_sips_monthly_total, 2),
            "insurance_premiums_paid": round(insurance_premiums_paid, 2),
            "insurance_yearly_premium": round(insurance_yearly_premium, 2),
            "include_insurance_in_invested": include_insurance_in_invested,
        },
        "allocation": allocation,
        "top_gainers": gainers,
        "top_losers": losers,
        "monthly_invested": monthly_invested,
        "alerts": {
            "upcoming_maturities": upcoming_maturities,
            "upcoming_premiums": upcoming_premiums,
        },
    }
