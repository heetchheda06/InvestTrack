import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuthAttempt, OtpCode, RecoveryCode, User
from ..security import (
    CSRF_COOKIE_NAME,
    LOCKOUT_MINUTES,
    MAX_FAILED_ATTEMPTS,
    OTP_EXPIRY_MINUTES,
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
    verify_secret,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger("investtrack.auth")


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "local"


def _check_lockout(db: Session, step: str, identifier: str) -> None:
    attempt = (
        db.query(AuthAttempt)
        .filter(AuthAttempt.step == step, AuthAttempt.identifier == identifier)
        .first()
    )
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
    # Lockout expired -> reset
    attempt.failed_count = 0
    attempt.locked_until = None
    db.commit()


def _record_failure(db: Session, step: str, identifier: str) -> None:
    now = _utc_now_naive()
    attempt = (
        db.query(AuthAttempt)
        .filter(AuthAttempt.step == step, AuthAttempt.identifier == identifier)
        .first()
    )
    if not attempt:
        attempt = AuthAttempt(
            step=step,
            identifier=identifier,
            failed_count=1,
            last_failed_at=now,
        )
        db.add(attempt)
    else:
        attempt.failed_count += 1
        attempt.last_failed_at = now

    if attempt.failed_count >= MAX_FAILED_ATTEMPTS:
        attempt.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        logger.warning("Auth lockout triggered: step=%s identifier=%s", step, identifier)
    else:
        logger.warning(
            "Auth failure: step=%s identifier=%s count=%d",
            step,
            identifier,
            attempt.failed_count,
        )
    db.commit()


def _clear_failures(db: Session, step: str, identifier: str) -> None:
    attempt = (
        db.query(AuthAttempt)
        .filter(AuthAttempt.step == step, AuthAttempt.identifier == identifier)
        .first()
    )
    if attempt and (attempt.failed_count > 0 or attempt.locked_until is not None):
        attempt.failed_count = 0
        attempt.locked_until = None
        db.commit()


def _issue_session_cookies(response: Response, user_id: int) -> str:
    session_jwt = create_session_token(user_id)
    csrf_token = secrets.token_urlsafe(32)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_jwt,
        httponly=True,
        samesite="lax",
        max_age=SESSION_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        samesite="lax",
        max_age=SESSION_MINUTES * 60,
        path="/",
    )
    return csrf_token


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


def _find_user_by_identifier(db: Session, identifier: str) -> Optional[User]:
    cleaned = identifier.strip().lower()
    return (
        db.query(User)
        .filter((User.email == cleaned) | (User.username == cleaned))
        .first()
    )


def _verify_and_consume_otp_or_recovery(
    db: Session, user: User, code: str, purpose: Optional[str] = None
) -> bool:
    now = _utc_now_naive()
    cleaned = code.strip()

    # Check active OTPs (newest first)
    otp_query = db.query(OtpCode).filter(
        OtpCode.user_id == user.id,
        OtpCode.used_at.is_(None),
        OtpCode.expires_at > now,
    )
    if purpose:
        otp_query = otp_query.filter(OtpCode.purpose == purpose)
    otps = otp_query.order_by(OtpCode.id.desc()).all()
    for otp_row in otps:
        if verify_secret(cleaned, otp_row.code_hash):
            otp_row.used_at = now
            db.commit()
            return True

    # Check recovery codes (case-insensitive normalized uppercase)
    norm_code = cleaned.upper()
    rec_codes = (
        db.query(RecoveryCode)
        .filter(RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None))
        .all()
    )
    for rec in rec_codes:
        if verify_secret(norm_code, rec.code_hash):
            rec.used_at = now
            db.commit()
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


# --- Routes ---


@router.get("/me")
def get_auth_status(request: Request, db: Session = Depends(get_db)):
    user_count = db.query(User).count()
    if user_count == 0:
        return {"authenticated": False, "needs_setup": True, "user": None}

    token = request.cookies.get(SESSION_COOKIE_NAME)
    payload = decode_session_token(token) if token else None
    if payload and payload.get("sub"):
        user = db.query(User).filter(User.id == int(payload["sub"])).first()
        if user:
            return {
                "authenticated": True,
                "needs_setup": False,
                "user": {
                    "id": user.id,
                    "name": user.name,
                    "email": mask_email(user.email),
                    "username": user.username,
                },
            }
    return {"authenticated": False, "needs_setup": False, "user": None}


@router.post("/setup", status_code=status.HTTP_201_CREATED)
def setup_account(payload: SetupRequest, db: Session = Depends(get_db)):
    if db.query(User).count() > 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account already exists. Please sign in.",
        )

    user = User(
        name=payload.name.strip(),
        email=payload.email,
        username=payload.username,
        password_hash=hash_secret(payload.password),
        pin_hash=None,
    )
    db.add(user)
    db.flush()

    recovery_codes = generate_recovery_codes(8)
    for code in recovery_codes:
        db.add(RecoveryCode(user_id=user.id, code_hash=hash_secret(code)))
    db.commit()

    step_token = create_step_token(user.id, "step1_done", needs_pin_setup=True)
    return {
        "status": "pin_setup_required",
        "step_token": step_token,
        "recovery_codes": recovery_codes,
    }


@router.post("/step1")
def login_step1(payload: Step1Request, request: Request, db: Session = Depends(get_db)):
    if db.query(User).count() == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No account exists yet. Complete first-time setup.",
        )

    key = _client_key(request)
    _check_lockout(db, "step1", key)

    user = _find_user_by_identifier(db, payload.identifier)
    # Always run password hash check to keep timing uniform
    valid = verify_secret(payload.password, user.password_hash if user else None)
    if not user or not valid:
        _record_failure(db, "step1", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    _clear_failures(db, "step1", key)
    needs_pin_setup = user.pin_hash is None
    step_token = create_step_token(
        user.id, "step1_done", needs_pin_setup=needs_pin_setup
    )
    return {
        "status": "pin_setup_required" if needs_pin_setup else "pin_required",
        "step_token": step_token,
    }


@router.post("/step2/set-pin")
def login_step2_set_pin(
    payload: Step2SetPinRequest, db: Session = Depends(get_db)
):
    token_data = decode_step_token(payload.step_token, expected_step="step1_done")
    user = db.query(User).filter(User.id == int(token_data["sub"])).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session.")
    if user.pin_hash is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PIN is already configured.",
        )
    if payload.pin != payload.confirm_pin:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="PINs do not match.",
        )

    user.pin_hash = hash_secret(payload.pin)
    db.commit()

    next_token = create_step_token(user.id, "step2_done")
    return {"status": "password_confirm_required", "step_token": next_token}


@router.post("/step2/verify-pin")
def login_step2_verify_pin(
    payload: Step2VerifyPinRequest, request: Request, db: Session = Depends(get_db)
):
    token_data = decode_step_token(payload.step_token, expected_step="step1_done")
    key = _client_key(request)
    _check_lockout(db, "step2", key)

    user = db.query(User).filter(User.id == int(token_data["sub"])).first()
    if not user or not user.pin_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PIN not set up yet.",
        )

    if not verify_secret(payload.pin, user.pin_hash):
        _record_failure(db, "step2", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect PIN.",
        )

    _clear_failures(db, "step2", key)
    next_token = create_step_token(user.id, "step2_done")
    return {"status": "password_confirm_required", "step_token": next_token}


@router.post("/step3")
def login_step3_verify_password(
    payload: Step3Request,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    token_data = decode_step_token(payload.step_token, expected_step="step2_done")
    key = _client_key(request)
    _check_lockout(db, "step3", key)

    user = db.query(User).filter(User.id == int(token_data["sub"])).first()
    if not user or not verify_secret(payload.password, user.password_hash):
        _record_failure(db, "step3", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    _clear_failures(db, "step3", key)
    _issue_session_cookies(response, user.id)
    return {
        "authenticated": True,
        "user": {
            "id": user.id,
            "name": user.name,
            "email": mask_email(user.email),
            "username": user.username,
        },
    }


@router.post("/lock")
def lock_app(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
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
    _user: User = Depends(get_current_user),
):
    verify_csrf(request)
    _clear_session_cookies(response)
    return {"status": "logged_out"}


@router.post("/forgot/request-otp")
def request_otp(payload: ForgotOtpRequest, db: Session = Depends(get_db)):
    user = _find_user_by_identifier(db, payload.identifier)
    if user:
        otp = generate_otp()
        expires = _utc_now_naive() + timedelta(minutes=OTP_EXPIRY_MINUTES)
        db.add(
            OtpCode(
                user_id=user.id,
                purpose=payload.purpose,
                code_hash=hash_secret(otp),
                expires_at=expires,
            )
        )
        db.commit()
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
    db: Session = Depends(get_db),
):
    key = _client_key(request)
    _check_lockout(db, "otp", key)

    user = _find_user_by_identifier(db, payload.identifier)
    if not user or not _verify_and_consume_otp_or_recovery(
        db, user, payload.code, purpose="forgot_identity"
    ):
        _record_failure(db, "otp", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired verification code.",
        )

    _clear_failures(db, "otp", key)
    return {
        "email_hint": mask_email(user.email),
        "username_hint": mask_username(user.username),
    }


@router.post("/reset/password")
def reset_password(
    payload: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)
):
    key = _client_key(request)
    _check_lockout(db, "otp", key)

    user = _find_user_by_identifier(db, payload.identifier)
    if not user or not _verify_and_consume_otp_or_recovery(
        db, user, payload.code, purpose="reset_password"
    ):
        _record_failure(db, "otp", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired verification code.",
        )

    _clear_failures(db, "otp", key)
    user.password_hash = hash_secret(payload.new_password)
    db.commit()
    return {"message": "Password reset successfully. Please sign in."}


@router.post("/reset/pin")
def reset_pin(
    payload: ResetPinRequest, request: Request, db: Session = Depends(get_db)
):
    key = _client_key(request)
    _check_lockout(db, "otp", key)

    user = _find_user_by_identifier(db, payload.identifier)
    verified = False
    if user:
        if payload.verification_type == "password":
            verified = verify_secret(payload.credential, user.password_hash)
        else:
            verified = _verify_and_consume_otp_or_recovery(
                db, user, payload.credential, purpose="reset_pin"
            )

    if not user or not verified:
        _record_failure(db, "otp", key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Verification failed.",
        )

    _clear_failures(db, "otp", key)
    user.pin_hash = hash_secret(payload.new_pin)
    db.commit()
    return {"message": "PIN reset successfully."}


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf(request)
    if not verify_secret(payload.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )
    user.password_hash = hash_secret(payload.new_password)
    db.commit()
    return {"message": "Password updated."}


@router.post("/change-pin")
def change_pin(
    payload: ChangePinRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf(request)
    if not user.pin_hash or not verify_secret(payload.current_pin, user.pin_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current PIN is incorrect.",
        )
    user.pin_hash = hash_secret(payload.new_pin)
    db.commit()
    return {"message": "PIN updated."}
