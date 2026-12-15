from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable, Optional, Sequence

from .calculations import (
    ASSET_TYPE_LABELS,
    FREQUENCY_MONTHS,
    UNIT_BASED_ASSET_TYPES,
    add_months,
    calculate_investment_metrics,
)

SEVERITY_RANK = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
}

ALERT_TYPE_LABELS = {
    "expired": "Expired / Matured",
    "expiring_soon": "Expiring Soon",
    "lic_premium_due": "LIC Premium Due",
    "stale_price": "Stale Prices",
}


def _get(obj: Any, attr: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


def compute_alerts(
    investments: Sequence[Any],
    alert_states: Iterable[Any] = (),
    as_of_date: Optional[date] = None,
) -> list[dict[str, Any]]:
    """
    Compute sorted, active alerts across investments, filtering out dismissed
    or currently snoozed alerts from alert_states.
    """
    ref_date = as_of_date or date.today()

    state_map: dict[tuple[int, str], Any] = {}
    for st in alert_states:
        inv_id = _get(st, "investment_id")
        a_type = _get(st, "alert_type")
        if inv_id is not None and a_type:
            state_map[(inv_id, a_type)] = st

    def is_suppressed(inv_id: int, alert_type: str) -> bool:
        st = state_map.get((inv_id, alert_type))
        if not st:
            return False
        if _get(st, "dismissed_at") is not None:
            return True
        snoozed_until = _get(st, "snoozed_until")
        if snoozed_until is not None and snoozed_until > ref_date:
            return True
        return False

    alerts: list[dict[str, Any]] = []

    for inv in investments:
        inv_id = _get(inv, "id")
        name = _get(inv, "name", "Unnamed")
        asset_type = _get(inv, "asset_type", "other")
        status = _get(inv, "status", "active") or "active"
        if status == "closed":
            continue

        txs = _get(inv, "transactions", []) or []
        metrics = calculate_investment_metrics(inv, txs, as_of_date=ref_date)

        # 1 & 2. Expired / Matured or Expiring Soon (never for stocks & ETFs)
        maturity_date: Optional[date] = _get(inv, "maturity_date")
        if maturity_date is not None and asset_type != "stock_etf":
            days_diff = (maturity_date - ref_date).days
            if days_diff <= 0:
                alert_type = "expired"
                if not is_suppressed(inv_id, alert_type):
                    days_ago = abs(days_diff)
                    msg = (
                        f"{name} matured today. Record the maturity amount."
                        if days_ago == 0
                        else f"{name} matured {days_ago} day{'s' if days_ago != 1 else ''} ago. Record the maturity amount."
                    )
                    alerts.append(
                        {
                            "investment_id": inv_id,
                            "investment_name": name,
                            "asset_type": asset_type,
                            "asset_type_label": ASSET_TYPE_LABELS.get(asset_type, asset_type),
                            "alert_type": alert_type,
                            "alert_type_label": ALERT_TYPE_LABELS[alert_type],
                            "severity": "critical",
                            "color": "red",
                            "message": msg,
                            "date": maturity_date.isoformat(),
                            "days_delta": days_diff,
                            "suggested_amount": metrics.current_value,
                        }
                    )
            elif days_diff <= 90:
                alert_type = "expiring_soon"
                if not is_suppressed(inv_id, alert_type):
                    severity = "high" if days_diff <= 30 else "medium"
                    color = "orange" if days_diff <= 30 else "yellow"
                    msg = (
                        f"{name} matures in {days_diff} day{'s' if days_diff != 1 else ''}."
                    )
                    alerts.append(
                        {
                            "investment_id": inv_id,
                            "investment_name": name,
                            "asset_type": asset_type,
                            "asset_type_label": ASSET_TYPE_LABELS.get(asset_type, asset_type),
                            "alert_type": alert_type,
                            "alert_type_label": ALERT_TYPE_LABELS[alert_type],
                            "severity": severity,
                            "color": color,
                            "message": msg,
                            "date": maturity_date.isoformat(),
                            "days_delta": days_diff,
                            "suggested_amount": metrics.current_value,
                        }
                    )

        # 3. LIC premium due / overdue
        freq = _get(inv, "premium_frequency")
        if asset_type == "lic" and freq in FREQUENCY_MONTHS:
            if maturity_date is None or maturity_date >= ref_date:
                prem_txs = sorted(
                    [tx for tx in txs if _get(tx, "type") == "premium"],
                    key=lambda tx: (_get(tx, "date"), _get(tx, "id", 0) or 0),
                )
                base_date = (
                    _get(prem_txs[-1], "date")
                    if prem_txs
                    else _get(inv, "start_date")
                )
                if base_date is not None:
                    due_date = add_months(base_date, FREQUENCY_MONTHS[freq])
                    days_until = (due_date - ref_date).days
                    if days_until <= 90:
                        alert_type = "lic_premium_due"
                        if not is_suppressed(inv_id, alert_type):
                            if days_until < 0:
                                days_over = abs(days_until)
                                severity = "critical"
                                color = "red"
                                msg = f"{name} premium overdue by {days_over} day{'s' if days_over != 1 else ''}."
                            elif days_until == 0:
                                severity = "high"
                                color = "orange"
                                msg = f"{name} premium due today."
                            else:
                                severity = "high" if days_until <= 30 else "medium"
                                color = "orange" if days_until <= 30 else "yellow"
                                msg = f"{name} premium due in {days_until} day{'s' if days_until != 1 else ''}."

                            est_amount = _get(inv, "premium_amount")
                            if est_amount is None and prem_txs:
                                est_amount = _get(prem_txs[-1], "amount")

                            alerts.append(
                                {
                                    "investment_id": inv_id,
                                    "investment_name": name,
                                    "asset_type": asset_type,
                                    "asset_type_label": ASSET_TYPE_LABELS.get(asset_type, asset_type),
                                    "alert_type": alert_type,
                                    "alert_type_label": ALERT_TYPE_LABELS[alert_type],
                                    "severity": severity,
                                    "color": color,
                                    "message": msg,
                                    "date": due_date.isoformat(),
                                    "days_delta": days_until,
                                    "suggested_amount": round(float(est_amount), 2)
                                    if est_amount is not None
                                    else None,
                                }
                            )

        # 4. Stale price / value (> 30 days since last update)
        if asset_type in UNIT_BASED_ASSET_TYPES or asset_type in ("other", "lic"):
            updated_at = _get(inv, "updated_at")
            if updated_at is not None:
                updated_d = (
                    updated_at.date()
                    if isinstance(updated_at, datetime)
                    else updated_at
                )
                days_stale = (ref_date - updated_d).days
                if days_stale > 30:
                    alert_type = "stale_price"
                    if not is_suppressed(inv_id, alert_type):
                        alerts.append(
                            {
                                "investment_id": inv_id,
                                "investment_name": name,
                                "asset_type": asset_type,
                                "asset_type_label": ASSET_TYPE_LABELS.get(asset_type, asset_type),
                                "alert_type": alert_type,
                                "alert_type_label": ALERT_TYPE_LABELS[alert_type],
                                "severity": "low",
                                "color": "muted",
                                "message": f"{name} price/value not updated for {days_stale} days.",
                                "date": updated_d.isoformat(),
                                "days_delta": -days_stale,
                                "suggested_amount": None,
                            }
                        )

    alerts.sort(
        key=lambda a: (
            SEVERITY_RANK.get(a["severity"], 99),
            a["days_delta"],
            a["investment_name"].lower(),
        )
    )
    return alerts
