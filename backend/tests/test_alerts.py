from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.alerts import compute_alerts
from app.database import Base, get_db
from app.main import app
from app.security import CSRF_COOKIE_NAME


def make_inv(**kwargs):
    defaults = {
        "id": 1,
        "name": "Test Asset",
        "asset_type": "fd",
        "symbol": None,
        "current_price": None,
        "current_value": None,
        "interest_rate": None,
        "start_date": None,
        "maturity_date": None,
        "policy_number": None,
        "sum_assured": None,
        "premium_amount": None,
        "premium_frequency": None,
        "status": "active",
        "updated_at": None,
        "transactions": [],
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def make_tx(**kwargs):
    defaults = {
        "id": 1,
        "type": "deposit",
        "date": date(2025, 1, 1),
        "quantity": None,
        "price": None,
        "amount": 10000.0,
        "fees": 0.0,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_expired_and_expiring_soon_alerts():
    today = date(2026, 6, 1)
    expired_fd = make_inv(
        id=1,
        name="HDFC Bank 1-Year FD",
        asset_type="fd",
        maturity_date=today - timedelta(days=3),
        transactions=[make_tx(type="deposit", date=date(2025, 5, 29), amount=100000)],
    )
    soon_fd = make_inv(
        id=2,
        name="SBI FD",
        asset_type="fd",
        maturity_date=today + timedelta(days=15),
    )
    upcoming_other = make_inv(
        id=3,
        name="Corporate Bond",
        asset_type="other",
        maturity_date=today + timedelta(days=60),
    )
    closed_fd = make_inv(
        id=4,
        name="Closed FD",
        asset_type="fd",
        status="closed",
        maturity_date=today - timedelta(days=10),
    )

    alerts = compute_alerts(
        [upcoming_other, soon_fd, expired_fd, closed_fd], as_of_date=today
    )
    assert len(alerts) == 3

    # Sorted by severity: critical (expired), high (<=30d), medium (<=90d)
    assert alerts[0]["alert_type"] == "expired"
    assert alerts[0]["severity"] == "critical"
    assert alerts[0]["color"] == "red"
    assert "3 days ago" in alerts[0]["message"]

    assert alerts[1]["alert_type"] == "expiring_soon"
    assert alerts[1]["severity"] == "high"
    assert alerts[1]["color"] == "orange"

    assert alerts[2]["alert_type"] == "expiring_soon"
    assert alerts[2]["severity"] == "medium"
    assert alerts[2]["color"] == "yellow"


def test_lic_premium_due_and_overdue_alerts():
    today = date(2026, 6, 1)
    overdue_lic = make_inv(
        id=10,
        name="LIC Overdue",
        asset_type="lic",
        premium_frequency="yearly",
        premium_amount=25000.0,
        maturity_date=date(2035, 1, 1),
        transactions=[
            make_tx(id=1, type="premium", date=date(2025, 5, 20), amount=25000.0)
        ],
    )
    due_soon_lic = make_inv(
        id=11,
        name="LIC Due Soon",
        asset_type="lic",
        premium_frequency="quarterly",
        maturity_date=date(2035, 1, 1),
        transactions=[
            make_tx(id=2, type="premium", date=date(2026, 3, 15), amount=12000.0)
        ],
    )

    alerts = compute_alerts([due_soon_lic, overdue_lic], as_of_date=today)
    assert len(alerts) == 2

    assert alerts[0]["investment_name"] == "LIC Overdue"
    assert alerts[0]["severity"] == "critical"
    assert alerts[0]["color"] == "red"
    assert "overdue by 12 days" in alerts[0]["message"]
    assert alerts[0]["suggested_amount"] == 25000.0

    assert alerts[1]["investment_name"] == "LIC Due Soon"
    assert alerts[1]["severity"] == "high"
    assert alerts[1]["color"] == "orange"
    assert "due in 14 days" in alerts[1]["message"]
    assert alerts[1]["suggested_amount"] == 12000.0


def test_stale_price_and_dismiss_snooze():
    today = date(2026, 6, 1)
    stale_stock = make_inv(
        id=20,
        name="TCS",
        asset_type="stock_etf",
        updated_at=datetime(2026, 4, 1, 10, 0, 0),
    )

    alerts = compute_alerts([stale_stock], as_of_date=today)
    assert len(alerts) == 1
    assert alerts[0]["alert_type"] == "stale_price"
    assert alerts[0]["severity"] == "low"

    # Snoozed until future -> hidden
    snooze_state = SimpleNamespace(
        investment_id=20,
        alert_type="stale_price",
        dismissed_at=None,
        snoozed_until=today + timedelta(days=5),
    )
    assert compute_alerts([stale_stock], [snooze_state], as_of_date=today) == []

    # Dismissed -> hidden
    dismiss_state = SimpleNamespace(
        investment_id=20,
        alert_type="stale_price",
        dismissed_at=datetime(2026, 5, 30, 12, 0, 0),
        snoozed_until=None,
    )
    assert compute_alerts([stale_stock], [dismiss_state], as_of_date=today) == []


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "alerts_test.db"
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
        yield c
    app.dependency_overrides.clear()
    engine.dispose()


def test_alerts_api_dismiss_snooze_and_maturity_closes_investment(client: TestClient):
    past_date = (date.today() - timedelta(days=5)).isoformat()
    inv = client.post(
        "/api/investments",
        json={
            "name": "Matured FD",
            "asset_type": "fd",
            "interest_rate": 7.0,
            "start_date": "2025-01-01",
            "maturity_date": past_date,
        },
    ).json()

    assert inv["status"] == "matured"

    res = client.get("/api/alerts").json()
    assert res["count"] == 1
    assert res["alerts"][0]["alert_type"] == "expired"

    # Snooze 7 days -> disappears
    snooze = client.post(
        f"/api/alerts/{inv['id']}/expired/snooze", json={"days": 7}
    )
    assert snooze.status_code == 200
    assert client.get("/api/alerts").json()["count"] == 0

    # Create a second maturing investment and record maturity transaction -> auto-closes
    inv2 = client.post(
        "/api/investments",
        json={
            "name": "Bond 2026",
            "asset_type": "other",
            "maturity_date": past_date,
        },
    ).json()
    assert client.get("/api/alerts").json()["count"] == 1

    tx = client.post(
        "/api/transactions",
        json={
            "investment_id": inv2["id"],
            "type": "maturity",
            "date": date.today().isoformat(),
            "amount": 50000,
        },
    )
    assert tx.status_code == 201

    inv2_after = client.get(f"/api/investments/{inv2['id']}").json()
    assert inv2_after["status"] == "closed"
    assert client.get("/api/alerts").json()["count"] == 0
