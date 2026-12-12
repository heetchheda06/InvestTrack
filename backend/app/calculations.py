from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable, Optional, Sequence


OUTFLOW_TYPES = frozenset({"buy", "sip", "deposit", "premium"})
INFLOW_TYPES = frozenset({"sell", "maturity", "dividend", "interest", "withdrawal"})
UNIT_BASED_ASSET_TYPES = frozenset({"stock_etf", "mutual_fund", "crypto", "gold"})

ASSET_TYPE_LABELS = {
    "stock_etf": "Stocks & ETFs",
    "mutual_fund": "Mutual Funds",
    "crypto": "Crypto",
    "gold": "Gold",
    "fd": "Fixed Deposits",
    "lic": "LIC / Insurance",
    "other": "Other",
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
    current_value: float
    realised_pnl: float
    unrealised_pnl: float
    total_pnl: float
    return_pct: float
    xirr: Optional[float]
    next_premium_due: Optional[date] = None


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


def calculate_fd_accrued_value(
    principal_flows: Sequence[tuple[date, float]],
    interest_rate: Optional[float],
    as_of_date: date,
    maturity_date: Optional[date] = None,
) -> float:
    """
    Calculate accrued FD value using quarterly compounding:
      A = P * (1 + r / (4 * 100)) ** (4 * t)
    where t = days / 365.0 up to min(as_of_date, maturity_date).
    """
    if not principal_flows:
        return 0.0

    end_date = min(as_of_date, maturity_date) if maturity_date else as_of_date
    rate = (interest_rate or 0.0) / 100.0
    total_accrued = 0.0

    for start_d, amount in principal_flows:
        if amount <= 0:
            continue
        days = max(0, (end_date - start_d).days)
        if rate <= 0 or days == 0:
            total_accrued += amount
        else:
            t = days / 365.0
            total_accrued += amount * ((1.0 + rate / 4.0) ** (4.0 * t))

    return round(total_accrued, 2)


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

    average_buy_price: Optional[float] = None
    if is_unit_based:
        average_buy_price = round(cost_basis / units_held, 4) if units_held > 0 else 0.0

    # Current value calculation
    manual_value = _get(investment, "current_value")
    current_price = _get(investment, "current_price")

    if is_unit_based:
        current_value = units_held * float(current_price or 0.0)
    elif asset_type == "fd":
        if manual_value is not None:
            current_value = float(manual_value)
        elif cost_basis <= 1e-9:
            current_value = 0.0
        else:
            lots = fd_deposit_lots
            if not lots:
                start_d = _get(investment, "start_date") or ref_date
                lots = [(start_d, cost_basis)]
            current_value = calculate_fd_accrued_value(
                lots,
                _get(investment, "interest_rate"),
                ref_date,
                _get(investment, "maturity_date"),
            )
    else:
        # LIC and other: manual value, falling back to remaining invested (cost_basis)
        if manual_value is not None:
            current_value = float(manual_value)
        else:
            current_value = cost_basis

    unrealised_pnl = current_value - cost_basis
    total_pnl = realised_pnl + unrealised_pnl
    return_pct = (total_pnl / total_invested * 100.0) if total_invested > 0 else 0.0

    # XIRR with today's current value as final inflow
    xirr_flows = list(cash_flows)
    if current_value > 0:
        xirr_flows.append((ref_date, current_value))
    xirr_val = calculate_xirr(xirr_flows, as_of_date=ref_date)

    # Next LIC premium due date
    next_premium_due: Optional[date] = None
    freq = _get(investment, "premium_frequency")
    maturity_d = _get(investment, "maturity_date")
    if asset_type == "lic" and freq in FREQUENCY_MONTHS:
        if maturity_d is None or maturity_d >= ref_date:
            prem_dates = [
                _get(tx, "date") for tx in sorted_txs if _get(tx, "type") == "premium"
            ]
            base_date = prem_dates[-1] if prem_dates else _get(investment, "start_date")
            if base_date is not None:
                next_premium_due = add_months(base_date, FREQUENCY_MONTHS[freq])

    return InvestmentMetrics(
        investment_id=inv_id,
        total_invested=round(total_invested, 2),
        total_returned=round(total_returned, 2),
        units_held=round(units_held, 6),
        average_buy_price=average_buy_price,
        cost_basis=round(cost_basis, 2),
        current_value=round(current_value, 2),
        realised_pnl=round(realised_pnl, 2),
        unrealised_pnl=round(unrealised_pnl, 2),
        total_pnl=round(total_pnl, 2),
        return_pct=round(return_pct, 2),
        xirr=xirr_val,
        next_premium_due=next_premium_due,
    )


def calculate_portfolio_summary(
    investments: Sequence[Any],
    as_of_date: Optional[date] = None,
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

    for inv in investments:
        txs = _get(inv, "transactions", []) or []
        metrics = calculate_investment_metrics(inv, txs, as_of_date=ref_date)

        total_invested += metrics.total_invested
        total_returned += metrics.total_returned
        total_current_value += metrics.current_value
        total_realised_pnl += metrics.realised_pnl
        total_unrealised_pnl += metrics.unrealised_pnl

        asset_type = _get(inv, "asset_type", "other")
        if asset_type not in allocation_map:
            allocation_map[asset_type] = {"current_value": 0.0, "total_invested": 0.0}
        allocation_map[asset_type]["current_value"] += metrics.current_value
        allocation_map[asset_type]["total_invested"] += metrics.total_invested

        last_premium_date: Optional[date] = None
        last_premium_amount: Optional[float] = None

        for tx in txs:
            tx_type = _get(tx, "type")
            tx_date = _get(tx, "date")
            amount = float(_get(tx, "amount") or 0.0)
            fees = float(_get(tx, "fees") or 0.0)

            if tx_type in OUTFLOW_TYPES:
                outflow = amount + fees
                all_cash_flows.append((tx_date, -outflow))
                month_key = tx_date.strftime("%Y-%m")
                monthly_map[month_key] = monthly_map.get(month_key, 0.0) + outflow
                if tx_type == "premium":
                    if last_premium_date is None or tx_date >= last_premium_date:
                        last_premium_date = tx_date
                        last_premium_amount = amount
            elif tx_type in INFLOW_TYPES:
                all_cash_flows.append((tx_date, amount - fees))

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
