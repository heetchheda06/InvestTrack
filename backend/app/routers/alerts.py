from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..alerts import ALERT_TYPE_LABELS, compute_alerts
from ..security import get_active_profile
from ..store import get_store

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class SnoozeRequest(BaseModel):
    days: int = Field(default=7, ge=1, le=365)


@router.get("")
def list_alerts(profile=Depends(get_active_profile), store=Depends(get_store)):
    investments = store.list_investments(profile_id=profile.id)
    states = store.list_alert_states(profile_id=profile.id)
    alerts = compute_alerts(investments, states)
    return {
        "count": len(alerts),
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
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    _validate_alert_target(investment_id, alert_type, store, profile.id)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    store.upsert_alert_state(
        investment_id, alert_type, dismissed_at=now, snoozed_until=None, profile_id=profile.id
    )
    return {"status": "dismissed", "investment_id": investment_id, "alert_type": alert_type}


@router.post("/{investment_id}/{alert_type}/snooze")
def snooze_alert(
    investment_id: int,
    alert_type: str,
    payload: SnoozeRequest = SnoozeRequest(),
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    _validate_alert_target(investment_id, alert_type, store, profile.id)
    snooze_until = date.today() + timedelta(days=payload.days)
    store.upsert_alert_state(
        investment_id,
        alert_type,
        dismissed_at=None,
        snoozed_until=snooze_until,
        profile_id=profile.id,
    )
    return {
        "status": "snoozed",
        "investment_id": investment_id,
        "alert_type": alert_type,
        "snoozed_until": snooze_until.isoformat(),
    }
