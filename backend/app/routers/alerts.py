from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from ..alerts import ALERT_TYPE_LABELS, compute_alerts
from ..database import get_db
from ..models import AlertState, Investment

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class SnoozeRequest(BaseModel):
    days: int = Field(default=7, ge=1, le=365)


@router.get("")
def list_alerts(db: Session = Depends(get_db)):
    investments = (
        db.query(Investment).options(selectinload(Investment.transactions)).all()
    )
    states = db.query(AlertState).all()
    alerts = compute_alerts(investments, states)
    return {
        "count": len(alerts),
        "alerts": alerts,
    }


def _validate_alert_target(investment_id: int, alert_type: str, db: Session):
    if alert_type not in ALERT_TYPE_LABELS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid alert_type '{alert_type}'.",
        )
    inv = db.query(Investment).filter(Investment.id == investment_id).first()
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investment not found.",
        )


@router.post("/{investment_id}/{alert_type}/dismiss")
def dismiss_alert(
    investment_id: int, alert_type: str, db: Session = Depends(get_db)
):
    _validate_alert_target(investment_id, alert_type, db)
    state = (
        db.query(AlertState)
        .filter(
            AlertState.investment_id == investment_id,
            AlertState.alert_type == alert_type,
        )
        .first()
    )
    now = datetime.now(timezone.utc)
    if state is None:
        state = AlertState(
            investment_id=investment_id,
            alert_type=alert_type,
            dismissed_at=now,
        )
        db.add(state)
    else:
        state.dismissed_at = now
    db.commit()
    return {"status": "dismissed", "investment_id": investment_id, "alert_type": alert_type}


@router.post("/{investment_id}/{alert_type}/snooze")
def snooze_alert(
    investment_id: int,
    alert_type: str,
    payload: SnoozeRequest = SnoozeRequest(),
    db: Session = Depends(get_db),
):
    _validate_alert_target(investment_id, alert_type, db)
    state = (
        db.query(AlertState)
        .filter(
            AlertState.investment_id == investment_id,
            AlertState.alert_type == alert_type,
        )
        .first()
    )
    snooze_until = date.today() + timedelta(days=payload.days)
    if state is None:
        state = AlertState(
            investment_id=investment_id,
            alert_type=alert_type,
            snoozed_until=snooze_until,
        )
        db.add(state)
    else:
        state.dismissed_at = None
        state.snoozed_until = snooze_until
    db.commit()
    return {
        "status": "snoozed",
        "investment_id": investment_id,
        "alert_type": alert_type,
        "snoozed_until": snooze_until.isoformat(),
    }
