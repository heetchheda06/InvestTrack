import logging
import os
import signal
import time
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import event, text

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


@asynccontextmanager
async def lifespan(_app: FastAPI):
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

    logger.info("InvestTrack startup complete (RSS ~%.2f MB)", _get_memory_mb())
    try:
        yield
    finally:
        close_mongo()


app = FastAPI(
    title="InvestTrack API",
    description="Personal Indian investment portfolio tracker API",
    version="1.0.0",
    lifespan=lifespan,
)

default_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "https://investtrack-3a015.web.app",
    "https://investtrack-3a015.firebaseapp.com",
]
env_origins = os.getenv("INVESTTRACK_ALLOWED_ORIGINS")
allowed_origins = (
    [o.strip() for o in env_origins.split(",") if o.strip()]
    if env_origins
    else default_origins
)

def _internal_error_response(request: Request, exc: Exception) -> JSONResponse:
    request_id = uuid.uuid4().hex[:12]
    logger.exception(
        "Unhandled error [request_id=%s] %s %s: %s",
        request_id,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": request_id},
    )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception as exc:
        response = _internal_error_response(request, exc)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "worker-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        "img-src 'self' data: https:; "
        "connect-src 'self' https://*.googleapis.com https://*.firebaseapp.com https://*.firebaseio.com"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# Added after security headers middleware so CORSMiddleware is outermost (wraps 500s too)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token", "X-Profile-Id"],
    expose_headers=["X-Profile-Locked"],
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
        raise HTTPException(status_code=404, detail="Frontend not built")
