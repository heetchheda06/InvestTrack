import json
import logging
import os
import signal
import time
import uuid
from contextlib import asynccontextmanager
from typing import Optional

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import event, text

from .crypto import validate_no_nosql_operators

from .database import Base, SessionLocal, engine
from .routers import (
    alerts,
    auth,
    data,
    family,
    investments,
    portfolio,
    profiles,
    smart_import,
    transactions,
)
from .security import require_authenticated_session
from .store import MongoStore, SQLStore, close_mongo, ping_mongo

logger = logging.getLogger("investtrack.app")


def _get_memory_mb() -> float:
    try:
        import resource

        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux returns KB; macOS returns bytes
        return round(rss / (1024.0 * 1024.0) if rss > 10_000_000 else rss / 1024.0, 2)
    except Exception:
        return 0.0


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record):
    if engine.dialect.name == "sqlite":
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _ensure_sqlite_columns():
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(investments)")).fetchall()
        }
        if "premium_amount" not in cols:
            conn.execute(text("ALTER TABLE investments ADD COLUMN premium_amount FLOAT"))
        if "status" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE investments ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active'"
                )
            )
        new_inv_cols = {
            "folio_number": "VARCHAR(80)",
            "invested_amount": "FLOAT",
            "sip_status": "VARCHAR(20)",
            "sip_amount": "FLOAT",
            "sip_frequency": "VARCHAR(20)",
            "sip_day": "INTEGER",
            "sip_start_date": "DATE",
            "sip_end_date": "DATE",
            "sip_stop_date": "DATE",
            "units_held_manual": "FLOAT",
            "fd_number": "VARCHAR(80)",
            "principal_amount": "FLOAT",
            "tenure_years": "INTEGER",
            "tenure_months": "INTEGER",
            "tenure_days": "INTEGER",
            "tenure_value": "INTEGER",
            "tenure_unit": "VARCHAR(20)",
            "compounding_frequency": "VARCHAR(30)",
            "fd_calc_method": "VARCHAR(30)",
            "fd_day_count_basis": "VARCHAR(20)",
            "fd_rounding_mode": "VARCHAR(20)",
            "maturity_amount": "FLOAT",
            "maturity_amount_is_manual": "BOOLEAN NOT NULL DEFAULT 0",
            "tds_note": "VARCHAR(500)",
            "import_batch_id": "VARCHAR(64)",
            "premium_due_months_json": "TEXT",
            "premium_due_day": "INTEGER",
            "premium_paid_up_to": "DATE",
            "premium_manual_total": "FLOAT",
            "premium_overrides_json": "TEXT",
        }
        for col_name, col_type in new_inv_cols.items():
            if col_name not in cols:
                conn.execute(
                    text(f"ALTER TABLE investments ADD COLUMN {col_name} {col_type}")
                )
        tx_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(transactions)")).fetchall()
        }
        if tx_cols and "import_batch_id" not in tx_cols:
            conn.execute(text("ALTER TABLE transactions ADD COLUMN import_batch_id VARCHAR(64)"))
        for tbl in ("investments", "transactions", "alert_states", "import_jobs", "import_items"):
            t_cols = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({tbl})")).fetchall()
            }
            if t_cols and "profile_id" not in t_cols:
                conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN profile_id INTEGER"))
        user_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()
        }
        if user_cols:
            if "auth_provider" not in user_cols:
                conn.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN auth_provider VARCHAR(30) NOT NULL DEFAULT 'local'"
                    )
                )
            if "firebase_uid" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN firebase_uid VARCHAR(128)"))
            if "avatar_url" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN avatar_url VARCHAR(500)"))
            for legacy_totp_col in (
                "totp_enabled",
                "totp_secret_enc",
                "totp_pending_secret_enc",
                "totp_backup_codes_json",
            ):
                if legacy_totp_col in user_cols:
                    try:
                        conn.execute(text(f"ALTER TABLE users DROP COLUMN {legacy_totp_col}"))
                    except Exception:
                        conn.execute(
                            text(
                                f"UPDATE users SET {legacy_totp_col} = "
                                + ("0" if legacy_totp_col == "totp_enabled" else "NULL")
                            )
                        )
            if "pending_deletion_at" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN pending_deletion_at DATETIME"))
            if "hide_amounts_auto_seconds" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN hide_amounts_auto_seconds INTEGER NOT NULL DEFAULT 60"))
            if "pin_to_reveal_amounts" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN pin_to_reveal_amounts BOOLEAN NOT NULL DEFAULT 0"))
            if "also_hide_percentages" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN also_hide_percentages BOOLEAN NOT NULL DEFAULT 0"))
            if "include_insurance_in_invested" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN include_insurance_in_invested BOOLEAN NOT NULL DEFAULT 0"))
            if "reminder_start_days" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_start_days INTEGER NOT NULL DEFAULT 10"))
            if "reminder_repeat_days" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_repeat_days INTEGER NOT NULL DEFAULT 2"))
            if "reminder_lic_enabled" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_lic_enabled BOOLEAN NOT NULL DEFAULT 1"))
            if "reminder_fd_enabled" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_fd_enabled BOOLEAN NOT NULL DEFAULT 1"))
            if "reminder_other_enabled" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_other_enabled BOOLEAN NOT NULL DEFAULT 1"))
            if "reminder_sip_enabled" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_sip_enabled BOOLEAN NOT NULL DEFAULT 1"))
            if "reminder_email_enabled" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_email_enabled BOOLEAN NOT NULL DEFAULT 0"))
            if "reminder_email_time" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_email_time VARCHAR(10) NOT NULL DEFAULT '09:00'"))
            if "reminder_last_email_date" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN reminder_last_email_date DATE"))
            if "date_of_birth_enc" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN date_of_birth_enc TEXT"))
            if "export_secret_word_enc" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN export_secret_word_enc TEXT"))
            if "pending_email" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN pending_email VARCHAR(200)"))
            if "pending_email_code_hash" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN pending_email_code_hash VARCHAR(255)"))
            if "pending_email_expires_at" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN pending_email_expires_at DATETIME"))
            if "pending_email_attempts" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN pending_email_attempts INTEGER NOT NULL DEFAULT 0"))
            if "email_revert_token_hash" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN email_revert_token_hash VARCHAR(255)"))
            if "email_revert_old_email" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN email_revert_old_email VARCHAR(200)"))
            if "email_revert_expires_at" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN email_revert_expires_at DATETIME"))
            if "profile_last_changed_at" not in user_cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN profile_last_changed_at DATETIME"))

        alert_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(alert_states)")).fetchall()
        }
        if alert_cols:
            if "target_date" not in alert_cols:
                conn.execute(text("ALTER TABLE alert_states ADD COLUMN target_date DATE"))
            if "last_emailed_date" not in alert_cols:
                conn.execute(text("ALTER TABLE alert_states ADD COLUMN last_emailed_date DATE"))

        audit_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(audit_logs)")).fetchall()
        }
        if audit_cols:
            if "device_info" not in audit_cols:
                conn.execute(text("ALTER TABLE audit_logs ADD COLUMN device_info VARCHAR(200)"))
            if "result" not in audit_cols:
                conn.execute(text("ALTER TABLE audit_logs ADD COLUMN result VARCHAR(30) NOT NULL DEFAULT 'success'"))

        sess_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(user_sessions)")).fetchall()
        }
        if sess_cols and "device_id" not in sess_cols:
            conn.execute(text("ALTER TABLE user_sessions ADD COLUMN device_id VARCHAR(64)"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _boot_started = time.perf_counter()
    def _handle_sigterm(signum, _frame):
        logger.info("Received signal %s; shutting down gracefully...", signum)

    try:
        signal.signal(signal.SIGTERM, _handle_sigterm)
    except (ValueError, OSError):
        pass

    require_mongo = os.getenv("REQUIRE_MONGODB", "false").lower() == "true"
    mongo_uri = os.getenv("MONGODB_URI")
    if require_mongo and not mongo_uri:
        raise RuntimeError(
            "MONGODB_URI is required when REQUIRE_MONGODB=true. Configure MONGODB_URI in Render environment variables."
        )

    if not mongo_uri:
        Base.metadata.create_all(bind=engine)
        _ensure_sqlite_columns()
        db = SessionLocal()
        try:
            st = SQLStore(db)
            st.migrate_removed_asset_types()
            st.migrate_family_profiles()
            st.migrate_devices()
            st.migrate_remove_totp()
        finally:
            db.close()
    else:
        try:
            ping_mongo()
        except Exception as exc:
            raise RuntimeError(
                f"Failed to connect to MongoDB Atlas (check MONGODB_URI and IP allowlist): {exc}"
            ) from exc
        mst = MongoStore()
        mst.migrate_removed_asset_types()
        mst.migrate_family_profiles()
        mst.migrate_devices()
        mst.migrate_remove_totp()

    startup_ms = round((time.perf_counter() - _boot_started) * 1000.0, 2)
    logger.info("InvestTrack startup complete in %.2f ms (RSS ~%.2f MB)", startup_ms, _get_memory_mb())
    _recommended_env = (
        ("TURNSTILE_SECRET_KEY", os.getenv("TURNSTILE_SECRET_KEY")),
        ("SMTP_HOST", os.getenv("SMTP_HOST")),
        ("SMTP_PORT", os.getenv("SMTP_PORT")),
        ("SMTP_USER", os.getenv("SMTP_USER")),
        ("SMTP_PASSWORD", os.getenv("SMTP_PASSWORD")),
        ("SMTP_FROM", os.getenv("SMTP_FROM")),
        ("ALLOWED_ORIGINS", os.getenv("INVESTTRACK_ALLOWED_ORIGINS") or os.getenv("ALLOWED_ORIGINS")),
        ("INVESTTRACK_SECRET_KEY", os.getenv("INVESTTRACK_SECRET_KEY") or os.getenv("SECRET_KEY")),
        ("ENCRYPTION_KEY", os.getenv("ENCRYPTION_KEY")),
    )
    missing_env = [name for name, val in _recommended_env if not (val and val.strip())]
    if missing_env:
        logger.warning("Missing environment variables (no values logged): %s", ", ".join(missing_env))
    try:
        yield
    finally:
        close_mongo()


_is_prod = (
    os.getenv("INVESTTRACK_ENV", "").lower() == "production"
    or os.getenv("REQUIRE_MONGODB", "false").lower() == "true"
)
_enable_docs = os.getenv("INVESTTRACK_ENABLE_DOCS", "false").lower() == "true"

app = FastAPI(
    title="InvestTrack API",
    description="Personal Indian investment portfolio tracker API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if (not _is_prod or _enable_docs) else None,
    redoc_url="/redoc" if (not _is_prod or _enable_docs) else None,
    openapi_url="/openapi.json" if (not _is_prod or _enable_docs) else None,
)

if os.getenv("INVESTTRACK_FORCE_HTTPS", "false").lower() == "true":
    app.add_middleware(HTTPSRedirectMiddleware)

_allowed_hosts_env = os.getenv("INVESTTRACK_ALLOWED_HOSTS", "").strip()
if _allowed_hosts_env:
    _hosts = [h.strip() for h in _allowed_hosts_env.split(",") if h.strip()]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_hosts)

default_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "https://investtrack-3a015.web.app",
    "https://investtrack-3a015.firebaseapp.com",
]
env_origins = os.getenv("INVESTTRACK_ALLOWED_ORIGINS") or os.getenv("ALLOWED_ORIGINS")
allowed_origins = (
    [o.strip() for o in env_origins.split(",") if o.strip()]
    if env_origins
    else default_origins
)

def _internal_error_response(request: Request, exc: Exception, request_id: Optional[str] = None) -> JSONResponse:
    req_id = request_id or uuid.uuid4().hex[:12]
    logger.exception(
        "Unhandled error [request_id=%s] %s %s: %s",
        req_id,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": req_id},
    )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    request_id = uuid.uuid4().hex[:12]
    request.state.request_id = request_id
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit():
        max_len = 25 * 1024 * 1024 if "/smart-import/" in request.url.path or "/restore" in request.url.path else 2 * 1024 * 1024
        if int(content_length) > max_len:
            return JSONResponse(
                status_code=413,
                content={"detail": "Request payload too large.", "request_id": request_id},
                headers={"X-Request-Id": request_id},
            )

    if request.method in ("POST", "PUT", "PATCH", "DELETE") and "application/json" in (request.headers.get("content-type") or "").lower():
        raw_body = await request.body()
        if len(raw_body) > 2 * 1024 * 1024:
            return JSONResponse(
                status_code=413,
                content={"detail": "JSON payload too large.", "request_id": request_id},
                headers={"X-Request-Id": request_id},
            )
        if raw_body:
            try:
                parsed = json.loads(raw_body)
                validate_no_nosql_operators(parsed)
            except ValueError as exc:
                return JSONResponse(
                    status_code=400,
                    content={"detail": str(exc), "request_id": request_id},
                    headers={"X-Request-Id": request_id},
                )
            except Exception:
                pass

    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        response = _internal_error_response(request, exc, request_id=request_id)

    duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
    response.headers["X-Response-Time-Ms"] = str(duration_ms)
    if duration_ms > 300.0:
        logger.warning(
            "Slow request: %s %s -> %s (%.2f ms) [req=%s]",
            request.method,
            request.url.path,
            getattr(response, "status_code", "?"),
            duration_ms,
            request_id,
        )

    response.headers["X-Request-Id"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
    if _is_prod or os.getenv("INVESTTRACK_COOKIE_SECURE", "false").lower() == "true":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' https://challenges.cloudflare.com https://apis.google.com; "
        "frame-src https://challenges.cloudflare.com https://*.firebaseapp.com; "
        "worker-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        "img-src 'self' data: https:; "
        "connect-src 'self' https://*.onrender.com https://*.googleapis.com https://*.firebaseapp.com https://*.firebaseio.com https://challenges.cloudflare.com; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(GZipMiddleware, minimum_size=500)

# Added after security headers middleware so CORSMiddleware is outermost (wraps 500s too)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token", "X-Profile-Id"],
    expose_headers=["X-Profile-Locked", "X-Request-Id", "X-Response-Time-Ms"],
    max_age=600,
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return _internal_error_response(request, exc)


@app.get("/api/health")
def health_check():
    return {"status": "ok"}


@app.get("/api/health/db")
def health_check_db():
    started = time.perf_counter()
    if os.getenv("MONGODB_URI"):
        try:
            ping_mongo()
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return {"status": "ok", "db": "mongodb", "latency_ms": latency_ms}
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"MongoDB ping failed: {exc}",
            ) from exc
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {"status": "ok", "db": "sqlite", "latency_ms": latency_ms}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"SQLite check failed: {exc}") from exc


protected = [Depends(require_authenticated_session)]

app.include_router(auth.router)
app.include_router(profiles.router, dependencies=protected)
app.include_router(family.router, dependencies=protected)
app.include_router(investments.router, dependencies=protected)
app.include_router(transactions.router, dependencies=protected)
app.include_router(portfolio.router, dependencies=protected)
app.include_router(portfolio.dashboard_router, dependencies=protected)
app.include_router(alerts.router, dependencies=protected)
app.include_router(data.router, dependencies=protected)
app.include_router(smart_import.router, dependencies=protected)

# Serve built frontend if present (one-command production run)
FRONTEND_DIST = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")
)

if os.path.isdir(FRONTEND_DIST):
    assets_dir = os.path.join(FRONTEND_DIST, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        candidate = os.path.join(FRONTEND_DIST, full_path)
        if full_path and os.path.isfile(candidate):
            return FileResponse(candidate)
        index_path = os.path.join(FRONTEND_DIST, "index.html")
        if os.path.isfile(index_path):
            return FileResponse(index_path)
else:
    @app.api_route("/", methods=["GET", "HEAD"])
    def root_status():
        return {"status": "ok", "service": "investtrack-api"}
        raise HTTPException(status_code=404, detail="Frontend not built")
