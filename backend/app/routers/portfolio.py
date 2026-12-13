import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status

from ..calculations import calculate_portfolio_summary
from ..schemas import AssetType
from ..security import get_active_profile
from ..store import get_store

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/summary")
def get_portfolio_summary(
    asset_type: Optional[AssetType] = None,
    search: Optional[str] = None,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    investments = store.list_investments(
        asset_type=asset_type, search=search, profile_id=profile.id
    )
    summary = calculate_portfolio_summary(investments)
    notices = store.list_active_notices()
    summary["migration_notices"] = [
        {
            "id": n.id,
            "notice_type": n.notice_type,
            "title": n.title,
            "message": n.message,
            "items": json.loads(n.details_json) if n.details_json else [],
        }
        for n in notices
    ]
    return summary


@router.post("/notices/{notice_id}/ack")
def acknowledge_notice(notice_id: int, store=Depends(get_store)):
    if not store.dismiss_notice(notice_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notice not found.")
    return {"status": "ok"}
