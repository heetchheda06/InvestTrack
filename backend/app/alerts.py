from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable, Optional, Sequence

from .calculations import (
    ASSET_TYPE_LABELS,
    calculate_investment_metrics,
    compute_insurance_schedule,
    today_ist,
)

SEVERITY_RANK = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
}

ALERT_TYPE_LABELS = {
    "expired": "Matured / Expired",
    "expiring_soon": "Maturing Soon",
    "lic_premium_due": "Insurance Premium",
    "sip_ending": "SIP Ending",
}

MAX_OVERDUE_REMINDER_DAYS = 10


def _get(obj: Any, attr: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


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


def _last4(val: Any) -> Optional[str]:
    if not val:
        return None
    s = str(val).strip()
    if len(s) <= 4:
        return s
    return f"••••{s[-4:]}"


def _format_due_phrase(prefix: str, days_diff: int, *, past_verb: str = "overdue") -> str:
    if days_diff == 0:
        return f"{prefix} due today."
    if days_diff == 1:
        return f"{prefix} due tomorrow."
    if days_diff > 1:
        return f"{prefix} due in {days_diff} days."
    days_over = abs(days_diff)
    return f"{prefix} {past_verb} by {days_over} day{'s' if days_over != 1 else ''}."


def _format_maturity_phrase(name: str, days_diff: int) -> str:
    if days_diff == 0:
        return f"{name} matures today."
    if days_diff == 1:
        return f"{name} matures tomorrow."
    if days_diff > 1:
        return f"{name} matures in {days_diff} days."
    days_over = abs(days_diff)
    return f"{name} overdue by {days_over} day{'s' if days_over != 1 else ''}."


def compute_alerts(
    investments: Sequence[Any],
    alert_states: Iterable[Any] = (),
    as_of_date: Optional[date] = None,
    settings: Optional[Any] = None,
    *,
    include_overdue_archive: bool = False,
) -> list[dict[str, Any]]:
    """
    Compute sorted, active reminders across investments using IST dates.
    - Appears only within `start_days` (default 10) before due/expiry date.
    - Repeats every `repeat_days` (default 2) after dismissal ("Remind me later").
    - Overdue items repeat for up to 10 days after due date, then move to item's Overdue list.
    """
    ref_date = as_of_date or today_ist()

    start_days = int(_get(settings, "reminder_start_days", 10) or 10) if settings else 10
    lic_enabled = bool(_get(settings, "reminder_lic_enabled", True)) if settings else True
    fd_enabled = bool(_get(settings, "reminder_fd_enabled", True)) if settings else True
    other_enabled = bool(_get(settings, "reminder_other_enabled", True)) if settings else True
    sip_enabled = bool(_get(settings, "reminder_sip_enabled", True)) if settings else True

    state_map: dict[tuple[int, str], Any] = {}
    for st in alert_states:
        inv_id = _get(st, "investment_id")
        a_type = _get(st, "alert_type")
        if inv_id is not None and a_type:
            state_map[(inv_id, a_type)] = st

    def is_suppressed(inv_id: int, alert_type: str, target_d: date) -> bool:
        st = state_map.get((inv_id, alert_type))
        if not st:
            return False
        st_target = _to_date(_get(st, "target_date"))
        if st_target is not None and st_target != target_d:
            # Underlying date changed -> reset reminder schedule
            return False
        if _get(st, "dismissed_at") is not None:
            return True
        snoozed_until = _to_date(_get(st, "snoozed_until"))
        if snoozed_until is not None and ref_date < snoozed_until:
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

        # 1. Maturity / expiry reminders (FD, Other, LIC maturity; never stocks/ETFs)
        maturity_date = _to_date(_get(inv, "maturity_date"))
        mat_enabled = (
            (asset_type == "fd" and fd_enabled)
            or (asset_type == "other" and other_enabled)
            or (asset_type == "lic" and lic_enabled)
        )
        if maturity_date is not None and asset_type != "stock_etf" and mat_enabled:
            days_diff = (maturity_date - ref_date).days
            is_archived_overdue = days_diff < -MAX_OVERDUE_REMINDER_DAYS
            if (-MAX_OVERDUE_REMINDER_DAYS <= days_diff <= start_days) or (
                include_overdue_archive and is_archived_overdue
            ):
                alert_type = "expired" if days_diff <= 0 else "expiring_soon"
                if not is_suppressed(inv_id, alert_type, maturity_date):
                    if days_diff <= 0:
                        severity = "critical"
                        color = "red"
                    elif days_diff <= 3:
                        severity = "high"
                        color = "orange"
                    else:
                        severity = "medium"
                        color = "yellow"

                    id_hint = _last4(_get(inv, "fd_number") or _get(inv, "policy_number"))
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
                            "message": _format_maturity_phrase(name, days_diff),
                            "date": maturity_date.isoformat(),
                            "days_delta": days_diff,
                            "is_archived_overdue": is_archived_overdue,
                            "id_last4": id_hint,
                            "suggested_amount": metrics.current_value,
                        }
                    )

        # 2. Insurance / LIC premium due or overdue (within [ref_date - 10, ref_date + start_days])
        if asset_type == "lic" and lic_enabled:
            sched = compute_insurance_schedule(inv, txs, as_of_date=ref_date)
            due_date = _to_date(sched.get("next_premium_due"))

            missed_recent_d: Optional[date] = None
            for h in sched.get("premium_history") or []:
                if h.get("status") == "missed":
                    hd = _to_date(h.get("date"))
                    if hd is not None and (ref_date - hd).days <= MAX_OVERDUE_REMINDER_DAYS:
                        missed_recent_d = hd

            target_due = missed_recent_d or due_date
            if target_due is not None:
                days_until = (target_due - ref_date).days
                is_archived_overdue = days_until < -MAX_OVERDUE_REMINDER_DAYS
                if (-MAX_OVERDUE_REMINDER_DAYS <= days_until <= start_days) or (
                    include_overdue_archive and is_archived_overdue
                ):
                    alert_type = "lic_premium_due"
                    if not is_suppressed(inv_id, alert_type, target_due):
                        if days_until <= 0:
                            severity = "critical"
                            color = "red"
                        elif days_until <= 3:
                            severity = "high"
                            color = "orange"
                        else:
                            severity = "medium"
                            color = "yellow"

                        est_amount = None
                        if metrics.premium_due_months and str(target_due.month) in metrics.premium_due_months:
                            est_amount = metrics.premium_due_months[str(target_due.month)]
                        if est_amount is None:
                            est_amount = _get(inv, "premium_amount")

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
                                "message": _format_due_phrase(f"{name} premium", days_until),
                                "date": target_due.isoformat(),
                                "days_delta": days_until,
                                "is_archived_overdue": is_archived_overdue,
                                "id_last4": _last4(_get(inv, "policy_number")),
                                "suggested_amount": round(float(est_amount), 2)
                                if est_amount is not None
                                else None,
                            }
                        )

        # 3. SIP end date reminders (Mutual Funds)
        if asset_type == "mutual_fund" and sip_enabled and _get(inv, "sip_status") == "active":
            sip_end = _to_date(_get(inv, "sip_end_date"))
            if sip_end is not None:
                days_diff = (sip_end - ref_date).days
                is_archived_overdue = days_diff < -MAX_OVERDUE_REMINDER_DAYS
                if (-MAX_OVERDUE_REMINDER_DAYS <= days_diff <= start_days) or (
                    include_overdue_archive and is_archived_overdue
                ):
                    alert_type = "sip_ending"
                    if not is_suppressed(inv_id, alert_type, sip_end):
                        severity = "critical" if days_diff <= 0 else "high" if days_diff <= 3 else "medium"
                        color = "red" if days_diff <= 0 else "orange" if days_diff <= 3 else "yellow"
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
                                "message": _format_due_phrase(f"{name} SIP ends", days_diff, past_verb="ended"),
                                "date": sip_end.isoformat(),
                                "days_delta": days_diff,
                                "is_archived_overdue": is_archived_overdue,
                                "id_last4": _last4(_get(inv, "folio_number")),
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
