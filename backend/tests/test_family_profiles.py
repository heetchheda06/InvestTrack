from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import Investment, Transaction, User
from app.security import CSRF_COOKIE_NAME, hash_secret
from app.store import SQLStore


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "test_profiles.db"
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
                "name": "Owner",
                "email": "owner@example.com",
                "username": "owner",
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


def test_max_5_family_profiles_limit_and_delete_confirmation(client_and_db):
    client, _ = client_and_db

    # Self profile exists automatically
    res0 = client.get("/api/profiles").json()
    assert len(res0["profiles"]) == 1
    assert res0["profiles"][0]["is_default"] is True

    created_ids = []
    for i, rel in enumerate(["Spouse", "Father", "Mother", "Son", "Daughter"], start=1):
        r = client.post(
            "/api/profiles",
            json={"name": f"Member {i}", "relationship": rel},
        )
        assert r.status_code == 201
        created_ids.append(r.json()["id"])

    # 6th family profile must be blocked
    sixth = client.post(
        "/api/profiles",
        json={"name": "Member 6", "relationship": "Brother"},
    )
    assert sixth.status_code == 400
    assert "limit of 5 family profiles" in sixth.json()["detail"]

    # Wrong confirmation name refuses deletion
    bad_del = client.request(
        "DELETE",
        f"/api/profiles/{created_ids[-1]}",
        json={"confirm_name": "Wrong Name"},
    )
    assert bad_del.status_code == 400

    # Correct name permanently deletes
    ok_del = client.request(
        "DELETE",
        f"/api/profiles/{created_ids[-1]}",
        json={"confirm_name": "Member 5"},
    )
    assert ok_del.status_code == 200
    assert client.get("/api/profiles").json()["non_default_count"] == 4


def test_data_isolation_switching_and_family_overview_sum(client_and_db):
    client, db_session = client_and_db
    self_id = client.get("/api/profiles").json()["profiles"][0]["id"]

    spouse = client.post(
        "/api/profiles",
        json={"name": "Priya", "relationship": "Spouse"},
    ).json()
    spouse_id = spouse["id"]

    # Add investment in Self
    inv_self = client.post(
        "/api/investments",
        headers={"X-Profile-Id": str(self_id)},
        json={
            "name": "Self MF",
            "asset_type": "mutual_fund",
            "invested_amount": 100000,
            "current_value": 120000,
            "sip_status": "none",
        },
    ).json()

    # Add investment in Spouse
    inv_spouse = client.post(
        "/api/investments",
        headers={"X-Profile-Id": str(spouse_id)},
        json={
            "name": "Spouse FD",
            "asset_type": "fd",
            "principal_amount": 50000,
            "interest_rate": 7.0,
            "tenure_value": 1,
            "tenure_unit": "years",
            "start_date": date.today().isoformat(),
        },
    ).json()

    # Self cannot see Spouse's investment & vice versa
    self_list = client.get("/api/investments", headers={"X-Profile-Id": str(self_id)}).json()
    spouse_list = client.get("/api/investments", headers={"X-Profile-Id": str(spouse_id)}).json()
    assert [i["id"] for i in self_list] == [inv_self["id"]]
    assert [i["id"] for i in spouse_list] == [inv_spouse["id"]]
    assert client.get(f"/api/investments/{inv_spouse['id']}", headers={"X-Profile-Id": str(self_id)}).status_code == 404

    # Family Overview totals equal sum of unlocked profiles
    overview = client.get("/api/family/overview").json()
    assert overview["summary"]["total_invested"] == 150000.0
    assert overview["summary"]["current_value"] == 170000.0

    # Another user cannot access owner's profile -> 404
    other_user = User(
        name="Stranger",
        email="stranger@example.com",
        username="stranger",
        password_hash=hash_secret("StrongPassword!123"),
    )
    db_session.add(other_user)
    db_session.commit()
    assert SQLStore(db_session).get_profile(spouse_id, owner_user_id=other_user.id) is None


def test_per_profile_pin_lockout_and_reset(client_and_db):
    client, _ = client_and_db

    father = client.post(
        "/api/profiles",
        json={"name": "Dad", "relationship": "Father", "pin": "4927"},
    ).json()
    fid = father["id"]
    assert father["has_pin"] is True
    assert father["is_locked"] is True

    # Locked profile rejects access with 403
    blocked = client.get("/api/investments", headers={"X-Profile-Id": str(fid)})
    assert blocked.status_code == 403

    # Locked profile excluded from Family Overview totals until unlocked
    ov_locked = client.get("/api/family/overview").json()
    dad_row = next(m for m in ov_locked["members"] if m["id"] == fid)
    assert dad_row["is_locked"] is True

    # 5 failed PIN attempts trigger lockout (429)
    for _ in range(4):
        bad = client.post(f"/api/profiles/{fid}/unlock", json={"pin": "9999"})
        assert bad.status_code == 401
    fifth = client.post(f"/api/profiles/{fid}/unlock", json={"pin": "9999"})
    assert fifth.status_code == 429

    # Owner resets PIN with app password -> clears lockout & allows unlock
    reset = client.post(
        f"/api/profiles/{fid}/reset-pin",
        json={"account_password": "StrongPassword!123", "new_pin": "6183"},
    )
    assert reset.status_code == 200

    unlock = client.post(f"/api/profiles/{fid}/unlock", json={"pin": "6183"})
    assert unlock.status_code == 200

    allowed = client.get("/api/investments", headers={"X-Profile-Id": str(fid)})
    assert allowed.status_code == 200


def test_startup_migration_assigns_legacy_data_to_self(client_and_db):
    _, db_session = client_and_db
    # Insert legacy investment & transaction with profile_id=None
    inv = Investment(name="Legacy PPF", asset_type="other", current_value=100000.0, profile_id=None)
    db_session.add(inv)
    db_session.flush()
    tx = Transaction(
        investment_id=inv.id,
        type="deposit",
        date=date(2025, 1, 1),
        amount=100000.0,
        fees=0.0,
        profile_id=None,
    )
    db_session.add(tx)
    db_session.commit()

    store = SQLStore(db_session)
    store.migrate_family_profiles()

    db_session.refresh(inv)
    db_session.refresh(tx)
    self_prof = store.ensure_default_profile(1)
    assert inv.profile_id == self_prof.id
    assert tx.profile_id == self_prof.id
