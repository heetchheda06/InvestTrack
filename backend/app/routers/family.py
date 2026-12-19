from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Request

from ..alerts import compute_alerts
from ..calculations import calculate_portfolio_summary
from ..security import get_current_user, get_unlocked_profile_ids
from ..store import get_store

router = APIRouter(prefix="/api/family", tags=["family"])


@router.get("/overview")
def get_family_overview(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    profiles = store.list_profiles(user.id)
    unlocked_ids = get_unlocked_profile_ids(request, user.id)

    all_unlocked_invs: list[Any] = []
    all_unlocked_alerts: list[dict[str, Any]] = []
    members: list[dict[str, Any]] = []
    member_breakdown: list[dict[str, Any]] = []

    for prof in profiles:
        has_pin = bool(getattr(prof, "pin_hash", None))
        is_locked = has_pin and (prof.id not in unlocked_ids)

        if is_locked:
            members.append(
                {
                    "id": prof.id,
                    "name": prof.name,
                    "relationship": prof.relationship,
                    "avatar": prof.avatar or json.dumps({"color": "#10b981", "emoji": "👤"}),
                    "is_default": bool(prof.is_default),
                    "has_pin": True,
                    "is_locked": True,
                    "investment_count": 0,
                    "total_invested": None,
                    "current_value": None,
                    "total_pnl": None,
                    "return_pct": None,
                    "xirr": None,
                }
            )
            continue

        invs = store.list_investments(profile_id=prof.id)
        all_unlocked_invs.extend(invs)
        include_ins = bool(getattr(user, "include_insurance_in_invested", False))
        prof_summary = calculate_portfolio_summary(
            invs, include_insurance_in_invested=include_ins
        )["summary"]

        alert_states = store.list_alert_states(profile_id=prof.id)
        prof_alerts = compute_alerts(invs, alert_states, settings=user)
        for al in prof_alerts:
            al_copy = dict(al)
            al_copy["profile_id"] = prof.id
            al_copy["profile_name"] = prof.name
            all_unlocked_alerts.append(al_copy)

        members.append(
            {
                "id": prof.id,
                "name": prof.name,
                "relationship": prof.relationship,
                "avatar": prof.avatar or json.dumps({"color": "#10b981", "emoji": "👤"}),
                "is_default": bool(prof.is_default),
                "has_pin": has_pin,
                "is_locked": False,
                "investment_count": prof_summary["investment_count"],
                "total_invested": prof_summary["total_invested"],
                "current_value": prof_summary["current_value"],
                "total_pnl": prof_summary["total_pnl"],
                "return_pct": prof_summary["return_pct"],
                "xirr": prof_summary["xirr"],
            }
        )
        member_breakdown.append(
            {
                "profile_id": prof.id,
                "name": prof.name,
                "relationship": prof.relationship,
                "current_value": prof_summary["current_value"],
                "total_invested": prof_summary["total_invested"],
                "total_pnl": prof_summary["total_pnl"],
            }
        )

    include_ins = bool(getattr(user, "include_insurance_in_invested", False))
    combined = calculate_portfolio_summary(
        all_unlocked_invs, include_insurance_in_invested=include_ins
    )
    total_val = combined["summary"]["current_value"]
    for mb in member_breakdown:
        mb["percentage"] = (
            round((mb["current_value"] / total_val) * 100.0, 2) if total_val > 0 else 0.0
        )

    return {
        "summary": combined["summary"],
        "allocation": combined["allocation"],
        "alerts": combined["alerts"],
        "computed_alerts": all_unlocked_alerts,
        "members": members,
        "member_breakdown": member_breakdown,
    }
