from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..alerts import ALERT_TYPE_LABELS, compute_alerts
from ..store import get_store

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class SnoozeRequest(BaseModel):
    days: int = Field(default=7, ge=1, le=365)


@router.get("")
def list_alerts(store=Depends(get_store)):
    investments = store.list_investments()
    states = store.list_alert_states()
    alerts = compute_alerts(investments, states)
    return {
        "count": len(alerts),
        "alerts": alerts,
    }


def _validate_alert_target(investment_id: int, alert_type: str, store):
    if alert_type not in ALERT_TYPE_LABELS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid alert_type '{alert_type}'.",
        )
    inv = store.get_investment(investment_id)
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investment not found.",
        )


@router.post("/{investment_id}/{alert_type}/dismiss")
def dismiss_alert(
    investment_id: int, alert_type: str, store=Depends(get_store)
):
    _validate_alert_target(investment_id, alert_type, store)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    store.upsert_alert_state(investment_id, alert_type, dismissed_at=now, snoozed_until=None)
    return {"status": "dismissed", "investment_id": investment_id, "alert_type": alert_type}


@router.post("/{investment_id}/{alert_type}/snooze")
def snooze_alert(
    investment_id: int,
    alert_type: str,
    payload: SnoozeRequest = SnoozeRequest(),
    store=Depends(get_store),
):
    _validate_alert_target(investment_id, alert_type, store)
    snooze_until = date.today() + timedelta(days=payload.days)
    store.upsert_alert_state(
        investment_id, alert_type, dismissed_at=None, snoozed_until=snooze_until
    )
    return {
        "status": "snoozed",
        "investment_id": investment_id,
        "alert_type": alert_type,
        "snoozed_until": snooze_until.isoformat(),
    }
