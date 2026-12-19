from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..alerts import ALERT_TYPE_LABELS, compute_alerts
from ..cache import response_cache
from ..calculations import today_ist
from ..security import get_active_profile, get_current_user, send_security_alert_email
from ..store import get_store

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class SnoozeRequest(BaseModel):
    days: int = Field(default=2, ge=1, le=365)
    target_date: Optional[date] = None


class DismissRequest(BaseModel):
    mode: Literal["later", "forever"] = "later"
    target_date: Optional[date] = None


class ReminderSettingsUpdate(BaseModel):
    reminder_start_days: Literal[3, 5, 7, 10, 15, 30] = 10
    reminder_repeat_days: Literal[1, 2, 3, 5] = 2
    reminder_lic_enabled: bool = True
    reminder_fd_enabled: bool = True
    reminder_other_enabled: bool = True
    reminder_sip_enabled: bool = True
    reminder_email_enabled: bool = False
    reminder_email_time: str = Field(default="09:00", pattern=r"^\d{2}:\d{2}$")


def send_due_reminder_email_if_needed(
    user,
    alerts: list[dict],
    store,
    as_of_date: Optional[date] = None,
) -> bool:
    """Send at most 1 combined reminder email per day with plain wording and no amounts."""
    if not getattr(user, "reminder_email_enabled", False):
        return False
    ref_date = as_of_date or today_ist()
    if getattr(user, "reminder_last_email_date", None) == ref_date:
        return False
    visible = [a for a in alerts if not a.get("is_archived_overdue")]
    if not visible:
        return False

    lines = []
    for a in visible[:15]:
        hint = f" ({a['id_last4']})" if a.get("id_last4") else ""
        lines.append(f"• {a['message']}{hint} — Date: {a['date']}")
    body = (
        f"Hi {getattr(user, 'name', 'there')},\n\n"
        "Here are your upcoming InvestTrack reminders:\n\n"
        + "\n".join(lines)
        + "\n\nOpen InvestTrack to review or mark them done.\n"
    )
    sent = send_security_alert_email(
        getattr(user, "email", ""),
        f"InvestTrack: {len(visible)} reminder{'s' if len(visible) != 1 else ''} for today",
        body,
    )
    if sent:
        store.update_user_fields(user.id, {"reminder_last_email_date": ref_date})
    return bool(sent)


@router.get("/settings")
def get_reminder_settings(user=Depends(get_current_user)):
    return {
        "reminder_start_days": int(getattr(user, "reminder_start_days", 10) or 10),
        "reminder_repeat_days": int(getattr(user, "reminder_repeat_days", 2) or 2),
        "reminder_lic_enabled": bool(getattr(user, "reminder_lic_enabled", True)),
        "reminder_fd_enabled": bool(getattr(user, "reminder_fd_enabled", True)),
        "reminder_other_enabled": bool(getattr(user, "reminder_other_enabled", True)),
        "reminder_sip_enabled": bool(getattr(user, "reminder_sip_enabled", True)),
        "reminder_email_enabled": bool(getattr(user, "reminder_email_enabled", False)),
        "reminder_email_time": getattr(user, "reminder_email_time", "09:00") or "09:00",
    }


@router.put("/settings")
def update_reminder_settings(
    payload: ReminderSettingsUpdate,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    updates = payload.model_dump()
    store.update_user_fields(user.id, updates)
    response_cache.invalidate_user(user.id)
    return updates


@router.get("")
def list_alerts(
    include_overdue: bool = False,
    user=Depends(get_current_user),
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    investments = store.list_investments(profile_id=profile.id)
    states = store.list_alert_states(profile_id=profile.id)
    alerts = compute_alerts(
        investments,
        states,
        settings=user,
        include_overdue_archive=include_overdue,
    )
    return {
        "count": len([a for a in alerts if not a.get("is_archived_overdue")]),
        "alerts": alerts,
    }


def _validate_alert_target(investment_id: int, alert_type: str, store, profile_id: int):
    if alert_type not in ALERT_TYPE_LABELS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid alert_type '{alert_type}'.",
        )
    inv = store.get_investment(investment_id, profile_id=profile_id)
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investment not found.",
        )


@router.post("/{investment_id}/{alert_type}/dismiss")
def dismiss_alert(
    investment_id: int,
    alert_type: str,
    payload: DismissRequest = Body(default=DismissRequest()),
    user=Depends(get_current_user),
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    _validate_alert_target(investment_id, alert_type, store, profile.id)
    ref_date = today_ist()
    if payload.mode == "forever":
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        store.upsert_alert_state(
            investment_id,
            alert_type,
            dismissed_at=now,
            snoozed_until=None,
            profile_id=profile.id,
            target_date=payload.target_date,
        )
        response_cache.invalidate_profile(profile.id)
        return {"status": "dismissed", "investment_id": investment_id, "alert_type": alert_type}

    repeat_days = int(getattr(user, "reminder_repeat_days", 2) or 2)
    next_date = ref_date + timedelta(days=repeat_days)
    store.upsert_alert_state(
        investment_id,
        alert_type,
        dismissed_at=None,
        snoozed_until=next_date,
        profile_id=profile.id,
        target_date=payload.target_date,
    )
    response_cache.invalidate_profile(profile.id)
    return {
        "status": "snoozed",
        "investment_id": investment_id,
        "alert_type": alert_type,
        "snoozed_until": next_date.isoformat(),
    }


@router.post("/{investment_id}/{alert_type}/snooze")
def snooze_alert(
    investment_id: int,
    alert_type: str,
    payload: SnoozeRequest = Body(default=SnoozeRequest()),
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    _validate_alert_target(investment_id, alert_type, store, profile.id)
    snooze_until = today_ist() + timedelta(days=payload.days)
    store.upsert_alert_state(
        investment_id,
        alert_type,
        dismissed_at=None,
        snoozed_until=snooze_until,
        profile_id=profile.id,
        target_date=payload.target_date,
    )
    response_cache.invalidate_profile(profile.id)
    return {
        "status": "snoozed",
        "investment_id": investment_id,
        "alert_type": alert_type,
        "snoozed_until": snooze_until.isoformat(),
    }


@router.post("/{investment_id}/{alert_type}/enable")
def enable_alert(
    investment_id: int,
    alert_type: str,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    _validate_alert_target(investment_id, alert_type, store, profile.id)
    store.clear_alert_state(investment_id, alert_type=alert_type, profile_id=profile.id)
    response_cache.invalidate_profile(profile.id)
    return {"status": "enabled", "investment_id": investment_id, "alert_type": alert_type}
