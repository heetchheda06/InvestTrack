import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import event, text

from .database import Base, engine
from .routers import alerts, auth, data, investments, portfolio, transactions
from .security import require_authenticated_session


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
    if not os.getenv("MONGODB_URI"):
        Base.metadata.create_all(bind=engine)
        _ensure_sqlite_columns()
    yield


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

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": "InvestTrack"}


protected = [Depends(require_authenticated_session)]

app.include_router(auth.router)
app.include_router(investments.router, dependencies=protected)
app.include_router(transactions.router, dependencies=protected)
app.include_router(portfolio.router, dependencies=protected)
app.include_router(alerts.router, dependencies=protected)
app.include_router(data.router, dependencies=protected)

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
