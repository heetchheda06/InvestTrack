from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from ..calculations import calculate_portfolio_summary
from ..models import MAX_FAMILY_PROFILES
from ..security import (
    COOKIE_SAMESITE,
    COOKIE_SECURE,
    LOCKOUT_MINUTES,
    MAX_FAILED_ATTEMPTS,
    PROFILE_UNLOCK_COOKIE_NAME,
    SESSION_MINUTES,
    create_profile_unlocks_token,
    get_current_user,
    get_unlocked_profile_ids,
    hash_secret,
    parse_device_info,
    send_security_alert_email,
    validate_pin,
    verify_secret,
    verify_totp_code,
)
from ..store import get_store

router = APIRouter(prefix="/api/profiles", tags=["profiles"])

RelationshipType = Literal[
    "Self",
    "Spouse",
    "Father",
    "Mother",
    "Son",
    "Daughter",
    "Brother",
    "Sister",
    "Other",
]


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ProfileCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    relationship: RelationshipType = "Other"
    avatar: Optional[str] = None
    dob: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=1000)
    pin: Optional[str] = None

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Profile name cannot be blank.")
        return s

    @field_validator("pin")
    @classmethod
    def check_pin(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        validate_pin(v)
        return v


class ProfileUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    relationship: Optional[RelationshipType] = None
    avatar: Optional[str] = None
    dob: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=1000)
    pin: Optional[str] = None
    remove_pin: bool = False

    @field_validator("name")
    @classmethod
    def check_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip()
        if not s:
            raise ValueError("Profile name cannot be blank.")
        return s

    @field_validator("pin")
    @classmethod
    def check_pin(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        validate_pin(v)
        return v


class UnlockProfileRequest(BaseModel):
    pin: str = Field(..., min_length=4, max_length=6)


class ResetProfilePinRequest(BaseModel):
    account_password: str = Field(..., min_length=1)
    new_pin: Optional[str] = None
    remove_pin: bool = False

    @field_validator("new_pin")
    @classmethod
    def check_pin(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        validate_pin(v)
        return v


class DeleteProfileRequest(BaseModel):
    confirm_name: str = Field(..., min_length=1)
    password: Optional[str] = None
    totp_code: Optional[str] = None


def _serialize_profile(prof, unlocked_ids: set[int], store) -> dict:
    has_pin = bool(getattr(prof, "pin_hash", None))
    is_locked = has_pin and (prof.id not in unlocked_ids)
    total_val = None
    total_inv = None
    inv_count = None
    if not is_locked:
        invs = store.list_investments(profile_id=prof.id)
        summary = calculate_portfolio_summary(invs)["summary"]
        total_val = summary["current_value"]
        total_inv = summary["total_invested"]
        inv_count = summary["investment_count"]

    return {
        "id": prof.id,
        "name": prof.name,
        "relationship": prof.relationship,
        "avatar": prof.avatar or json.dumps({"color": "#6366f1", "emoji": "👤"}),
        "dob": prof.dob.isoformat() if prof.dob else None,
        "notes": prof.notes,
        "is_default": bool(prof.is_default),
        "has_pin": has_pin,
        "is_locked": is_locked,
        "current_value": total_val,
        "total_invested": total_inv,
        "investment_count": inv_count,
        "created_at": prof.created_at.isoformat() if prof.created_at else None,
    }


@router.get("")
def list_profiles(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    profiles = store.list_profiles(user.id)
    unlocked = get_unlocked_profile_ids(request, user.id)
    non_default = sum(1 for p in profiles if not p.is_default)
    return {
        "profiles": [_serialize_profile(p, unlocked, store) for p in profiles],
        "non_default_count": non_default,
        "max_family_profiles": MAX_FAMILY_PROFILES,
        "rule_description": f"Your Self profile + up to {MAX_FAMILY_PROFILES} family member profiles.",
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_profile(
    payload: ProfileCreateRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    if store.count_non_default_profiles(user.id) >= MAX_FAMILY_PROFILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You've reached the limit of {MAX_FAMILY_PROFILES} family profiles.",
        )
    data = {
        "name": payload.name,
        "relationship": payload.relationship,
        "avatar": payload.avatar or json.dumps({"color": "#14b8a6", "emoji": "🙂"}),
        "dob": payload.dob,
        "notes": payload.notes,
        "pin_hash": hash_secret(payload.pin) if payload.pin else None,
        "is_default": False,
    }
    try:
        prof = store.create_profile(user.id, data)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    store.add_audit_log(
        user.id,
        "profile_created",
        target_id=str(prof.id),
        details=f"Created profile '{prof.name}' ({prof.relationship})",
    )
    unlocked = get_unlocked_profile_ids(request, user.id)
    return _serialize_profile(prof, unlocked, store)


@router.patch("/{profile_id}")
def update_profile(
    profile_id: int,
    payload: ProfileUpdateRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    prof = store.get_profile(profile_id, owner_user_id=user.id)
    if not prof:
        raise HTTPException(status_code=404, detail="Profile not found.")

    updates: dict = {}
    if payload.name is not None:
        updates["name"] = payload.name
    if payload.relationship is not None:
        updates["relationship"] = payload.relationship
    if payload.avatar is not None:
        updates["avatar"] = payload.avatar
    if payload.dob is not None:
        updates["dob"] = payload.dob
    if payload.notes is not None:
        updates["notes"] = payload.notes
    if payload.remove_pin:
        updates["pin_hash"] = None
    elif payload.pin is not None:
        updates["pin_hash"] = hash_secret(payload.pin)

    updated = store.update_profile(profile_id, user.id, updates)
    unlocked = get_unlocked_profile_ids(request, user.id)
    return _serialize_profile(updated, unlocked, store)


@router.delete("/{profile_id}")
def delete_profile(
    profile_id: int,
    request: Request,
    payload: DeleteProfileRequest = Body(...),
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    prof = store.get_profile(profile_id, owner_user_id=user.id)
    if not prof:
        raise HTTPException(status_code=404, detail="Profile not found.")
    if prof.is_default:
        raise HTTPException(
            status_code=400,
            detail="Cannot delete the primary Self profile.",
        )
    if payload.confirm_name.strip().lower() != prof.name.strip().lower():
        raise HTTPException(
            status_code=400,
            detail="Profile name confirmation does not match.",
        )
    if payload.password is not None:
        if not user.password_hash or not verify_secret(payload.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Account password is incorrect.")
    if getattr(user, "totp_enabled", False):
        if not payload.totp_code or not verify_totp_code(getattr(user, "totp_secret_enc", None), payload.totp_code):
            raise HTTPException(status_code=401, detail="Valid 2FA code is required to delete a profile.")

    prof_name = prof.name
    store.delete_profile(profile_id, user.id)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(
        user.id,
        "profile_deleted",
        target_id=str(profile_id),
        details=f"Deleted profile '{prof_name}'",
        device_info=dev,
        result="success",
    )
    send_security_alert_email(
        user.email,
        "Family Profile Deleted",
        f"The family profile '{prof_name}' and its investment records were permanently deleted.",
        device_info=dev,
    )
    return {"status": "deleted", "id": profile_id}


@router.post("/{profile_id}/unlock")
def unlock_profile(
    profile_id: int,
    payload: UnlockProfileRequest,
    request: Request,
    response: Response,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    prof = store.get_profile(profile_id, owner_user_id=user.id)
    if not prof:
        raise HTTPException(status_code=404, detail="Profile not found.")
    if not prof.pin_hash:
        return {"status": "unlocked", "profile_id": profile_id}

    step_key = f"profile_pin_{profile_id}"
    ident = f"user_{user.id}"
    attempt = store.get_auth_attempt(step_key, ident)
    now = _utc_now_naive()
    if attempt and attempt.locked_until and attempt.locked_until > now:
        remaining = int((attempt.locked_until - now).total_seconds())
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed PIN attempts. Try again in {max(1, remaining // 60)} minute(s).",
        )

    if not verify_secret(payload.pin, prof.pin_hash):
        count = (attempt.failed_count + 1) if attempt else 1
        if attempt and attempt.locked_until and attempt.locked_until <= now:
            count = 1
        locked_until = now + timedelta(minutes=LOCKOUT_MINUTES) if count >= MAX_FAILED_ATTEMPTS else None
        store.save_auth_attempt(step_key, ident, count, locked_until, now)
        store.add_audit_log(
            user.id,
            "profile_unlock_failed",
            target_id=str(profile_id),
            details=f"Failed PIN attempt #{count} for '{prof.name}'",
        )
        if locked_until:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed attempts. Locked for {LOCKOUT_MINUTES} minutes.",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Incorrect profile PIN ({MAX_FAILED_ATTEMPTS - count} attempt(s) remaining).",
        )

    store.save_auth_attempt(step_key, ident, 0, None, None)
    unlocked = get_unlocked_profile_ids(request, user.id)
    unlocked.add(profile_id)
    token = create_profile_unlocks_token(user.id, unlocked)
    response.set_cookie(
        key=PROFILE_UNLOCK_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=SESSION_MINUTES * 60,
        path="/",
    )
    return {"status": "unlocked", "profile_id": profile_id}


@router.post("/lock-all")
def lock_all_profiles(response: Response, _user=Depends(get_current_user)):
    response.delete_cookie(
        PROFILE_UNLOCK_COOKIE_NAME, path="/", secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE
    )
    return {"status": "locked"}


@router.post("/{profile_id}/reset-pin")
def reset_profile_pin(
    profile_id: int,
    payload: ResetProfilePinRequest,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    prof = store.get_profile(profile_id, owner_user_id=user.id)
    if not prof:
        raise HTTPException(status_code=404, detail="Profile not found.")
    if not user.password_hash or not verify_secret(payload.account_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account password is incorrect.",
        )

    if payload.remove_pin:
        new_hash = None
    elif payload.new_pin:
        new_hash = hash_secret(payload.new_pin)
    else:
        raise HTTPException(status_code=400, detail="Provide new_pin or remove_pin=true.")

    store.update_profile(profile_id, user.id, {"pin_hash": new_hash})
    store.save_auth_attempt(f"profile_pin_{profile_id}", f"user_{user.id}", 0, None, None)
    store.add_audit_log(
        user.id,
        "profile_pin_reset",
        target_id=str(profile_id),
        details=f"Owner reset PIN for '{prof.name}'",
    )
    return {"status": "ok"}
