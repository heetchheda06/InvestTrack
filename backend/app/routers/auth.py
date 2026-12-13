import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from ..security import (
    COOKIE_SAMESITE,
    COOKIE_SECURE,
    CSRF_COOKIE_NAME,
    LOCKOUT_MINUTES,
    MAX_FAILED_ATTEMPTS,
    OTP_EXPIRY_MINUTES,
    PROFILE_UNLOCK_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SESSION_MINUTES,
    create_session_token,
    create_step_token,
    decode_session_token,
    decode_step_token,
    generate_otp,
    generate_recovery_codes,
    get_current_user,
    hash_secret,
    mask_email,
    mask_username,
    send_otp_email,
    validate_pin,
    validate_strong_password,
    verify_csrf,
    verify_firebase_id_token,
    verify_secret,
)
from ..store import get_store

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger("investtrack.auth")


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _client_key(request: Request) -> str:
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


def _record_failure(store, step: str, identifier: str) -> None:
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
    else:
        logger.warning(
            "Auth failure: step=%s identifier=%s count=%d",
            step,
            identifier,
            failed_count,
        )
    store.save_auth_attempt(step, identifier, failed_count, locked_until, now)


def _clear_failures(store, step: str, identifier: str) -> None:
    attempt = store.get_auth_attempt(step, identifier)
    if attempt and (attempt.failed_count > 0 or attempt.locked_until is not None):
        store.save_auth_attempt(step, identifier, 0, None, None)


def _issue_session_cookies(response: Response, user_id: int) -> str:
    session_jwt = create_session_token(user_id)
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
        max_age=SESSION_MINUTES * 60,
        path="/",
    )
    return csrf_token


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE_NAME, path="/", secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE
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

    norm_code = cleaned.upper()
    for rec in store.list_unused_recovery_codes(user.id):
        if verify_secret(norm_code, rec.code_hash):
            store.mark_recovery_code_used(rec.id, now)
            return True

    return False


# --- Schemas ---


class SetupRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=200)
    username: str = Field(..., min_length=3, max_length=80)
    password: str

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


class ForgotVerifyIdentityRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=200)
    code: str = Field(..., min_length=4, max_length=32)


class ResetPasswordRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=200)
    code: str = Field(..., min_length=4, max_length=32)
    new_password: str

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

    @field_validator("new_pin")
    @classmethod
    def check_pin(cls, v: str) -> str:
        validate_pin(v)
        return v


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def check_password(cls, v: str) -> str:
        validate_strong_password(v)
        return v


class ChangePinRequest(BaseModel):
    current_pin: str = Field(..., min_length=4, max_length=6)
    new_pin: str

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


def _user_profile(user) -> dict:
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


@router.get("/me")
def get_auth_status(request: Request, store=Depends(get_store)):
    if store.count_users() == 0:
        return {"authenticated": False, "needs_setup": True, "user": None}

    token = request.cookies.get(SESSION_COOKIE_NAME)
    payload = decode_session_token(token) if token else None
    if payload and payload.get("sub"):
        user = store.get_user_by_id(int(payload["sub"]))
        if user:
            return {
                "authenticated": True,
                "needs_setup": False,
                "csrf_token": request.cookies.get(CSRF_COOKIE_NAME, ""),
                "user": _user_profile(user),
            }
    return {"authenticated": False, "needs_setup": False, "user": None}


@router.post("/setup", status_code=status.HTTP_201_CREATED)
def setup_account(payload: SetupRequest, store=Depends(get_store)):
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
    if store.count_users() == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No account exists yet. Complete first-time setup.",
        )

    key = _client_key(request)
    _check_lockout(store, "step1", key)

    user = store.find_user_by_identifier(payload.identifier)
    valid = verify_secret(payload.password, user.password_hash if user else None)
    if not user or not valid:
        _record_failure(store, "step1", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    _clear_failures(store, "step1", key)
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
    csrf_token = _issue_session_cookies(response, user.id)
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
        _record_failure(store, "step3", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    _clear_failures(store, "step3", key)
    csrf_token = _issue_session_cookies(response, user.id)
    return {
        "authenticated": True,
        "csrf_token": csrf_token,
        "user": _user_profile(user),
    }


@router.post("/lock")
def lock_app(
    request: Request,
    response: Response,
    user=Depends(get_current_user),
):
    verify_csrf(request)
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
    _user=Depends(get_current_user),
):
    verify_csrf(request)
    _clear_session_cookies(response)
    return {"status": "logged_out"}


@router.post("/forgot/request-otp")
def request_otp(payload: ForgotOtpRequest, store=Depends(get_store)):
    user = store.find_user_by_identifier(payload.identifier)
    if user:
        otp = generate_otp()
        expires = _utc_now_naive() + timedelta(minutes=OTP_EXPIRY_MINUTES)
        store.create_otp(user.id, payload.purpose, hash_secret(otp), expires)
        try:
            send_otp_email(user.email, otp, payload.purpose)
        except Exception as exc:
            logger.error("Failed to send OTP email: %s", exc)

    return {
        "message": "If an account matches, a 6-digit verification code has been sent."
    }


@router.post("/forgot/verify-identity")
def forgot_verify_identity(
    payload: ForgotVerifyIdentityRequest,
    request: Request,
    store=Depends(get_store),
):
    key = _client_key(request)
    _check_lockout(store, "otp", key)

    user = store.find_user_by_identifier(payload.identifier)
    if not user or not _verify_and_consume_otp_or_recovery(
        store, user, payload.code, purpose="forgot_identity"
    ):
        _record_failure(store, "otp", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired verification code.",
        )

    _clear_failures(store, "otp", key)
    return {
        "email_hint": mask_email(user.email),
        "username_hint": mask_username(user.username),
    }


@router.post("/reset/password")
def reset_password(
    payload: ResetPasswordRequest, request: Request, store=Depends(get_store)
):
    key = _client_key(request)
    _check_lockout(store, "otp", key)

    user = store.find_user_by_identifier(payload.identifier)
    if not user or not _verify_and_consume_otp_or_recovery(
        store, user, payload.code, purpose="reset_password"
    ):
        _record_failure(store, "otp", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired verification code.",
        )

    _clear_failures(store, "otp", key)
    store.update_user_fields(user.id, {"password_hash": hash_secret(payload.new_password)})
    return {"message": "Password reset successfully. Please sign in."}


@router.post("/reset/pin")
def reset_pin(
    payload: ResetPinRequest, request: Request, store=Depends(get_store)
):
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
        _record_failure(store, "otp", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Verification failed.",
        )

    _clear_failures(store, "otp", key)
    store.update_user_fields(user.id, {"pin_hash": hash_secret(payload.new_pin)})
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
    store.update_user_fields(user.id, {"password_hash": hash_secret(payload.new_password)})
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
    store.update_user_fields(user.id, {"pin_hash": hash_secret(payload.new_pin)})
    return {"message": "PIN updated."}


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
