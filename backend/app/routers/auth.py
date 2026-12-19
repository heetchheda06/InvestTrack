import json
import logging
import os
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator

from ..security import (
    COOKIE_SAMESITE,
    COOKIE_SECURE,
    CSRF_COOKIE_NAME,
    DEVICE_COOKIE_DAYS,
    DEVICE_COOKIE_NAME,
    LOCKOUT_MINUTES,
    MAX_FAILED_ATTEMPTS,
    OTP_EXPIRY_MINUTES,
    PROFILE_UNLOCK_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    REFRESH_DAYS,
    SESSION_COOKIE_NAME,
    SESSION_MINUTES,
    build_totp_uri_and_qr,
    create_refresh_jwt,
    create_revoke_all_email_token,
    create_session_token,
    create_step_token,
    decode_refresh_jwt,
    decode_revoke_all_email_token,
    decode_session_token,
    decode_step_token,
    format_ist_datetime,
    generate_otp,
    generate_recovery_codes,
    generate_totp_secret,
    get_current_user,
    hash_secret,
    hash_token,
    mask_email,
    mask_ip,
    mask_username,
    parse_device_info,
    send_otp_email,
    send_security_alert_email,
    validate_bot_filters,
    validate_pin,
    validate_strong_password,
    verify_csrf,
    verify_firebase_id_token,
    verify_secret,
    verify_totp_code,
    verify_turnstile_token,
)
from ..store import get_store

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger("investtrack.auth")


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _client_key(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip
    return request.client.host if request.client else "local"


def _check_lockout(store, step: str, identifier: str) -> None:
    attempt = store.get_auth_attempt(step, identifier)
    if not attempt or not attempt.locked_until:
        return
    now = _utc_now_naive()
    if attempt.locked_until > now:
        remaining = int((attempt.locked_until - now).total_seconds()) + 1
        mins, secs = divmod(remaining, 60)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Locked for {mins}m {secs}s.",
            headers={"Retry-After": str(remaining)},
        )
    store.save_auth_attempt(step, identifier, 0, None, None)


def _record_failure(store, step: str, identifier: str, user=None, request: Optional[Request] = None) -> None:
    now = _utc_now_naive()
    attempt = store.get_auth_attempt(step, identifier)
    failed_count = (attempt.failed_count + 1) if attempt else 1
    locked_until = (
        now + timedelta(minutes=LOCKOUT_MINUTES)
        if failed_count >= MAX_FAILED_ATTEMPTS
        else None
    )
    if locked_until:
        logger.warning("Auth lockout triggered: step=%s identifier=%s", step, identifier)
        if user is not None:
            dev = parse_device_info(request.headers.get("user-agent")) if request else None
            store.add_audit_log(
                user.id,
                "account_lockout",
                details=f"Lockout triggered on {step}",
                device_info=dev,
                result="locked",
            )
            send_security_alert_email(
                user.email,
                "Account Temporarily Locked",
                f"Too many failed authentication attempts on {step}. Locked for {LOCKOUT_MINUTES} minutes.",
                device_info=dev,
            )
    else:
        logger.warning(
            "Auth failure: step=%s identifier=%s count=%d",
            step,
            identifier,
            failed_count,
        )
    store.save_auth_attempt(step, identifier, failed_count, locked_until, now)
    # Progressive delay to slow automated brute-force attempts
    if os.getenv("INVESTTRACK_DISABLE_AUTH_DELAY", "false").lower() != "true":
        time.sleep(min(failed_count * 0.15, 0.75))


def _clear_failures(store, step: str, identifier: str) -> None:
    attempt = store.get_auth_attempt(step, identifier)
    if attempt and (attempt.failed_count > 0 or attempt.locked_until is not None):
        store.save_auth_attempt(step, identifier, 0, None, None)


def _issue_session_cookies(
    response: Response,
    user_id: int,
    store=None,
    request: Optional[Request] = None,
    user=None,
) -> str:
    session_id = None
    if store is not None:
        session_id = secrets.token_urlsafe(24)
        family_id = secrets.token_urlsafe(18)
        raw_secret = secrets.token_urlsafe(32)
        device_info = parse_device_info(request.headers.get("user-agent") if request else None)
        ip_m = mask_ip(_client_key(request)) if request else "unknown"
        now = _utc_now_naive()

        raw_device_id = request.cookies.get(DEVICE_COOKIE_NAME) if request else None
        if not raw_device_id:
            raw_device_id = secrets.token_urlsafe(32)
        response.set_cookie(
            key=DEVICE_COOKIE_NAME,
            value=raw_device_id,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite=COOKIE_SAMESITE,
            max_age=DEVICE_COOKIE_DAYS * 86400,
            path="/",
        )
        dev_rec, is_new_device, similar_exists = store.upsert_device_on_login(
            user_id=user_id,
            device_id_hash=hash_token(raw_device_id),
            label=device_info,
            approx_location=None,
            now=now,
        )

        expires_at = now + timedelta(days=REFRESH_DAYS)
        store.create_session(
            session_id=session_id,
            family_id=family_id,
            user_id=user_id,
            refresh_token_hash=hash_token(raw_secret),
            device_info=device_info,
            ip_masked=ip_m,
            expires_at=expires_at,
            device_id=dev_rec.id,
        )
        refresh_jwt = create_refresh_jwt(user_id, session_id, family_id, raw_secret)
        response.set_cookie(
            key=REFRESH_COOKIE_NAME,
            value=refresh_jwt,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite=COOKIE_SAMESITE,
            max_age=REFRESH_DAYS * 86400,
            path="/api/auth",
        )
        store.add_audit_log(
            user_id,
            "login_success",
            details="Signed in",
            device_info=device_info,
            result="success",
        )
        if is_new_device and user is not None:
            revoke_token = create_revoke_all_email_token(user.id)
            backend_base = os.getenv("BACKEND_PUBLIC_URL", "").strip().rstrip("/")
            if not backend_base and request is not None:
                backend_base = str(request.base_url).rstrip("/")
            revoke_line = (
                f"This wasn't me — sign out everywhere immediately: {backend_base}/api/auth/sessions/revoke-all-from-email?token={revoke_token}"
                if backend_base
                else "This wasn't me? Open InvestTrack, go to Settings -> Security, click 'Sign out everywhere', and change your password and PIN right away."
            )
            similar_line = (
                "\nIf this was you (for example, in a different browser, private window, or after clearing cookies), you can ignore this email.\n"
                if similar_exists
                else "\n"
            )
            details = (
                "A new browser or device just signed in to your InvestTrack account."
                f"{similar_line}"
                f"{revoke_line}"
            )
            send_security_alert_email(
                user.email,
                "New device signed in",
                details,
                device_info=device_info,
                user_id=user.id,
            )

    session_jwt = create_session_token(user_id, session_id=session_id)
    csrf_token = secrets.token_urlsafe(32)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_jwt,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=SESSION_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=REFRESH_DAYS * 86400,
        path="/",
    )
    return csrf_token


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE_NAME, path="/", secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE
    )
    response.delete_cookie(
        REFRESH_COOKIE_NAME, path="/api/auth", secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE
    )
    response.delete_cookie(
        CSRF_COOKIE_NAME, path="/", secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE
    )
    response.delete_cookie(
        PROFILE_UNLOCK_COOKIE_NAME, path="/", secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE
    )


def _verify_and_consume_otp_or_recovery(
    store, user, code: str, purpose: Optional[str] = None
) -> bool:
    now = _utc_now_naive()
    cleaned = code.strip()

    for otp_row in store.list_active_otps(user.id, now, purpose=purpose):
        if verify_secret(cleaned, otp_row.code_hash):
            store.mark_otp_used(otp_row.id, now)
            return True

    # 6-digit numeric OTPs cannot be 8-char alphanumeric recovery codes; skip expensive Argon2 checks
    if cleaned.isdigit() and len(cleaned) <= 6:
        return False

    norm_code = cleaned.upper()
    for rec in store.list_unused_recovery_codes(user.id):
        if verify_secret(norm_code, rec.code_hash):
            store.mark_recovery_code_used(rec.id, now)
            return True

    return False


def _wrong_otp_response(store, key: str, user, request: Request, purpose: str) -> JSONResponse:
    _record_failure(store, "otp", key, user=user, request=request)
    content: dict[str, object] = {
        "code": "INVALID_OTP",
        "detail": "That code is incorrect or has expired. Check the code or request a new one.",
    }
    if user is not None:
        acct_key = f"user:{user.id}"
        attempt = store.get_auth_attempt("otp_acct", acct_key)
        count = (attempt.failed_count + 1) if attempt else 1
        store.save_auth_attempt("otp_acct", acct_key, count, None, _utc_now_naive())
        if count >= MAX_FAILED_ATTEMPTS:
            store.invalidate_user_otps(user.id, purpose=purpose)
            content["attempts_left"] = 0
        else:
            content["attempts_left"] = MAX_FAILED_ATTEMPTS - count
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=content)


# --- Schemas ---


class SetupRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=200)
    username: str = Field(..., min_length=3, max_length=80)
    password: str
    date_of_birth: Optional[date] = None
    turnstile_token: Optional[str] = None
    website: Optional[str] = None
    form_started_at: Optional[float] = None

    @field_validator("date_of_birth")
    @classmethod
    def check_dob(cls, v: Optional[date]) -> Optional[date]:
        if v is None:
            return None
        from ..calculations import today_ist
        if v < date(1900, 1, 1) or v > today_ist():
            raise ValueError("Enter a valid date of birth (between 1900 and today).")
        return v

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@", 1)[1]:
            raise ValueError("Enter a valid email address.")
        return v

    @field_validator("username")
    @classmethod
    def check_username(cls, v: str) -> str:
        v = v.strip().lower()
        if not v.replace("_", "").replace("-", "").isalnum():
            raise ValueError("Username can only contain letters, numbers, - and _.")
        return v

    @field_validator("password")
    @classmethod
    def check_password(cls, v: str) -> str:
        validate_strong_password(v)
        return v


class Step1Request(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=1)
    turnstile_token: Optional[str] = None
    website: Optional[str] = None
    form_started_at: Optional[float] = None


class Step2SetPinRequest(BaseModel):
    step_token: str
    pin: str
    confirm_pin: str

    @field_validator("pin")
    @classmethod
    def check_pin(cls, v: str) -> str:
        validate_pin(v)
        return v


class Step2VerifyPinRequest(BaseModel):
    step_token: str
    pin: str = Field(..., min_length=4, max_length=6)


class Step3Request(BaseModel):
    step_token: str
    password: str = Field(..., min_length=1)


class ForgotOtpRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=200)
    purpose: Literal["reset_password", "reset_pin", "forgot_identity"]
    turnstile_token: Optional[str] = None
    website: Optional[str] = None
    form_started_at: Optional[float] = None


class ForgotVerifyIdentityRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=200)
    code: str = Field(..., min_length=4, max_length=32)
    turnstile_token: Optional[str] = None


class ResetPasswordRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=200)
    code: str = Field(..., min_length=4, max_length=32)
    new_password: str
    turnstile_token: Optional[str] = None

    @field_validator("new_password")
    @classmethod
    def check_password(cls, v: str) -> str:
        validate_strong_password(v)
        return v


class ResetPinRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=200)
    verification_type: Literal["otp", "recovery", "password"]
    credential: str = Field(..., min_length=4, max_length=200)
    new_pin: str
    turnstile_token: Optional[str] = None

    @field_validator("new_pin")
    @classmethod
    def check_pin(cls, v: str) -> str:
        validate_pin(v)
        return v


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str
    totp_code: Optional[str] = None

    @field_validator("new_password")
    @classmethod
    def check_password(cls, v: str) -> str:
        validate_strong_password(v)
        return v


class ChangePinRequest(BaseModel):
    current_pin: str = Field(..., min_length=4, max_length=6)
    new_pin: str
    totp_code: Optional[str] = None

    @field_validator("new_pin")
    @classmethod
    def check_pin(cls, v: str) -> str:
        validate_pin(v)
        return v


class GoogleAuthRequest(BaseModel):
    id_token: str = Field(..., min_length=10)


class Step3SetPasswordRequest(BaseModel):
    step_token: str
    password: str

    @field_validator("password")
    @classmethod
    def check_password(cls, v: str) -> str:
        validate_strong_password(v)
        return v


class GoogleResetRequest(BaseModel):
    id_token: str = Field(..., min_length=10)
    action: Literal["reset_pin", "reset_password"]
    new_pin: Optional[str] = None
    new_password: Optional[str] = None

    @field_validator("new_pin")
    @classmethod
    def check_pin(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            validate_pin(v)
        return v

    @field_validator("new_password")
    @classmethod
    def check_password(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            validate_strong_password(v)
        return v


class TotpEnableRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=12)


class TotpDisableRequest(BaseModel):
    password: str = Field(..., min_length=1)
    code: str = Field(..., min_length=4, max_length=32)


class TotpStepVerifyRequest(BaseModel):
    step_token: str
    code: str = Field(..., min_length=4, max_length=32)


class DeleteAccountRequest(BaseModel):
    password: str = Field(..., min_length=1)
    totp_code: Optional[str] = None


def _verify_user_2fa_code(store, user, code: Optional[str]) -> bool:
    if not code:
        return False
    cleaned = code.strip()
    if verify_totp_code(getattr(user, "totp_secret_enc", None), cleaned):
        return True
    # Also accept one-time 2FA backup codes
    raw_json = getattr(user, "totp_backup_codes_json", None)
    if raw_json:
        try:
            hashes = json.loads(raw_json)
        except Exception:
            hashes = []
        norm = cleaned.upper()
        for idx, h in enumerate(hashes):
            if h and verify_secret(norm, h):
                hashes.pop(idx)
                store.update_user_fields(user.id, {"totp_backup_codes_json": json.dumps(hashes)})
                store.add_audit_log(user.id, "2fa_backup_code_used", result="success")
                send_security_alert_email(
                    user.email,
                    "2FA Backup Code Used",
                    "One of your one-time 2FA backup codes was used to verify your identity.",
                )
                return True
    return False


def _user_profile(user) -> dict:
    pending_del = getattr(user, "pending_deletion_at", None)
    pending_email = getattr(user, "pending_email", None)
    last_changed = getattr(user, "profile_last_changed_at", None)
    return {
        "id": user.id,
        "name": user.name,
        "email": mask_email(user.email),
        "username": user.username,
        "avatar_url": getattr(user, "avatar_url", None),
        "auth_provider": getattr(user, "auth_provider", "local") or "local",
        "has_google": bool(getattr(user, "firebase_uid", None)),
        "has_pin": bool(getattr(user, "pin_hash", None)),
        "has_app_password": bool(getattr(user, "password_hash", None)),
        "totp_enabled": bool(getattr(user, "totp_enabled", False)),
        "date_of_birth": getattr(user, "date_of_birth_enc", None),
        "has_date_of_birth": bool(getattr(user, "date_of_birth_enc", None)),
        "has_secret_word": bool(getattr(user, "export_secret_word_enc", None)),
        "pending_email": mask_email(pending_email) if pending_email else None,
        "profile_last_changed_at": last_changed.isoformat() if last_changed else None,
        "pending_deletion_at": pending_del.isoformat() if pending_del else None,
    }


def _derive_unique_username(store, email: str) -> str:
    base = "".join(c for c in email.split("@", 1)[0].lower() if c.isalnum() or c in "-_")
    if len(base) < 3:
        base = "user"
    candidate = base[:40]
    suffix = 1
    while store.find_user_by_identifier(candidate):
        candidate = f"{base[:34]}_{suffix}"
        suffix += 1
    return candidate


# --- Routes ---


@router.get("/config")
def get_auth_config():
    return {
        "turnstile_site_key": os.getenv("TURNSTILE_SITE_KEY", "").strip(),
    }


RESERVED_USERNAMES = {
    "admin", "root", "support", "investtrack", "system", "null", "undefined",
    "me", "api", "settings", "auth", "login", "signup", "dashboard",
}


def _validate_profile_username(v: str) -> str:
    norm = v.strip().lower()
    if len(norm) < 4 or len(norm) > 30:
        raise ValueError("Username must be 4 to 30 characters.")
    if not re.fullmatch(r"[a-z0-9._-]+", norm):
        raise ValueError("Username can only contain letters, numbers, dots, underscores, and hyphens.")
    if norm in RESERVED_USERNAMES:
        raise ValueError("That username is reserved. Please choose another.")
    return norm


def _verify_reauth(user, password: Optional[str], pin: Optional[str], store, request: Request) -> None:
    ident = f"user:{user.id}"
    _check_lockout(store, "profile_reauth", ident)
    pw_ok = bool(password and user.password_hash and verify_secret(password, user.password_hash))
    pin_ok = bool(pin and user.pin_hash and verify_secret(pin, user.pin_hash))
    if not (pw_ok or pin_ok):
        _record_failure(store, "profile_reauth", ident, user=user, request=request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password or PIN.",
        )
    _clear_failures(store, "profile_reauth", ident)


class ProfileRevealEmailRequest(BaseModel):
    current_password: Optional[str] = None
    current_pin: Optional[str] = None


class ProfileUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=60)
    username: Optional[str] = Field(default=None, min_length=4, max_length=30)
    email: Optional[str] = Field(default=None, min_length=3, max_length=200)
    date_of_birth: Optional[date] = None
    secret_word: Optional[str] = Field(default=None, max_length=64)
    clear_secret_word: bool = False
    logout_other_devices: bool = False
    current_password: Optional[str] = None
    current_pin: Optional[str] = None

    @field_validator("name")
    @classmethod
    def check_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = " ".join(v.strip().split())
        if len(cleaned) < 2 or len(cleaned) > 60:
            raise ValueError("Name must be 2 to 60 characters.")
        if not re.fullmatch(r"[A-Za-z0-9 .,'-]+", cleaned):
            raise ValueError("Name can only contain letters, spaces, and common punctuation.")
        return cleaned

    @field_validator("username")
    @classmethod
    def check_username(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return _validate_profile_username(v)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@", 1)[1]:
            raise ValueError("Enter a valid email address.")
        return cleaned

    @field_validator("date_of_birth")
    @classmethod
    def check_dob(cls, v: Optional[date]) -> Optional[date]:
        if v is None:
            return None
        from ..calculations import today_ist
        if v < date(1900, 1, 1) or v > today_ist():
            raise ValueError("Enter a valid date of birth (between 1900 and today).")
        return v


class VerifyPendingEmailRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=6)
    logout_other_devices: bool = True


@router.get("/check-username")
def check_username_availability(
    username: str = Query(..., min_length=1, max_length=50),
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    try:
        norm = _validate_profile_username(username)
    except ValueError as exc:
        return {"available": False, "message": str(exc)}
    existing = store.find_user_by_identifier(norm)
    if existing and existing.id != user.id:
        return {"available": False, "message": "That username is taken."}
    return {"available": True, "message": "Username is available."}


@router.post("/profile/reveal-email")
def reveal_profile_email(
    payload: ProfileRevealEmailRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    _verify_reauth(user, payload.current_password, payload.current_pin, store, request)
    return {"email": user.email}


@router.put("/profile")
def update_user_profile(
    payload: ProfileUpdateRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    _verify_reauth(user, payload.current_password, payload.current_pin, store, request)

    updates: dict = {}
    changed_fields: list[str] = []
    detail_lines: list[str] = []
    download_pw_changed = False
    sensitive_count_delta = False

    if payload.name is not None and payload.name != user.name:
        detail_lines.append(f"Name: {user.name} -> {payload.name}")
        updates["name"] = payload.name
        changed_fields.append("Name")

    if payload.username is not None and payload.username != user.username:
        existing = store.find_user_by_identifier(payload.username)
        if existing and existing.id != user.id:
            raise HTTPException(status_code=409, detail="That username is taken.")
        detail_lines.append(f"Username: {user.username} -> {payload.username}")
        updates["username"] = payload.username
        changed_fields.append("Username")
        download_pw_changed = True
        sensitive_count_delta = True

    if payload.date_of_birth is not None:
        dob_iso = payload.date_of_birth.isoformat()
        if dob_iso != getattr(user, "date_of_birth_enc", None):
            updates["date_of_birth_enc"] = dob_iso
            changed_fields.append("Date of birth")
            download_pw_changed = True

    if payload.clear_secret_word and getattr(user, "export_secret_word_enc", None):
        updates["export_secret_word_enc"] = None
        changed_fields.append("Download secret word")
        download_pw_changed = True
    elif payload.secret_word is not None and payload.secret_word.strip():
        updates["export_secret_word_enc"] = payload.secret_word.strip()
        changed_fields.append("Download secret word")
        download_pw_changed = True

    email_change_started = False
    new_email_target: Optional[str] = None
    if payload.email is not None and payload.email != user.email.lower():
        existing_em = store.find_user_by_identifier(payload.email)
        if existing_em and existing_em.id != user.id:
            raise HTTPException(status_code=409, detail="That email is already used by another account.")
        email_change_started = True
        new_email_target = payload.email
        sensitive_count_delta = True

    if not updates and not email_change_started:
        return {"status": "no_changes", "message": "No changes to save", "user": _user_profile(user)}

    if sensitive_count_delta:
        if not store.check_and_record_rate_limit(
            f"profile_sensitive:{user.id}", max_calls=3, window_seconds=86400
        ):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="You can only change your username or email up to 3 times per day.",
            )

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if updates:
        updates["profile_last_changed_at"] = now_utc

    dev = parse_device_info(request.headers.get("user-agent"))
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%d-%b-%Y %I:%M %p IST")

    if email_change_started and new_email_target:
        otp = generate_otp()
        revert_raw = secrets.token_urlsafe(32)
        updates["pending_email"] = new_email_target
        updates["pending_email_code_hash"] = hash_secret(otp)
        updates["pending_email_expires_at"] = now_utc + timedelta(minutes=10)
        updates["pending_email_attempts"] = 0
        updates["email_revert_token_hash"] = hash_token(revert_raw)
        updates["email_revert_old_email"] = user.email
        updates["email_revert_expires_at"] = now_utc + timedelta(hours=24)

        base_url = str(request.base_url).rstrip("/")
        revert_link = f"{base_url}/api/auth/profile/revert-email?token={revert_raw}"
        send_otp_email(new_email_target, otp, "confirm your new InvestTrack email")
        send_security_alert_email(
            user.email,
            "Email change requested on InvestTrack",
            (
                f"A request was made to change your email to {mask_email(new_email_target)} on {ist_now}.\n"
                f"Device: {dev}\n\n"
                f"If this was you, no action is needed.\n"
                f"If this wasn't you, click this link within 24 hours to cancel and log out all devices:\n{revert_link}"
            ),
            device_info=dev,
        )

    store.update_user_fields(user.id, updates)

    if changed_fields:
        store.add_audit_log(
            user.id,
            "profile_updated",
            details=f"Changed: {', '.join(changed_fields)}",
            device_info=dev,
            result="success",
        )
        if store.check_and_record_rate_limit(
            f"profile_notify:{user.id}", max_calls=10, window_seconds=86400
        ):
            summary_lines = [f"Changed: {', '.join(changed_fields)}"]
            if detail_lines:
                summary_lines.extend(detail_lines)
            if download_pw_changed:
                summary_lines.append("Your download password has changed too.")
            summary_lines.append(f"Time: {ist_now}")
            summary_lines.append(f"Device: {dev}")
            summary_lines.append(
                "If this was you, no action is needed. If it wasn't, change your password now and log out all devices."
            )
            send_security_alert_email(
                user.email,
                "Your InvestTrack account details were changed",
                "\n".join(summary_lines),
                device_info=dev,
            )

    if payload.logout_other_devices and (changed_fields or email_change_started):
        cur_sid = getattr(request.state, "session_id", None)
        store.revoke_all_user_sessions(user.id, except_session_id=cur_sid)

    refreshed = store.get_user_by_id(user.id)
    return {
        "status": "pending_email" if email_change_started else "saved",
        "message": (
            "We sent a 6-digit code to your new email to confirm it."
            if email_change_started
            else "Saved"
        ),
        "user": _user_profile(refreshed),
    }


@router.post("/profile/verify-email")
def verify_pending_email(
    payload: VerifyPendingEmailRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    pending = getattr(user, "pending_email", None)
    code_hash = getattr(user, "pending_email_code_hash", None)
    exp = getattr(user, "pending_email_expires_at", None)
    attempts = int(getattr(user, "pending_email_attempts", 0) or 0)
    if not pending or not code_hash:
        raise HTTPException(status_code=400, detail="No pending email change found.")
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if exp is None or now_utc > exp:
        raise HTTPException(status_code=400, detail="That code has expired. Please request a new one.")
    if attempts >= 5:
        raise HTTPException(status_code=429, detail="Too many wrong codes. Please request a new one.")
    if not verify_secret(payload.code.strip(), code_hash):
        store.update_user_fields(user.id, {"pending_email_attempts": attempts + 1})
        raise HTTPException(status_code=400, detail="That code is incorrect. Please check and try again.")

    old_email = user.email
    dev = parse_device_info(request.headers.get("user-agent"))
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%d-%b-%Y %I:%M %p IST")
    store.update_user_fields(
        user.id,
        {
            "email": pending,
            "pending_email": None,
            "pending_email_code_hash": None,
            "pending_email_expires_at": None,
            "pending_email_attempts": 0,
            "profile_last_changed_at": now_utc,
        },
    )
    store.add_audit_log(
        user.id,
        "email_changed",
        details=f"Email updated to {mask_email(pending)}",
        device_info=dev,
        result="success",
    )
    msg = (
        f"Your InvestTrack email was changed from {mask_email(old_email)} to {mask_email(pending)} on {ist_now}.\n"
        f"Device: {dev}\n"
        "If this was you, no action is needed. If it wasn't, change your password now and log out all devices."
    )
    send_security_alert_email(old_email, "Your InvestTrack email address was changed", msg, device_info=dev)
    send_security_alert_email(pending, "Your InvestTrack email address was changed", msg, device_info=dev)

    if payload.logout_other_devices:
        cur_sid = getattr(request.state, "session_id", None)
        store.revoke_all_user_sessions(user.id, except_session_id=cur_sid)

    refreshed = store.get_user_by_id(user.id)
    return {"status": "saved", "message": "Email updated.", "user": _user_profile(refreshed)}


@router.post("/profile/resend-email-code")
def resend_pending_email_code(
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    pending = getattr(user, "pending_email", None)
    if not pending:
        raise HTTPException(status_code=400, detail="No pending email change found.")
    otp = generate_otp()
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    store.update_user_fields(
        user.id,
        {
            "pending_email_code_hash": hash_secret(otp),
            "pending_email_expires_at": now_utc + timedelta(minutes=10),
            "pending_email_attempts": 0,
        },
    )
    send_otp_email(pending, otp, "confirm your new InvestTrack email")
    return {"status": "sent", "message": "Verification code resent."}


@router.post("/profile/cancel-email-change")
def cancel_pending_email_change(
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    store.update_user_fields(
        user.id,
        {
            "pending_email": None,
            "pending_email_code_hash": None,
            "pending_email_expires_at": None,
            "pending_email_attempts": 0,
        },
    )
    return {"status": "cancelled", "user": _user_profile(store.get_user_by_id(user.id))}


@router.get("/profile/revert-email")
def revert_email_change(
    token: str = Query(..., min_length=10),
    store=Depends(get_store),
):
    token_hash = hash_token(token.strip())
    user = store.find_user_by_email_revert_token_hash(token_hash)
    if not user:
        return HTMLResponse(
            "<h2>Link expired or already used</h2><p>This security link is no longer valid.</p>",
            status_code=400,
        )
    exp = getattr(user, "email_revert_expires_at", None)
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if exp is None or now_utc > exp:
        return HTMLResponse(
            "<h2>Link expired</h2><p>This 24-hour security link has expired.</p>",
            status_code=400,
        )
    old_email = getattr(user, "email_revert_old_email", None) or user.email
    store.update_user_fields(
        user.id,
        {
            "email": old_email,
            "pending_email": None,
            "pending_email_code_hash": None,
            "pending_email_expires_at": None,
            "pending_email_attempts": 0,
            "email_revert_token_hash": None,
            "email_revert_old_email": None,
            "email_revert_expires_at": None,
        },
    )
    store.revoke_all_user_sessions(user.id)
    store.add_audit_log(
        user.id,
        "email_reverted",
        details="Email change cancelled via security link; all devices logged out",
        result="success",
    )
    return HTMLResponse(
        "<h2>Email change cancelled</h2>"
        "<p>Your original email has been restored and all devices have been signed out for your safety.</p>"
    )


@router.get("/me")
def get_auth_status(request: Request, store=Depends(get_store)):
    if store.count_users() == 0:
        return {"authenticated": False, "needs_setup": True, "user": None}

    token = request.cookies.get(SESSION_COOKIE_NAME)
    payload = decode_session_token(token) if token else None
    if payload and payload.get("sub"):
        sid = payload.get("sid")
        if sid:
            sess = store.get_session(sid)
            if not sess or sess.revoked:
                return {"authenticated": False, "needs_setup": False, "user": None}
        user = store.get_user_by_id(int(payload["sub"]))
        if user:
            return {
                "authenticated": True,
                "needs_setup": False,
                "csrf_token": request.cookies.get(CSRF_COOKIE_NAME, ""),
                "user": _user_profile(user),
            }
    return {"authenticated": False, "needs_setup": False, "user": None}


def _verify_turnstile(request: Request, token: Optional[str]) -> None:
    verify_turnstile_token(token, _client_key(request), request=request)


@router.post("/setup", status_code=status.HTTP_201_CREATED)
def setup_account(payload: SetupRequest, request: Request, store=Depends(get_store)):
    validate_bot_filters(payload.website, payload.form_started_at)
    _verify_turnstile(request, payload.turnstile_token)
    if store.count_users() > 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account already exists. Please sign in.",
        )

    user = store.create_user(
        name=payload.name.strip(),
        email=payload.email,
        username=payload.username,
        password_hash=hash_secret(payload.password),
    )
    if payload.date_of_birth is not None:
        store.update_user_fields(user.id, {"date_of_birth_enc": payload.date_of_birth.isoformat()})

    recovery_codes = generate_recovery_codes(8)
    store.create_recovery_codes(user.id, [hash_secret(c) for c in recovery_codes])
    store.ensure_default_profile(user.id, user.name)

    step_token = create_step_token(user.id, "step1_done", needs_pin_setup=True)
    return {
        "status": "pin_setup_required",
        "step_token": step_token,
        "recovery_codes": recovery_codes,
    }


@router.post("/step1")
def login_step1(payload: Step1Request, request: Request, store=Depends(get_store)):
    validate_bot_filters(payload.website, payload.form_started_at)
    _verify_turnstile(request, payload.turnstile_token)
    if store.count_users() == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No account exists yet. Complete first-time setup.",
        )

    key = _client_key(request)
    acct_key = f"acct:{payload.identifier.strip().lower()}"
    _check_lockout(store, "step1", key)
    _check_lockout(store, "step1", acct_key)

    user = store.find_user_by_identifier(payload.identifier)
    valid = verify_secret(payload.password, user.password_hash if user else None)
    if not user or not valid:
        _record_failure(store, "step1", key, user=user, request=request)
        _record_failure(store, "step1", acct_key, user=user, request=request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect details",
        )

    _clear_failures(store, "step1", key)
    _clear_failures(store, "step1", acct_key)
    needs_pin_setup = user.pin_hash is None
    step_token = create_step_token(
        user.id, "step1_done", needs_pin_setup=needs_pin_setup
    )
    return {
        "status": "pin_setup_required" if needs_pin_setup else "pin_required",
        "step_token": step_token,
        "needs_pin_setup": needs_pin_setup,
        "needs_password_setup": user.password_hash is None,
    }


@router.post("/google")
def login_with_google(
    payload: GoogleAuthRequest, request: Request, store=Depends(get_store)
):
    key = _client_key(request)
    _check_lockout(store, "step1", key)

    try:
        decoded = verify_firebase_id_token(payload.id_token)
    except HTTPException:
        _record_failure(store, "step1", key)
        raise

    uid = decoded["uid"]
    email = decoded["email"].strip().lower()
    name = (decoded.get("name") or email.split("@", 1)[0]).strip()
    avatar_url = decoded.get("picture")

    user = store.find_user_by_firebase_uid(uid)
    recovery_codes = None

    if not user:
        existing_by_email = store.find_user_by_email(email)
        if existing_by_email:
            updates = {"firebase_uid": uid}
            if avatar_url and not getattr(existing_by_email, "avatar_url", None):
                updates["avatar_url"] = avatar_url
            store.update_user_fields(existing_by_email.id, updates)
            user = store.get_user_by_id(existing_by_email.id)
        else:
            if store.count_users() > 0:
                _record_failure(store, "step1", key)
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Account exists with a different sign-in method.",
                )
            username = _derive_unique_username(store, email)
            user = store.create_user(
                name=name,
                email=email,
                username=username,
                password_hash=None,
                auth_provider="google",
                firebase_uid=uid,
                avatar_url=avatar_url,
            )
            recovery_codes = generate_recovery_codes(8)
            store.create_recovery_codes(
                user.id, [hash_secret(c) for c in recovery_codes]
            )
            store.ensure_default_profile(user.id, user.name)

    _clear_failures(store, "step1", key)
    logger.info("Google Step 1 sign-in: user_id=%s", user.id)
    needs_pin_setup = user.pin_hash is None
    needs_password_setup = user.password_hash is None
    step_token = create_step_token(
        user.id, "step1_done", needs_pin_setup=needs_pin_setup
    )
    resp = {
        "status": "pin_setup_required" if needs_pin_setup else "pin_required",
        "step_token": step_token,
        "needs_pin_setup": needs_pin_setup,
        "needs_password_setup": needs_password_setup,
    }
    if recovery_codes is not None:
        resp["recovery_codes"] = recovery_codes
    return resp


@router.post("/step2/set-pin")
def login_step2_set_pin(payload: Step2SetPinRequest, store=Depends(get_store)):
    token_data = decode_step_token(payload.step_token, expected_step="step1_done")
    user = store.get_user_by_id(int(token_data["sub"]))
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session.")
    if user.pin_hash is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PIN is already configured.",
        )
    if payload.pin != payload.confirm_pin:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="PINs do not match.",
        )

    store.update_user_fields(user.id, {"pin_hash": hash_secret(payload.pin)})

    next_token = create_step_token(user.id, "step2_done")
    needs_pw_setup = user.password_hash is None
    return {
        "status": "password_setup_required" if needs_pw_setup else "password_confirm_required",
        "step_token": next_token,
        "needs_password_setup": needs_pw_setup,
    }


@router.post("/step2/verify-pin")
def login_step2_verify_pin(
    payload: Step2VerifyPinRequest, request: Request, store=Depends(get_store)
):
    token_data = decode_step_token(payload.step_token, expected_step="step1_done")
    key = _client_key(request)
    _check_lockout(store, "step2", key)

    user = store.get_user_by_id(int(token_data["sub"]))
    if not user or not user.pin_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PIN not set up yet.",
        )

    if not verify_secret(payload.pin, user.pin_hash):
        _record_failure(store, "step2", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect PIN.",
        )

    _clear_failures(store, "step2", key)
    next_token = create_step_token(user.id, "step2_done")
    needs_pw_setup = user.password_hash is None
    return {
        "status": "password_setup_required" if needs_pw_setup else "password_confirm_required",
        "step_token": next_token,
        "needs_password_setup": needs_pw_setup,
    }


@router.post("/step3/set-password")
def login_step3_set_password(
    payload: Step3SetPasswordRequest,
    request: Request,
    response: Response,
    store=Depends(get_store),
):
    token_data = decode_step_token(payload.step_token, expected_step="step2_done")
    user = store.get_user_by_id(int(token_data["sub"]))
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session.")
    if user.password_hash is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="App password is already configured.",
        )

    store.update_user_fields(user.id, {"password_hash": hash_secret(payload.password)})
    user = store.get_user_by_id(user.id)
    if getattr(user, "totp_enabled", False):
        return {
            "authenticated": False,
            "requires_2fa": True,
            "step": "totp",
            "step_token": create_step_token(user.id, "step3_done"),
        }
    csrf_token = _issue_session_cookies(response, user.id, store=store, request=request, user=user)
    return {
        "authenticated": True,
        "csrf_token": csrf_token,
        "user": _user_profile(user),
    }


@router.post("/step3")
def login_step3_verify_password(
    payload: Step3Request,
    request: Request,
    response: Response,
    store=Depends(get_store),
):
    token_data = decode_step_token(payload.step_token, expected_step="step2_done")
    key = _client_key(request)
    _check_lockout(store, "step3", key)

    user = store.get_user_by_id(int(token_data["sub"]))
    if not user or not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="App password not set up yet.",
        )
    if not verify_secret(payload.password, user.password_hash):
        _record_failure(store, "step3", key, user=user, request=request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect details",
        )

    _clear_failures(store, "step3", key)
    if getattr(user, "totp_enabled", False):
        return {
            "authenticated": False,
            "requires_2fa": True,
            "step": "totp",
            "step_token": create_step_token(user.id, "step3_done"),
        }
    csrf_token = _issue_session_cookies(response, user.id, store=store, request=request, user=user)
    return {
        "authenticated": True,
        "csrf_token": csrf_token,
        "user": _user_profile(user),
    }


@router.post("/2fa/verify")
def login_step4_verify_totp(
    payload: TotpStepVerifyRequest,
    request: Request,
    response: Response,
    store=Depends(get_store),
):
    token_data = decode_step_token(payload.step_token, expected_step="step3_done")
    key = _client_key(request)
    _check_lockout(store, "step_totp", key)

    user = store.get_user_by_id(int(token_data["sub"]))
    if not user or not getattr(user, "totp_enabled", False):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="2FA is not enabled.")

    if not _verify_user_2fa_code(store, user, payload.code):
        _record_failure(store, "step_totp", key, user=user, request=request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authenticator or backup code.",
        )

    _clear_failures(store, "step_totp", key)
    csrf_token = _issue_session_cookies(response, user.id, store=store, request=request, user=user)
    return {
        "authenticated": True,
        "csrf_token": csrf_token,
        "user": _user_profile(user),
    }


@router.post("/2fa/setup")
def setup_2fa(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    secret = generate_totp_secret()
    store.update_user_fields(user.id, {"totp_pending_secret_enc": secret})
    uri, qr_data_url = build_totp_uri_and_qr(secret, user.email)
    return {
        "secret": secret,
        "otpauth_uri": uri,
        "qr_code_data_url": qr_data_url,
    }


@router.post("/2fa/enable")
def enable_2fa(
    payload: TotpEnableRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    pending = getattr(user, "totp_pending_secret_enc", None)
    if not pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Start 2FA setup first.",
        )
    if not verify_totp_code(pending, payload.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid 6-digit authenticator code.",
        )
    backup_codes = generate_recovery_codes(8)
    backup_hashes = [hash_secret(c) for c in backup_codes]
    store.update_user_fields(
        user.id,
        {
            "totp_enabled": True,
            "totp_secret_enc": pending,
            "totp_pending_secret_enc": None,
            "totp_backup_codes_json": json.dumps(backup_hashes),
        },
    )
    current_sid = getattr(request.state, "session_id", None)
    store.revoke_all_user_sessions(user.id, except_session_id=current_sid)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(user.id, "2fa_enabled", device_info=dev, result="success")
    send_security_alert_email(
        user.email,
        "Two-Factor Authentication Enabled",
        "TOTP two-factor authentication was enabled on your InvestTrack account.",
        device_info=dev,
    )
    updated = store.get_user_by_id(user.id)
    return {
        "message": "Extra security code turned on.",
        "backup_codes": backup_codes,
        "user": _user_profile(updated),
    }


@router.post("/2fa/disable")
def disable_2fa(
    payload: TotpDisableRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    if not getattr(user, "totp_enabled", False):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="2FA is not enabled.")
    if not user.password_hash or not verify_secret(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password.")
    if not _verify_user_2fa_code(store, user, payload.code):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid 2FA code.")
    store.update_user_fields(
        user.id,
        {
            "totp_enabled": False,
            "totp_secret_enc": None,
            "totp_pending_secret_enc": None,
            "totp_backup_codes_json": None,
        },
    )
    current_sid = getattr(request.state, "session_id", None)
    store.revoke_all_user_sessions(user.id, except_session_id=current_sid)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(user.id, "2fa_disabled", device_info=dev, result="success")
    send_security_alert_email(
        user.email,
        "Two-Factor Authentication Disabled",
        "TOTP two-factor authentication was disabled on your InvestTrack account.",
        device_info=dev,
    )
    updated = store.get_user_by_id(user.id)
    return {"message": "Extra security code turned off.", "user": _user_profile(updated)}


@router.post("/refresh")
def refresh_session(
    request: Request,
    response: Response,
    store=Depends(get_store),
):
    raw_cookie = request.cookies.get(REFRESH_COOKIE_NAME)
    if not raw_cookie:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token missing.")
    payload = decode_refresh_jwt(raw_cookie)
    if not payload:
        _clear_session_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")
    sid = payload["sid"]
    fid = payload["fid"]
    jti = payload.get("jti", "")
    user_id = int(payload["sub"])

    sess = store.get_session(sid)
    if not sess or sess.expires_at < _utc_now_naive():
        _clear_session_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired.")

    # Reuse detection: if session was already revoked or token hash mismatches, revoke whole family
    if sess.revoked or not secrets.compare_digest(hash_token(jti), sess.refresh_token_hash):
        store.revoke_session_family(fid)
        dev = parse_device_info(request.headers.get("user-agent"))
        store.add_audit_log(
            user_id,
            "refresh_token_reuse_detected",
            target_id=fid,
            details="Revoked entire session family due to token reuse",
            device_info=dev,
            result="blocked",
        )
        user = store.get_user_by_id(user_id)
        if user:
            send_security_alert_email(
                user.email,
                "Suspicious Session Activity Detected",
                "A previously used refresh token was replayed. All sessions in that family were revoked.",
                device_info=dev,
            )
        _clear_session_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalidated for security. Please sign in again.",
        )

    new_secret = secrets.token_urlsafe(32)
    new_exp = _utc_now_naive() + timedelta(days=REFRESH_DAYS)
    store.rotate_session_refresh_token(sid, hash_token(new_secret), new_exp)

    new_access = create_session_token(user_id, session_id=sid)
    new_refresh = create_refresh_jwt(user_id, sid, fid, new_secret)
    csrf_token = request.cookies.get(CSRF_COOKIE_NAME) or secrets.token_urlsafe(32)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=new_access,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=SESSION_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=new_refresh,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=REFRESH_DAYS * 86400,
        path="/api/auth",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=REFRESH_DAYS * 86400,
        path="/",
    )
    return {"refreshed": True, "csrf_token": csrf_token}


@router.get("/sessions")
def list_sessions(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    current_did = getattr(request.state, "device_id", None)
    devices = store.list_user_devices(user.id)
    devices_sorted = sorted(
        devices,
        key=lambda d: (
            0 if (current_did and d.id == current_did) else 1,
            -(d.last_login_at.timestamp() if d.last_login_at else 0),
        ),
    )
    return [
        {
            "id": d.id,
            "label": d.label,
            "device_info": d.label,
            "approx_location": d.approx_location,
            "first_seen_at": d.first_seen_at.isoformat() if d.first_seen_at else None,
            "first_seen_ist": format_ist_datetime(d.first_seen_at),
            "last_login_at": d.last_login_at.isoformat() if d.last_login_at else None,
            "last_login_ist": format_ist_datetime(d.last_login_at),
            "last_active_at": d.last_login_at.isoformat() if d.last_login_at else None,
            "is_current": bool(current_did and d.id == current_did),
            "trusted": bool(d.trusted),
        }
        for d in devices_sorted
    ]


@router.delete("/sessions/{session_id}")
def revoke_single_session(
    session_id: str,
    request: Request,
    response: Response,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    revoked_device = store.revoke_device(session_id, user_id=user.id)
    revoked_sess = False if revoked_device else store.revoke_session(session_id, user_id=user.id)
    if not revoked_device and not revoked_sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found.")
    current_sid = getattr(request.state, "session_id", None)
    current_did = getattr(request.state, "device_id", None)
    store.add_audit_log(
        user.id,
        "device_signed_out" if revoked_device else "session_revoked",
        target_id=session_id,
        device_info=parse_device_info(request.headers.get("user-agent")),
        result="success",
    )
    if session_id == current_did or session_id == current_sid:
        _clear_session_cookies(response)
    return {"revoked": True}


@router.post("/sessions/revoke-all")
def revoke_all_sessions(
    request: Request,
    response: Response,
    keep_current: bool = False,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    current_sid = getattr(request.state, "session_id", None) if keep_current else None
    current_did = getattr(request.state, "device_id", None) if keep_current else None
    count = store.revoke_other_devices(
        user.id,
        current_device_id=current_did,
        except_session_id=current_sid,
    )
    store.add_audit_log(
        user.id,
        "sessions_revoked_all",
        details=f"Signed out {count} session(s)",
        device_info=parse_device_info(request.headers.get("user-agent")),
        result="success",
    )
    if not keep_current:
        _clear_session_cookies(response)
    return {"revoked_count": count}


@router.get("/sessions/revoke-all-from-email", response_class=HTMLResponse)
def revoke_all_from_email(
    token: str = Query(...),
    store=Depends(get_store),
):
    user_id = decode_revoke_all_email_token(token)
    if not user_id:
        return HTMLResponse(
            content=(
                "<html><body style='font-family:system-ui;max-width:520px;margin:48px auto;padding:0 16px'>"
                "<h2>Link expired or invalid</h2>"
                "<p>This sign-out link is invalid or has expired. Please sign in to InvestTrack and use "
                "<strong>Settings &rarr; Security &rarr; Sign out everywhere</strong>.</p>"
                "</body></html>"
            ),
            status_code=400,
        )
    count = store.revoke_other_devices(user_id, current_device_id=None, except_session_id=None)
    store.add_audit_log(
        user_id,
        "sessions_revoked_from_email",
        details=f"Signed out everywhere via email link ({count} session(s))",
        result="success",
    )
    return HTMLResponse(
        content=(
            "<html><body style='font-family:system-ui;max-width:520px;margin:48px auto;padding:0 16px'>"
            "<h2>Signed out everywhere</h2>"
            "<p>All devices have been signed out of your InvestTrack account. "
            "Please sign in again and change your password and PIN right away.</p>"
            "</body></html>"
        ),
        status_code=200,
    )


@router.post("/lock")
def lock_app(
    request: Request,
    response: Response,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    sid = getattr(request.state, "session_id", None)
    if sid:
        store.revoke_session(sid, user_id=user.id)
    _clear_session_cookies(response)
    step_token = create_step_token(
        user.id, "step1_done", needs_pin_setup=(user.pin_hash is None)
    )
    return {
        "status": "locked",
        "step_token": step_token,
    }


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    sid = getattr(request.state, "session_id", None)
    if sid:
        store.revoke_session(sid, user_id=user.id)
    _clear_session_cookies(response)
    return {"status": "logged_out"}


@router.post("/forgot/request-otp")
def request_otp(payload: ForgotOtpRequest, request: Request, store=Depends(get_store)):
    validate_bot_filters(payload.website, payload.form_started_at)
    _verify_turnstile(request, payload.turnstile_token)
    ip_key = f"otp_req:{_client_key(request)}"
    if not store.check_and_record_rate_limit(ip_key, max_calls=10, window_seconds=300):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many verification code requests. Please wait a few minutes.",
        )
    user = store.find_user_by_identifier(payload.identifier)
    if user:
        _clear_failures(store, "otp_acct", f"user:{user.id}")
        otp = generate_otp()
        expires = _utc_now_naive() + timedelta(minutes=OTP_EXPIRY_MINUTES)
        store.create_otp(user.id, payload.purpose, hash_secret(otp), expires)
        try:
            send_otp_email(user.email, otp, payload.purpose)
        except Exception as exc:
            logger.error("Failed to send OTP email: %s", exc)

    return {
        "message": "If an account matches, we've sent a 6-digit verification code."
    }


@router.post("/forgot/verify-identity")
def forgot_verify_identity(
    payload: ForgotVerifyIdentityRequest,
    request: Request,
    store=Depends(get_store),
):
    _verify_turnstile(request, payload.turnstile_token)
    key = _client_key(request)
    _check_lockout(store, "otp", key)

    user = store.find_user_by_identifier(payload.identifier)
    if not user or not _verify_and_consume_otp_or_recovery(
        store, user, payload.code, purpose="forgot_identity"
    ):
        return _wrong_otp_response(store, key, user, request, purpose="forgot_identity")

    _clear_failures(store, "otp", key)
    _clear_failures(store, "otp_acct", f"user:{user.id}")
    return {
        "email_hint": mask_email(user.email),
        "username_hint": mask_username(user.username),
    }


@router.post("/reset/password")
def reset_password(
    payload: ResetPasswordRequest, request: Request, store=Depends(get_store)
):
    _verify_turnstile(request, payload.turnstile_token)
    key = _client_key(request)
    _check_lockout(store, "otp", key)

    user = store.find_user_by_identifier(payload.identifier)
    if not user or not _verify_and_consume_otp_or_recovery(
        store, user, payload.code, purpose="reset_password"
    ):
        return _wrong_otp_response(store, key, user, request, purpose="reset_password")

    _clear_failures(store, "otp", key)
    _clear_failures(store, "otp_acct", f"user:{user.id}")
    store.update_user_fields(user.id, {"password_hash": hash_secret(payload.new_password)})
    store.revoke_all_user_sessions(user.id)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(user.id, "password_reset", device_info=dev, result="success")
    send_security_alert_email(
        user.email,
        "Password Reset",
        "Your InvestTrack password was reset and all active sessions were signed out.",
        device_info=dev,
    )
    return {"message": "Password reset successfully. Please sign in."}


@router.post("/reset/pin")
def reset_pin(
    payload: ResetPinRequest, request: Request, store=Depends(get_store)
):
    _verify_turnstile(request, payload.turnstile_token)
    key = _client_key(request)
    _check_lockout(store, "otp", key)

    user = store.find_user_by_identifier(payload.identifier)
    verified = False
    if user:
        if payload.verification_type == "password":
            verified = verify_secret(payload.credential, user.password_hash)
        else:
            verified = _verify_and_consume_otp_or_recovery(
                store, user, payload.credential, purpose="reset_pin"
            )

    if not user or not verified:
        if payload.verification_type == "password":
            _record_failure(store, "otp", key, user=user, request=request)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect details",
            )
        return _wrong_otp_response(store, key, user, request, purpose="reset_pin")

    _clear_failures(store, "otp", key)
    _clear_failures(store, "otp_acct", f"user:{user.id}")
    store.update_user_fields(user.id, {"pin_hash": hash_secret(payload.new_pin)})
    store.revoke_all_user_sessions(user.id)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(user.id, "pin_reset", device_info=dev, result="success")
    send_security_alert_email(
        user.email,
        "Security PIN Reset",
        "Your InvestTrack security PIN was reset and all active sessions were signed out.",
        device_info=dev,
    )
    return {"message": "PIN reset successfully."}


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    if not verify_secret(payload.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )
    if getattr(user, "totp_enabled", False) and not _verify_user_2fa_code(store, user, payload.totp_code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid 2FA code is required to change password.",
        )
    store.update_user_fields(user.id, {"password_hash": hash_secret(payload.new_password)})
    current_sid = getattr(request.state, "session_id", None)
    store.revoke_all_user_sessions(user.id, except_session_id=current_sid)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(user.id, "password_changed", device_info=dev, result="success")
    send_security_alert_email(
        user.email,
        "Password Changed",
        "Your InvestTrack account password was changed.",
        device_info=dev,
    )
    return {"message": "Password updated."}


@router.post("/change-pin")
def change_pin(
    payload: ChangePinRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    if not user.pin_hash or not verify_secret(payload.current_pin, user.pin_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current PIN is incorrect.",
        )
    if getattr(user, "totp_enabled", False) and not _verify_user_2fa_code(store, user, payload.totp_code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid 2FA code is required to change PIN.",
        )
    store.update_user_fields(user.id, {"pin_hash": hash_secret(payload.new_pin)})
    current_sid = getattr(request.state, "session_id", None)
    store.revoke_all_user_sessions(user.id, except_session_id=current_sid)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(user.id, "pin_changed", device_info=dev, result="success")
    send_security_alert_email(
        user.email,
        "Security PIN Changed",
        "Your InvestTrack security PIN was changed.",
        device_info=dev,
    )
    return {"message": "PIN updated."}


@router.get("/security-activity")
def get_security_activity(
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    logs = store.list_audit_logs(user.id, limit=100)
    return [
        {
            "id": l.id,
            "action": l.action,
            "target_id": l.target_id,
            "details": l.details,
            "device_info": getattr(l, "device_info", None),
            "result": getattr(l, "result", "success"),
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }
        for l in logs
    ]


class PrivacySettingsUpdate(BaseModel):
    hide_amounts_auto_seconds: Literal[0, 30, 60, 300] = 60
    pin_to_reveal_amounts: bool = False
    also_hide_percentages: bool = False
    include_insurance_in_invested: bool = False


class VerifyPinRevealRequest(BaseModel):
    pin: str = Field(..., min_length=4, max_length=6)


@router.get("/privacy-settings")
def get_privacy_settings(user=Depends(get_current_user)):
    auto_sec = getattr(user, "hide_amounts_auto_seconds", None)
    return {
        "hide_amounts_auto_seconds": 60 if auto_sec is None else int(auto_sec),
        "pin_to_reveal_amounts": bool(getattr(user, "pin_to_reveal_amounts", False)),
        "also_hide_percentages": bool(getattr(user, "also_hide_percentages", False)),
        "include_insurance_in_invested": bool(getattr(user, "include_insurance_in_invested", False)),
    }


@router.put("/privacy-settings")
def update_privacy_settings(
    payload: PrivacySettingsUpdate,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    store.update_user_fields(
        user.id,
        {
            "hide_amounts_auto_seconds": int(payload.hide_amounts_auto_seconds),
            "pin_to_reveal_amounts": bool(payload.pin_to_reveal_amounts),
            "also_hide_percentages": bool(payload.also_hide_percentages),
            "include_insurance_in_invested": bool(payload.include_insurance_in_invested),
        },
    )
    from ..cache import response_cache
    response_cache.invalidate_user(user.id)
    return {
        "hide_amounts_auto_seconds": int(payload.hide_amounts_auto_seconds),
        "pin_to_reveal_amounts": bool(payload.pin_to_reveal_amounts),
        "also_hide_percentages": bool(payload.also_hide_percentages),
        "include_insurance_in_invested": bool(payload.include_insurance_in_invested),
    }


@router.post("/verify-pin-reveal")
def verify_pin_to_reveal(
    payload: VerifyPinRevealRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    ident = f"user:{user.id}"
    _check_lockout(store, "pin_reveal", ident)
    if not user.pin_hash or not verify_secret(payload.pin, user.pin_hash):
        _record_failure(store, "pin_reveal", ident, user=user, request=request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect PIN.",
        )
    _clear_failures(store, "pin_reveal", ident)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(
        user.id,
        "amounts_shown",
        details="Amounts revealed after PIN verification",
        device_info=dev,
        result="success",
    )
    return {"verified": True}


@router.post("/account/delete")
def schedule_account_deletion(
    payload: DeleteAccountRequest,
    request: Request,
    response: Response,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    if not user.password_hash or not verify_secret(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password.")
    if getattr(user, "totp_enabled", False) and not _verify_user_2fa_code(store, user, payload.totp_code):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Valid 2FA code is required.")
    deletion_date = _utc_now_naive() + timedelta(days=7)
    store.update_user_fields(user.id, {"pending_deletion_at": deletion_date})
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(
        user.id,
        "account_deletion_scheduled",
        details=f"Scheduled for {deletion_date.date().isoformat()}",
        device_info=dev,
        result="success",
    )
    send_security_alert_email(
        user.email,
        "Account Deletion Scheduled (7-Day Grace Period)",
        f"Your account and all associated data are scheduled for permanent deletion on {deletion_date.strftime('%Y-%m-%d')}. Sign in before then to cancel.",
        device_info=dev,
    )
    store.revoke_all_user_sessions(user.id)
    _clear_session_cookies(response)
    return {
        "status": "scheduled",
        "pending_deletion_at": deletion_date.isoformat(),
        "message": "Account scheduled for deletion in 7 days. Sign in to cancel.",
    }


@router.post("/account/cancel-delete")
def cancel_account_deletion(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    store.update_user_fields(user.id, {"pending_deletion_at": None})
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(user.id, "account_deletion_cancelled", device_info=dev, result="success")
    return {"status": "active", "user": _user_profile(store.get_user_by_id(user.id))}


@router.post("/test-email")
def send_test_email(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    if not os.getenv("SMTP_HOST", "").strip():
        return {
            "sent": False,
            "message": "SMTP is not configured on the server; alerts are shown in-app only.",
        }
    dev = parse_device_info(request.headers.get("user-agent"))
    try:
        ok = send_security_alert_email(
            user.email,
            "Test Security Alert",
            "This is a test security alert from InvestTrack to verify your Brevo SMTP configuration.",
            device_info=dev,
            user_id=user.id,
            async_send=False,
            raise_on_error=True,
        )
        if not ok:
            return {"sent": False, "message": "Email rate limit reached. Try again later."}
        store.add_audit_log(user.id, "test_email_sent", device_info=dev, result="success")
        return {"sent": True, "message": f"Test email sent to {mask_email(user.email)}."}
    except Exception:
        store.add_audit_log(user.id, "email_delivery_failed", details="Test email failed", device_info=dev, result="failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not send test email. Check your SMTP settings on the server.",
        )


@router.post("/reset/google")
def reset_with_google(
    payload: GoogleResetRequest, request: Request, store=Depends(get_store)
):
    key = _client_key(request)
    _check_lockout(store, "otp", key)

    try:
        decoded = verify_firebase_id_token(payload.id_token)
    except HTTPException:
        _record_failure(store, "otp", key)
        raise

    uid = decoded["uid"]
    email = decoded["email"].strip().lower()
    user = store.find_user_by_firebase_uid(uid) or store.find_user_by_email(email)
    if not user:
        _record_failure(store, "otp", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No matching account found.",
        )

    # Ensure ownership if user already has a different firebase_uid
    if user.firebase_uid and user.firebase_uid != uid:
        _record_failure(store, "otp", key)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google account does not match the linked account.",
        )

    if payload.action == "reset_pin":
        if not payload.new_pin:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="New PIN is required.",
            )
        store.update_user_fields(user.id, {"pin_hash": hash_secret(payload.new_pin)})
        _clear_failures(store, "otp", key)
        return {"message": "PIN reset successfully via Google."}

    if not payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="New password is required.",
        )
    store.update_user_fields(
        user.id, {"password_hash": hash_secret(payload.new_password)}
    )
    _clear_failures(store, "otp", key)
    return {"message": "Password reset successfully via Google."}


@router.post("/google/link")
def link_google(
    payload: GoogleAuthRequest,
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    decoded = verify_firebase_id_token(payload.id_token)
    uid = decoded["uid"]
    email = decoded["email"].strip().lower()
    avatar_url = decoded.get("picture")

    if email != user.email.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google account email must match your InvestTrack account email.",
        )

    existing_uid = store.find_user_by_firebase_uid(uid)
    if existing_uid and existing_uid.id != user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Google account is already linked to another user.",
        )

    updates = {"firebase_uid": uid}
    if avatar_url:
        updates["avatar_url"] = avatar_url
    store.update_user_fields(user.id, updates)
    updated = store.get_user_by_id(user.id)
    return {"message": "Google account linked.", "user": _user_profile(updated)}


@router.post("/google/unlink")
def unlink_google(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    verify_csrf(request)
    if not user.firebase_uid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google account is not linked.",
        )
    if not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Set an app password before unlinking Google so you can still sign in.",
        )
    store.update_user_fields(
        user.id, {"firebase_uid": None, "auth_provider": "local"}
    )
    updated = store.get_user_by_id(user.id)
    return {"message": "Google account unlinked.", "user": _user_profile(updated)}
