from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Optional

import httpx
import jwt
import pyotp
import qrcode
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from fastapi import Depends, HTTPException, Request, status

from .database import BASE_DIR
from .store import get_store

logger = logging.getLogger("investtrack.security")

_ph = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)

SESSION_COOKIE_NAME = os.getenv("INVESTTRACK_SESSION_COOKIE", "investtrack_session")
REFRESH_COOKIE_NAME = os.getenv("INVESTTRACK_REFRESH_COOKIE", "investtrack_refresh")
CSRF_COOKIE_NAME = os.getenv("INVESTTRACK_CSRF_COOKIE", "investtrack_csrf")
DEVICE_COOKIE_NAME = os.getenv("INVESTTRACK_DEVICE_COOKIE", "investtrack_device_id")
DEVICE_COOKIE_DAYS = 365
PROFILE_UNLOCK_COOKIE_NAME = "investtrack_profile_unlocks"
COOKIE_SECURE = os.getenv("INVESTTRACK_COOKIE_SECURE", "false").lower() == "true"
COOKIE_SAMESITE = os.getenv("INVESTTRACK_COOKIE_SAMESITE", "none" if COOKIE_SECURE else "strict")
SESSION_MINUTES = 15
REFRESH_DAYS = 7
STEP_TOKEN_MINUTES = 5
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
OTP_EXPIRY_MINUTES = 10


def _load_secret_key() -> str:
    env_key = os.getenv("INVESTTRACK_SECRET_KEY") or os.getenv("SECRET_KEY")
    if env_key and len(env_key) >= 16:
        return env_key
    logger.warning(
        "INVESTTRACK_SECRET_KEY / SECRET_KEY not set; sessions will not survive ephemeral disk restarts."
    )
    secret_file = os.path.join(BASE_DIR, ".secret_key")
    if os.path.isfile(secret_file):
        with open(secret_file, "r", encoding="utf-8") as f:
            val = f.read().strip()
            if val:
                return val
    generated = secrets.token_urlsafe(48)
    try:
        with open(secret_file, "w", encoding="utf-8") as f:
            f.write(generated)
    except OSError:
        pass
    return generated


SECRET_KEY = _load_secret_key()
JWT_ALGORITHM = "HS256"


def hash_secret(plain: str) -> str:
    return _ph.hash(plain)


def verify_secret(plain: str, hashed: Optional[str]) -> bool:
    if not hashed or not plain:
        return False
    try:
        return _ph.verify(hashed, plain)
    except (VerifyMismatchError, Exception):
        return False


def validate_strong_password(password: str) -> None:
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters long.")
    if not re.search(r"[A-Z]", password):
        raise ValueError("Password must include at least one uppercase letter.")
    if not re.search(r"[a-z]", password):
        raise ValueError("Password must include at least one lowercase letter.")
    if not re.search(r"\d", password):
        raise ValueError("Password must include at least one number.")
    if not re.search(r"[^A-Za-z0-9]", password):
        raise ValueError("Password must include at least one symbol.")


def validate_pin(pin: str) -> None:
    if not re.fullmatch(r"\d{4,6}", pin):
        raise ValueError("PIN must be 4 to 6 digits.")
    if len(set(pin)) == 1:
        raise ValueError("PIN cannot be all identical digits.")
    # Reject ascending or descending sequences like 1234, 4321, 123456
    diffs = [int(pin[i + 1]) - int(pin[i]) for i in range(len(pin) - 1)]
    if all(d == 1 for d in diffs) or all(d == -1 for d in diffs):
        raise ValueError("PIN cannot be sequential digits (e.g. 1234 or 4321).")
    # Reject repeating 2-digit patterns like 1212, 0101
    if len(pin) % 2 == 0 and pin == pin[:2] * (len(pin) // 2):
        raise ValueError("PIN is too predictable (repeating pattern).")


def generate_recovery_codes(count: int = 8) -> list[str]:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes = []
    for _ in range(count):
        part1 = "".join(secrets.choice(alphabet) for _ in range(4))
        part2 = "".join(secrets.choice(alphabet) for _ in range(4))
        codes.append(f"{part1}-{part2}")
    return codes


def generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def mask_email(email: str) -> str:
    if "@" not in email:
        return mask_username(email)
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "***"
    else:
        masked_local = local[:2] + "***"
    return f"{masked_local}@{domain}"


def mask_username(username: str) -> str:
    if len(username) <= 2:
        return username[0] + "***"
    return username[:2] + "***"


def create_step_token(user_id: int, step: str, needs_pin_setup: bool = False) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "step": step,
        "needs_pin_setup": needs_pin_setup,
        "iat": now,
        "exp": now + timedelta(minutes=STEP_TOKEN_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_step_token(token: str, expected_step: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Login step expired. Please start again.",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid step token.",
        )
    if payload.get("step") != expected_step:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid login step order.",
        )
    return payload


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def parse_device_info(user_agent: Optional[str]) -> str:
    ua = (user_agent or "").strip()
    if not ua:
        return "Unknown device"
    browser = "Browser"
    for name, pat in (
        ("Edge", r"Edg/"),
        ("Chrome", r"Chrome/"),
        ("Firefox", r"Firefox/"),
        ("Safari", r"Safari/"),
        ("Mobile App", r"okhttp|CFNetwork|Dalvik"),
    ):
        if re.search(pat, ua):
            browser = name
            break
    os_name = "Unknown OS"
    for name, pat in (
        ("Windows", r"Windows"),
        ("macOS", r"Macintosh|Mac OS X"),
        ("Android", r"Android"),
        ("iOS", r"iPhone|iPad"),
        ("Linux", r"Linux"),
    ):
        if re.search(pat, ua):
            os_name = name
            break
    return f"{browser} on {os_name}"


def mask_ip(ip: Optional[str]) -> str:
    if not ip:
        return "unknown"
    if "." in ip:
        parts = ip.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.xxx.xxx"
    if ":" in ip:
        parts = ip.split(":")
        return ":".join(parts[:3]) + ":xxxx"
    return "masked"


def create_session_token(user_id: int, session_id: Optional[str] = None) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "step": "authenticated",
        "iat": now,
        "exp": now + timedelta(minutes=SESSION_MINUTES),
    }
    if session_id:
        payload["sid"] = session_id
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def create_refresh_jwt(
    user_id: int, session_id: str, family_id: str, raw_secret: str
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "sid": session_id,
        "fid": family_id,
        "jti": raw_secret,
        "step": "refresh",
        "iat": now,
        "exp": now + timedelta(days=REFRESH_DAYS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_refresh_jwt(token: str) -> Optional[dict[str, Any]]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
        if payload.get("step") != "refresh" or not payload.get("sid") or not payload.get("fid"):
            return None
        return payload
    except jwt.InvalidTokenError:
        return None


def decode_session_token(token: str) -> Optional[dict[str, Any]]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
        if payload.get("step") != "authenticated":
            return None
        return payload
    except jwt.InvalidTokenError:
        return None


def format_ist_datetime(dt: Optional[datetime]) -> Optional[str]:
    """Format a UTC (naive or aware) datetime into IST: '19-Dec-2026, 11:33 AM IST'."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_IST).strftime("%d-%b-%Y, %I:%M %p IST")


def create_revoke_all_email_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "step": "revoke_all_email",
        "iat": now,
        "exp": now + timedelta(hours=24),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_revoke_all_email_token(token: str) -> Optional[int]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
        if payload.get("step") != "revoke_all_email" or not payload.get("sub"):
            return None
        return int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None


def get_current_user(
    request: Request, store=Depends(get_store)
):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Please sign in to continue.",
        )
    payload = decode_session_token(token)
    if not payload or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="You've been signed out for safety. Please sign in again.",
        )
    sid = payload.get("sid")
    if sid:
        sess = store.get_session(sid)
        if not sess or sess.revoked:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="You've been signed out for safety. Please sign in again.",
            )
        request.state.session_id = sid
        request.state.device_id = getattr(sess, "device_id", None)
    user = store.get_user_by_id(int(payload["sub"]))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="You've been signed out for safety. Please sign in again.",
        )
    return user


def verify_csrf(request: Request) -> None:
    cookie_csrf = request.cookies.get(CSRF_COOKIE_NAME)
    header_csrf = request.headers.get("X-CSRF-Token")
    if not cookie_csrf or not header_csrf or not secrets.compare_digest(
        cookie_csrf, header_csrf
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed.",
        )


def require_authenticated_session(
    request: Request, user=Depends(get_current_user)
):
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        verify_csrf(request)
    return user


def create_profile_unlocks_token(user_id: int, unlocked_ids: set[int]) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "step": "profile_unlocks",
        "unlocked": sorted(unlocked_ids),
        "iat": now,
        "exp": now + timedelta(minutes=SESSION_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def get_unlocked_profile_ids(request: Request, user_id: int) -> set[int]:
    token = request.cookies.get(PROFILE_UNLOCK_COOKIE_NAME)
    if not token:
        return set()
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
        if payload.get("step") != "profile_unlocks" or str(payload.get("sub")) != str(user_id):
            return set()
        return {int(x) for x in payload.get("unlocked", [])}
    except Exception:
        return set()


def get_active_profile(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    raw_pid = request.headers.get("X-Profile-Id") or request.query_params.get("profile_id")
    if raw_pid:
        try:
            pid = int(raw_pid)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid X-Profile-Id header.",
            )
        profile = store.get_profile(pid, owner_user_id=user.id)
        if not profile:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Profile not found.",
            )
    else:
        profile = store.ensure_default_profile(user.id, getattr(user, "name", "Self"))

    if getattr(profile, "pin_hash", None):
        unlocked = get_unlocked_profile_ids(request, user.id)
        if profile.id not in unlocked:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Profile is locked. Enter PIN to unlock.",
                headers={"X-Profile-Locked": "true"},
            )
    return profile


_IST = timezone(timedelta(hours=5, minutes=30))
_EMAIL_RATE_BUCKETS: dict[str, list[float]] = {}
_EMAIL_RATE_LOCK = threading.Lock()


def _allow_outgoing_email(to_email: str, event_type: str, max_per_hour: int = 5) -> bool:
    key = f"{to_email.strip().lower()}::{event_type}"
    now = time.time()
    with _EMAIL_RATE_LOCK:
        stamps = [t for t in _EMAIL_RATE_BUCKETS.get(key, []) if now - t < 3600.0]
        if len(stamps) >= max_per_hour:
            _EMAIL_RATE_BUCKETS[key] = stamps
            return False
        stamps.append(now)
        _EMAIL_RATE_BUCKETS[key] = stamps
        return True


def _smtp_send_message(msg: EmailMessage) -> None:
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASSWORD", "")
    ctx = ssl.create_default_context()
    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
        server.ehlo()
        server.starttls(context=ctx)
        server.ehlo()
        if smtp_user:
            server.login(smtp_user, smtp_pass)
        server.send_message(msg)


def send_otp_email(to_email: str, otp: str, purpose: str) -> None:
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    if not smtp_host:
        if os.getenv("INVESTTRACK_ENV", "").lower() != "production":
            print(f"[DEV OTP] Purpose={purpose} To={mask_email(to_email)} Code={otp} (valid {OTP_EXPIRY_MINUTES}m)")
        return

    if not _allow_outgoing_email(to_email, f"otp:{purpose}"):
        logger.warning("Email rate limit reached for OTP (%s)", mask_email(to_email))
        return

    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_from = os.getenv("SMTP_FROM", smtp_user or "noreply@investtrack.local")
    ist_now = datetime.now(_IST).strftime("%d-%b-%Y, %I:%M %p IST")

    msg = EmailMessage()
    msg["Subject"] = "Your InvestTrack verification code"
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg.set_content(
        f"Your InvestTrack 6-digit verification code is: {otp}\n\n"
        f"Sent at: {ist_now}\n"
        f"This code works once and expires in {OTP_EXPIRY_MINUTES} minutes.\n\n"
        f"This wasn't me? Open InvestTrack, sign out everywhere under Settings, and change your password and PIN right away."
    )

    last_exc: Optional[Exception] = None
    for attempt in range(2):
        try:
            _smtp_send_message(msg)
            return
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.3)
    logger.warning("Failed to send OTP email after retry: %s", type(last_exc).__name__)
    raise last_exc


def send_security_alert_email(
    to_email: str,
    event_title: str,
    details: str,
    device_info: Optional[str] = None,
    user_id: Optional[int] = None,
    async_send: bool = True,
    raise_on_error: bool = False,
) -> bool:
    """Send a security alert via Brevo/free SMTP with STARTTLS, retry once, and 5/hr rate limit."""
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    if not smtp_host:
        logger.warning(
            "SMTP_HOST not configured; skipping security alert email (%s for %s)",
            event_title,
            mask_email(to_email),
        )
        return False

    if not _allow_outgoing_email(to_email, f"alert:{event_title}"):
        logger.warning("Outgoing email rate limit reached for %s (%s)", mask_email(to_email), event_title)
        return False

    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_from = os.getenv("SMTP_FROM", smtp_user or "noreply@investtrack.local")
    ist_now = datetime.now(_IST).strftime("%d-%b-%Y, %I:%M %p IST")

    msg = EmailMessage()
    msg["Subject"] = f"InvestTrack Alert: {event_title}"
    msg["From"] = smtp_from
    msg["To"] = to_email
    device_line = f"Device / Browser: {device_info}\n" if device_info else ""
    msg.set_content(
        f"Account Alert: {event_title}\n\n"
        f"{details}\n"
        f"{device_line}"
        f"Time (IST): {ist_now}\n\n"
        f"This wasn't me? Open InvestTrack, go to Settings -> Where you're signed in, click 'Sign out everywhere', and change your password and PIN right away."
    )

    def _deliver() -> bool:
        last_exc: Optional[Exception] = None
        for attempt in range(2):
            try:
                _smtp_send_message(msg)
                return True
            except Exception as exc:
                last_exc = exc
                if attempt == 0:
                    time.sleep(0.3)
        logger.warning("Security alert email failed after retry (%s): %s", event_title, type(last_exc).__name__)
        if user_id is not None:
            try:
                from .database import SessionLocal
                from .store import MongoStore, SQLStore
                if os.getenv("MONGODB_URI"):
                    MongoStore().add_audit_log(
                        user_id,
                        "email_delivery_failed",
                        details=f"Failed to deliver '{event_title}' alert",
                        result="failed",
                    )
                else:
                    db = SessionLocal()
                    try:
                        SQLStore(db).add_audit_log(
                            user_id,
                            "email_delivery_failed",
                            details=f"Failed to deliver '{event_title}' alert",
                            result="failed",
                        )
                    finally:
                        db.close()
            except Exception:
                pass
        if raise_on_error and last_exc is not None:
            raise last_exc
        return False

    if async_send and not raise_on_error:
        threading.Thread(target=_deliver, daemon=True).start()
        return True
    return _deliver()


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def build_totp_uri_and_qr(secret: str, email: str) -> tuple[str, str]:
    uri = pyotp.totp.TOTP(secret).provisioning_uri(name=email, issuer_name="InvestTrack")
    img = qrcode.make(uri)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return uri, f"data:image/png;base64,{b64}"


def verify_totp_code(secret: Optional[str], code: str) -> bool:
    if not secret or not code:
        return False
    cleaned = re.sub(r"\s+", "", code)
    if not re.fullmatch(r"\d{6}", cleaned):
        return False
    return bool(pyotp.TOTP(secret).verify(cleaned, valid_window=1))


_USED_TURNSTILE_TOKENS: dict[str, float] = {}


def _is_reliable_public_ip(ip_str: Optional[str]) -> bool:
    if not ip_str:
        return False
    try:
        ip = ipaddress.ip_address(ip_str.strip())
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast)
    except ValueError:
        return False


def verify_turnstile_token(
    token: Optional[str],
    remote_ip: Optional[str] = None,
    request: Optional[Request] = None,
) -> None:
    secret = os.getenv("TURNSTILE_SECRET_KEY", "").strip()
    env_name = (os.getenv("ENV") or os.getenv("INVESTTRACK_ENV") or "").strip().lower()
    is_dev = env_name == "development"
    is_prod = env_name == "production" or os.getenv("REQUIRE_MONGODB", "false").lower() == "true"
    required = (not is_dev) and (is_prod or os.getenv("TURNSTILE_REQUIRED", "false").lower() == "true")
    req_id = getattr(getattr(request, "state", None), "request_id", None) or "-"
    route_path = getattr(getattr(request, "url", None), "path", None) or "-"

    if not secret:
        if required:
            logger.error(
                "TURNSTILE_SECRET_KEY is missing in production [request_id=%s route=%s]; refusing request.",
                req_id,
                route_path,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Verification failed, please try again",
            )
        return
    if not token or not token.strip():
        logger.warning(
            "Turnstile siteverify failed: error-codes=['missing-input-response'] [request_id=%s route=%s]",
            req_id,
            route_path,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification failed, please try again",
        )
    tok = token.strip()
    now = time.time()
    # Prune expired tokens and reject replayed tokens
    for k in [k for k, exp in _USED_TURNSTILE_TOKENS.items() if exp < now]:
        _USED_TURNSTILE_TOKENS.pop(k, None)
    tok_hash = hash_token(tok)
    if tok_hash in _USED_TURNSTILE_TOKENS:
        logger.warning(
            "Turnstile siteverify failed: error-codes=['timeout-or-duplicate'] [request_id=%s route=%s]",
            req_id,
            route_path,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verification failed, please try again",
        )

    payload: dict[str, Any] = {"secret": secret, "response": tok}
    if _is_reliable_public_ip(remote_ip):
        payload["remoteip"] = remote_ip.strip()
    try:
        resp = httpx.post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data=payload,
            timeout=5.0,
        )
        data = resp.json() if resp.status_code == 200 else {}
    except Exception as exc:
        logger.warning(
            "Turnstile verification request failed: %s [request_id=%s route=%s]",
            type(exc).__name__,
            req_id,
            route_path,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Verification failed, please try again",
        )
    if not data.get("success"):
        error_codes = data.get("error-codes") or ["verification-failed"]
        logger.warning(
            "Turnstile siteverify failed: error-codes=%s [request_id=%s route=%s]",
            error_codes,
            req_id,
            route_path,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verification failed, please try again",
        )

    returned_host = (data.get("hostname") or "").strip().lower()
    if returned_host:
        env_hosts = os.getenv("TURNSTILE_ALLOWED_HOSTNAMES", "")
        allowed_hosts = (
            {h.strip().lower() for h in env_hosts.split(",") if h.strip()}
            if env_hosts.strip()
            else {"investtrack-3a015.web.app", "investtrack-3a015.firebaseapp.com", "localhost", "127.0.0.1"}
        )
        if secret.startswith("1x00000000000000000000"):
            allowed_hosts.add("example.com")
        if returned_host not in allowed_hosts:
            logger.warning(
                "Turnstile hostname mismatch: hostname=%s [request_id=%s route=%s]",
                returned_host,
                req_id,
                route_path,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Verification failed, please try again",
            )

    _USED_TURNSTILE_TOKENS[tok_hash] = now + 300.0


def validate_bot_filters(
    honeypot: Optional[str], form_started_at: Optional[float], min_seconds: float = 1.2
) -> None:
    if honeypot and honeypot.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Request rejected by security filter.",
        )
    if form_started_at is not None and form_started_at > 0:
        # Accept milliseconds or seconds epoch
        started_sec = form_started_at / 1000.0 if form_started_at > 1e12 else form_started_at
        elapsed = time.time() - started_sec
        if 0 <= elapsed < min_seconds:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please take a moment before submitting.",
            )


def _derive_backup_key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=390_000,
    )
    return kdf.derive(password.encode("utf-8"))


def encrypt_backup_bytes(plaintext: bytes, password: str) -> bytes:
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    key = _derive_backup_key(password, salt)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext, None)
    envelope = {
        "format": "investtrack-encrypted-backup",
        "version": 1,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }
    return json.dumps(envelope).encode("utf-8")


def decrypt_backup_bytes(encrypted_bytes: bytes, password: str) -> bytes:
    try:
        envelope = json.loads(encrypted_bytes.decode("utf-8"))
        if envelope.get("format") != "investtrack-encrypted-backup":
            raise ValueError("Unsupported backup format.")
        salt = base64.b64decode(envelope["salt"])
        nonce = base64.b64decode(envelope["nonce"])
        ciphertext = base64.b64decode(envelope["ciphertext"])
        key = _derive_backup_key(password, salt)
        aesgcm = AESGCM(key)
        return aesgcm.decrypt(nonce, ciphertext, None)
    except Exception as exc:
        raise ValueError(f"Unable to decrypt backup (wrong password or corrupted file): {exc}")


_firebase_app = None


def _get_firebase_app():
    global _firebase_app
    if _firebase_app is not None:
        return _firebase_app

    import firebase_admin
    from firebase_admin import credentials

    if firebase_admin._apps:
        _firebase_app = firebase_admin.get_app()
        return _firebase_app

    sa_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
    sa_path = os.getenv("FIREBASE_SERVICE_ACCOUNT_PATH")
    project_id = os.getenv("FIREBASE_PROJECT_ID", "investtrack-3a015")

    if sa_json:
        cred = credentials.Certificate(json.loads(sa_json))
        _firebase_app = firebase_admin.initialize_app(cred)
    elif sa_path and os.path.isfile(sa_path):
        cred = credentials.Certificate(sa_path)
        _firebase_app = firebase_admin.initialize_app(cred)
    else:
        _firebase_app = firebase_admin.initialize_app(options={"projectId": project_id})
    return _firebase_app


def verify_firebase_id_token(id_token: str) -> dict[str, Any]:
    """
    Verify a Firebase ID token on the server.
    Uses firebase-admin when a service account is configured, and falls back to
    google.oauth2.id_token.verify_firebase_token (public certs) otherwise.
    Ensures valid signature, non-expired, matching project audience, and email_verified=True.
    """
    project_id = os.getenv("FIREBASE_PROJECT_ID", "investtrack-3a015")
    has_service_account = bool(
        os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
        or (os.getenv("FIREBASE_SERVICE_ACCOUNT_PATH") and os.path.isfile(os.getenv("FIREBASE_SERVICE_ACCOUNT_PATH", "")))
    )

    try:
        if has_service_account:
            from firebase_admin import auth as fb_auth

            app = _get_firebase_app()
            decoded = fb_auth.verify_id_token(id_token, app=app, clock_skew_seconds=10)
        else:
            from google.auth.transport import requests as google_requests
            from google.oauth2 import id_token as google_id_token

            decoded = google_id_token.verify_firebase_token(
                id_token,
                google_requests.Request(),
                audience=project_id,
                clock_skew_in_seconds=10,
            )
            if isinstance(decoded, dict) and not decoded.get("uid"):
                decoded["uid"] = decoded.get("sub") or decoded.get("user_id")
    except Exception as exc:
        logger.warning("Firebase ID token verification failed: %s: %s", type(exc).__name__, exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Google sign-in token.",
        )

    expected_project = os.getenv("FIREBASE_PROJECT_ID")
    if expected_project and decoded.get("aud") != expected_project:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token audience mismatch.",
        )

    if not decoded.get("email_verified"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google account email is not verified.",
        )

    if not decoded.get("email") or not decoded.get("uid"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incomplete Google account profile.",
        )

    return decoded
