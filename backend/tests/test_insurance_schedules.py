import io
from datetime import date

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.alerts import compute_alerts
from app.database import Base, get_db
from app.main import app
from app.security import CSRF_COOKIE_NAME
from app.smart_import.extractor import extract_documents
from app.smart_import.parser import parse_uploaded_file


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "test_insurance_schedules.db"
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
                "name": "Insurance Tester",
                "email": "ins@example.com",
                "username": "instester",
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


def _xlsx_bytes(rows: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_worked_example_six_policies_total_match_calendar_and_mark_paid(client_and_db, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client, _ = client_and_db

    # 5 policies with 1,335 in Jan, Apr, Jul, Oct + 1 policy with 2,591 in Feb + matching total row
    rows = [
        ["LIC Premium Schedule 2026"],  # title above header
        ["Note: All amounts in INR"],   # note above header
        ["Sr. No.", "Name", "Policy No.", "Sum Assured", "Plan", "Comm Dt", "Last Dt",
         "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    ]
    for i in range(1, 6):
        rows.append([
            i, f"Policy {i}", f"9010000{i}", 500000, f"Plan {i}", "21st Apr 2012", "21.04.2032",
            1335, "", "", 1335, "", "", 1335, "", "", 1335, "", "",
        ])
    rows.append([
        6, "Policy 6", "90100006", 300000, "Plan 6", "15/02/2018", "15/02/2035",
        "", 2591, "", "", "", "", "", "", "", "", "", "",
    ])
    rows.append([
        "", "Total", "", "", "", "", "",
        6675, 2591, "", 6675, "", "", 6675, "", "", 6675, "", "",
    ])

    up = client.post(
        "/api/smart-import/upload",
        files={"files": ("schedule.xlsx", _xlsx_bytes(rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"consent": "true"},
    )
    assert up.status_code in (200, 202)
    job_id = up.json()["job_id"]
    job = client.get(f"/api/smart-import/jobs/{job_id}").json()

    assert len(job["items"]) == 6
    assert job["summary"]["totals_checks"][0]["status"] == "matched"

    # Commit all 6 policies
    item_ids = [it["id"] for it in job["items"]]
    c_res = client.post(f"/api/smart-import/jobs/{job_id}/commit", json={"item_ids": item_ids})
    assert c_res.status_code == 200
    assert c_res.json()["created_investments"] == 6

    # Premium calendar equals 29,291 yearly (5*4*1335 + 2591 = 26700 + 2591 = 29291)
    cal = client.get("/api/portfolio/premium-calendar?scope=profile").json()
    assert cal["policy_count"] == 6
    assert cal["yearly_total"] == 29291

    # Imported policies without payment history are never "overdue by years"
    invs = client.get("/api/investments?asset_type=lic").json()
    for inv in invs:
        if inv["metrics"]["next_premium_due"]:
            assert date.fromisoformat(inv["metrics"]["next_premium_due"]) >= date.today()

    alerts = client.get("/api/alerts").json().get("alerts", [])
    assert not any("overdue by" in a["message"].lower() for a in alerts)

    # Mark premium paid advances next_premium_due
    first_inv = invs[0]
    old_due = first_inv["metrics"]["next_premium_due"]
    paid = client.post(f"/api/investments/{first_inv['id']}/mark-premium-paid")
    assert paid.status_code == 200
    assert paid.json()["metrics"]["next_premium_due"] > old_due


def test_various_layouts_plain_list_datelist_transposed_mismatch_and_non_lic(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    # 1. Monthly (12 months) + uneven amounts + total mismatch
    uneven = _xlsx_bytes([
        ["Policy No", "Holder", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        ["P-101", "Alex", 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1500],
        ["", "Total", 1000, 9999, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1500],
    ])
    items, summary = extract_documents([parse_uploaded_file("uneven.xlsx", uneven)], [])
    assert len(items) == 1
    assert summary["totals_checks"][0]["status"] == "mismatch"
    assert "Feb" in summary["totals_checks"][0]["mismatched_months"]

    # 2. Plain list with frequency short forms (Qtrly, HLY, YLY, Mly, SP, Paid-Up) & non-LIC insurer
    plain_csv = (
        "Insurer,Pol. No.,Product,Life Assured,Mode,Instalment Premium,Next Due\n"
        "HDFC Life,HL-001,Click 2 Protect,Alex,Qtrly,4500,15/01/2027\n"
        "ICICI Pru,IP-002,iProtect,Sam,HLY,8000,20.03.2027\n"
        "Max Life,ML-003,Smart Secure,Raj,YLY,15000,01-04-2027\n"
        "Star Health,SH-004,Family Optima,Neha,Mly,1200,05-May-27\n"
        "Bajaj Allianz,BA-005,ULIP Growth,Kiran,SP,100000,\n"
        "LIC,LIC-006,Jeevan Tarang,Amit,Paid-Up,0,\n"
    ).encode("utf-8")
    p_items, p_sum = extract_documents([parse_uploaded_file("plain.csv", plain_csv)], [])
    assert len(p_items) == 6
    assert p_sum["totals_checks"] == []  # no total row -> no warning
    import json
    freqs = [json.loads(i["extracted_json"])["premium_frequency"] for i in p_items]
    assert freqs == ["quarterly", "half-yearly", "yearly", "monthly", "single", "single"]
    platforms = [json.loads(i["extracted_json"])["platform"] for i in p_items]
    assert platforms[0] == "HDFC Life"
    assert platforms[5] == "LIC"

    # 3. Date-list layout
    datelist_csv = (
        "Policy No,Name,Due Date,Amount,Insurer\n"
        "TATA-99,Tata Term,10-01-2027,5500,Tata AIA\n"
        "TATA-99,Tata Term,10-07-2027,5500,Tata AIA\n"
    ).encode("utf-8")
    d_items, _ = extract_documents([parse_uploaded_file("dates.csv", datelist_csv)], [])
    assert len(d_items) == 1
    d_ext = json.loads(d_items[0]["extracted_json"])
    assert d_ext["premium_frequency"] == "half-yearly"
    assert d_ext["premium_due_months"] == {"1": 5500.0, "7": 5500.0}
    assert d_ext["premium_due_day"] == 10

    # 4. Transposed layout (months as rows)
    transposed = _xlsx_bytes([
        ["Month", "Policy A", "Policy B"],
        ["Policy No", "TP-1", "TP-2"],
        ["Jan", 2000, ""],
        ["Apr", 2000, ""],
        ["Jul", 2000, ""],
        ["Oct", 2000, 9000],
    ])
    t_items, _ = extract_documents([parse_uploaded_file("transposed.xlsx", transposed)], [])
    assert len(t_items) == 2


def test_garbled_headers_trigger_column_mapping_and_remap(client_and_db, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client, _ = client_and_db

    garbled = _xlsx_bytes([
        ["Col_X1", "Col_X2", "Col_X3", "Col_X4"],
        ["778899", "Custom Policy", 5000, 120000],
    ])
    up = client.post(
        "/api/smart-import/upload",
        files={"files": ("weird.xlsx", garbled, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"consent": "true"},
    )
    assert up.status_code in (200, 202)
    job_id = up.json()["job_id"]
    job = client.get(f"/api/smart-import/jobs/{job_id}").json()
    assert len(job["summary"]["column_mapping_needed"]) == 1
    cm = job["summary"]["column_mapping_needed"][0]
    assert cm["headers"] == ["Col_X1", "Col_X2", "Col_X3", "Col_X4"]

    # User maps columns and re-reads
    remap = client.post(
        f"/api/smart-import/jobs/{job_id}/remap-columns",
        json={
            "file_name": "weird.xlsx",
            "layout_signature": cm["layout_signature"],
            "mapping": {
                "Col_X1": "Policy No",
                "Col_X2": "Name",
                "Col_X3": "Jan",
                "Col_X4": "Sum Assured",
            },
        },
    )
    assert remap.status_code == 200
    remapped_job = remap.json()
    assert len(remapped_job["items"]) == 1
    assert remapped_job["items"][0]["extracted"]["policy_number"] == "778899"
