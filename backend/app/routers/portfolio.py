import calendar
import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..calculations import calculate_portfolio_summary, compute_insurance_schedule
from ..schemas import AssetType
from ..security import get_active_profile, get_current_user, get_unlocked_profile_ids
from ..store import get_store

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/summary")
def get_portfolio_summary(
    asset_type: Optional[AssetType] = None,
    search: Optional[str] = None,
    user=Depends(get_current_user),
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    investments = store.list_investments(
        asset_type=asset_type, search=search, profile_id=profile.id
    )
    include_ins = bool(getattr(user, "include_insurance_in_invested", False))
    summary = calculate_portfolio_summary(investments, include_insurance_in_invested=include_ins)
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


@router.get("/premium-calendar")
def get_premium_calendar(
    request: Request,
    scope: Literal["profile", "family"] = "profile",
    profile=Depends(get_active_profile),
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    if scope == "family":
        unlocked = get_unlocked_profile_ids(request, user.id)
        target_profiles = [
            p
            for p in store.list_profiles(user.id)
            if not getattr(p, "pin_hash", None) or p.id in unlocked
        ]
    else:
        target_profiles = [profile]

    months = [
        {
            "month": m,
            "label": calendar.month_abbr[m],
            "total": 0.0,
            "policies": [],
        }
        for m in range(1, 13)
    ]
    yearly_total = 0.0
    policy_count = 0

    for p in target_profiles:
        invs = store.list_investments(asset_type="lic", profile_id=p.id)
        for inv in invs:
            if getattr(inv, "status", "active") == "closed":
                continue
            policy_count += 1
            sched = compute_insurance_schedule(inv, getattr(inv, "transactions", []) or [])
            due_map = sched["due_months"] or {}
            for m_str, amt in due_map.items():
                m_idx = int(m_str) - 1
                val = round(float(amt or 0.0), 2)
                months[m_idx]["total"] = round(months[m_idx]["total"] + val, 2)
                months[m_idx]["policies"].append(
                    {
                        "id": inv.id,
                        "name": inv.name,
                        "member": p.name,
                        "amount": val,
                        "due_day": sched["due_day"],
                    }
                )
                yearly_total = round(yearly_total + val, 2)

    return {
        "scope": scope,
        "policy_count": policy_count,
        "yearly_total": yearly_total,
        "months": months,
    }
