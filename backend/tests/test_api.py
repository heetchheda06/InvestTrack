import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.security import CSRF_COOKIE_NAME


def _login_client(c: TestClient):
    pw = "Invest#Track2026"
    s1 = c.post(
        "/api/auth/setup",
        json={
            "name": "Test User",
            "email": "test@example.com",
            "username": "testuser",
            "password": pw,
        },
    ).json()
    s2 = c.post(
        "/api/auth/step2/set-pin",
        json={"step_token": s1["step_token"], "pin": "4829", "confirm_pin": "4829"},
    ).json()
    c.post(
        "/api/auth/step3",
        json={"step_token": s2["step_token"], "password": pw},
    )
    c.headers.update({"X-CSRF-Token": c.cookies.get(CSRF_COOKIE_NAME, "")})


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test.db"
    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _pragma(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        _login_client(c)
        yield c
    app.dependency_overrides.clear()
    engine.dispose()


def test_health(client: TestClient):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_investment_crud_and_validation(client: TestClient):
    # Invalid asset_type
    bad = client.post("/api/investments", json={"name": "X", "asset_type": "invalid"})
    assert bad.status_code == 422

    # Maturity before start_date
    bad_dates = client.post(
        "/api/investments",
        json={
            "name": "Bad FD",
            "asset_type": "fd",
            "start_date": "2026-05-01",
            "maturity_date": "2026-01-01",
        },
    )
    assert bad_dates.status_code == 422

    # Valid creation
    res = client.post(
        "/api/investments",
        json={
            "name": "Reliance Industries",
            "asset_type": "stock_etf",
            "symbol": "RELIANCE.NS",
            "platform": "Zerodha",
            "current_price": 2950.0,
        },
    )
    assert res.status_code == 201
    inv_id = res.json()["id"]

    # Add transaction with quantity & price -> amount auto-computed
    tx_res = client.post(
        "/api/transactions",
        json={
            "investment_id": inv_id,
            "type": "buy",
            "date": "2025-01-15",
            "quantity": 10,
            "price": 2500.0,
            "fees": 50.0,
        },
    )
    assert tx_res.status_code == 201
    assert tx_res.json()["amount"] == 25000.0

    # Quick price update
    patch_res = client.patch(
        f"/api/investments/{inv_id}/value", json={"current_price": 3000.0}
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["metrics"]["current_value"] == 30000.0
    assert patch_res.json()["metrics"]["total_pnl"] == 4950.0

    # Portfolio summary
    summary = client.get("/api/portfolio/summary")
    assert summary.status_code == 200
    assert summary.json()["summary"]["current_value"] == 30000.0

    # Delete investment cascades transactions
    del_res = client.delete(f"/api/investments/{inv_id}")
    assert del_res.status_code == 204
    assert client.get("/api/transactions").json() == []


def test_transaction_validation(client: TestClient):
    inv = client.post(
        "/api/investments", json={"name": "PPF", "asset_type": "other"}
    ).json()

    # Missing amount when qty/price not provided
    bad_tx = client.post(
        "/api/transactions",
        json={"investment_id": inv["id"], "type": "deposit", "date": "2025-01-01"},
    )
    assert bad_tx.status_code == 422

    # Non-existent investment
    missing_inv = client.post(
        "/api/transactions",
        json={
            "investment_id": 9999,
            "type": "deposit",
            "date": "2025-01-01",
            "amount": 1000,
        },
    )
    assert missing_inv.status_code == 404


def test_csv_import_export_and_json_backup(client: TestClient):
    csv_content = (
        "name,asset_type,date,type,quantity,price,amount,fees,notes\n"
        "Infosys,stock_etf,2025-02-01,buy,10,1800,,25,Initial buy\n"
        "SBI FD,fd,2025-03-01,deposit,,,100000,0,1yr FD\n"
    )
    imp = client.post(
        "/api/data/transactions/csv",
        files={"file": ("tx.csv", io.BytesIO(csv_content.encode("utf-8")), "text/csv")},
    )
    assert imp.status_code == 200
    assert imp.json()["created_investments"] == 2
    assert imp.json()["imported_transactions"] == 2

    exp = client.get("/api/data/transactions/csv")
    assert exp.status_code == 200
    assert "Infosys,stock_etf,2025-02-01,buy,10.0,1800.0,18000.0,25.0,Initial buy" in exp.text

    backup = client.post("/api/data/backup", json={"password": "Backup#Password99"})
    assert backup.status_code == 200
    backup_bytes = backup.content

    # Clear by restoring same encrypted backup
    restore = client.post(
        "/api/data/restore",
        data={
            "backup_password": "Backup#Password99",
            "account_password": "Invest#Track2026",
        },
        files={"file": ("backup.enc", io.BytesIO(backup_bytes), "application/octet-stream")},
    )
    assert restore.status_code == 200
    assert restore.json()["restored_investments"] == 2
    assert restore.json()["restored_transactions"] == 2
