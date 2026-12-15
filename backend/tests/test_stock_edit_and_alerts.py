from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.alerts import compute_alerts
from app.database import Base, get_db
from app.main import app
from app.security import CSRF_COOKIE_NAME


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "test_stock_edit.db"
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
        pw = "StrongPassword!123"
        s1 = c.post(
            "/api/auth/setup",
            json={
                "name": "Stock Tester",
                "email": "stocks@example.com",
                "username": "stocktester",
                "password": pw,
            },
        ).json()
        s2 = c.post(
            "/api/auth/step2/set-pin",
            json={"step_token": s1["step_token"], "pin": "2580", "confirm_pin": "2580"},
        ).json()
        c.post(
            "/api/auth/step3",
            json={"step_token": s2["step_token"], "password": pw},
        )
        c.headers.update({"X-CSRF-Token": c.cookies.get(CSRF_COOKIE_NAME, "")})
        db = TestingSessionLocal()
        try:
            yield c, db
        finally:
            db.close()
    app.dependency_overrides.clear()


def test_stock_metrics_prefill_adjustment_and_no_maturity_alert(client_and_db):
    client, _ = client_and_db

    # 1. Create Coal India stock (even if maturity_date is passed, backend clears it)
    create_res = client.post(
        "/api/investments",
        json={
            "name": "Coal India",
            "asset_type": "stock_etf",
            "symbol": "COALINDIA.NS",
            "platform": "Groww",
            "current_price": 390,
            "start_date": "2026-01-15",
            "maturity_date": (date.today() + timedelta(days=10)).isoformat(),
        },
    )
    assert create_res.status_code == 201
    inv = create_res.json()
    inv_id = inv["id"]
    assert inv["maturity_date"] is None
    assert inv["status"] == "active"

    # 2. Opening Buy: 50 shares @ 350 -> Invested 17,500, Current 19,500, Profit +2,000, Return +11.43%
    tx1 = client.post(
        "/api/transactions",
        json={
            "investment_id": inv_id,
            "type": "buy",
            "date": "2026-01-15",
            "quantity": 50,
            "price": 350,
            "amount": 17500,
            "fees": 0,
            "notes": "Opening position",
        },
    )
    assert tx1.status_code == 201

    fetched = client.get(f"/api/investments/{inv_id}").json()
    m = fetched["metrics"]
    assert m["units_held"] == 50
    assert m["average_buy_price"] == 350
    assert m["total_invested"] == 17500
    assert m["current_value"] == 19500
    assert m["total_pnl"] == 2000
    assert round(m["return_pct"], 2) == 11.43

    # 3. Edit holding from 50 @ 350 to 60 @ 352 via adjustment transaction (keeps history)
    upd = client.put(
        f"/api/investments/{inv_id}",
        json={"name": "Coal India", "asset_type": "stock_etf", "current_price": 390},
    )
    assert upd.status_code == 200
    # Adjustment: newTotal = 60*352 = 21120, oldTotal = 50*350 = 17500 -> diff 10 shares, amt 3620
    adj = client.post(
        "/api/transactions",
        json={
            "investment_id": inv_id,
            "type": "buy",
            "date": date.today().isoformat(),
            "quantity": 10,
            "price": 362,
            "amount": 3620,
            "fees": 0,
            "notes": "Holding adjustment",
        },
    )
    assert adj.status_code == 201

    detail = client.get(f"/api/investments/{inv_id}").json()
    assert len(detail["transactions"]) == 2  # history preserved!
    assert detail["metrics"]["units_held"] == 60
    assert detail["metrics"]["average_buy_price"] == 352

    # 4. Selling all 60 shares marks stock status as "closed" (Sold)
    sell_all = client.post(
        "/api/transactions",
        json={
            "investment_id": inv_id,
            "type": "sell",
            "date": date.today().isoformat(),
            "quantity": 60,
            "price": 390,
            "amount": 23400,
            "fees": 0,
            "notes": "Exit position",
        },
    )
    assert sell_all.status_code == 201
    after_sell = client.get(f"/api/investments/{inv_id}").json()
    assert after_sell["metrics"]["units_held"] == 0
    assert after_sell["status"] == "closed"

    # 5. Alerts endpoint and compute_alerts never emit maturity/expiry alerts for stock_etf
    alerts_payload = client.get("/api/alerts").json()
    alerts_list = alerts_payload if isinstance(alerts_payload, list) else alerts_payload.get("alerts", [])
    assert not any(
        a["asset_type"] == "stock_etf" and a["alert_type"] in ("expired", "expiring_soon")
        for a in alerts_list
    )

    synthetic_stock = {
        "id": 999,
        "name": "Legacy Stock",
        "asset_type": "stock_etf",
        "status": "active",
        "maturity_date": date.today() + timedelta(days=5),
        "transactions": [],
    }
    computed = compute_alerts([synthetic_stock], as_of_date=date.today())
    assert not any(a["alert_type"] in ("expired", "expiring_soon") for a in computed)
