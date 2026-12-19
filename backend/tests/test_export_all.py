import io
import tracemalloc
import zipfile
from datetime import date, timedelta

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.export_engine import ALL_INVESTMENTS_HEADERS, DATE_FORMAT, INR_FORMAT
from app.main import app
from app.security import CSRF_COOKIE_NAME


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "test_export_all.db"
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
                "name": "Export Tester",
                "email": "export@example.com",
                "username": "exporttester",
                "password": pw,
                "date_of_birth": "2000-01-01",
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
            yield c, db, pw
        finally:
            db.close()
    app.dependency_overrides.clear()


def test_export_empty_account_and_auth_and_pdf(client_and_db):
    client, _, pw = client_and_db

    # Wrong password -> 401
    bad = client.post(
        "/api/data/export-all",
        json={"format": "xlsx", "account_password": "WrongPassword!1"},
    )
    assert bad.status_code == 401

    # Empty account (0 investments) exports AES-encrypted xlsx
    ok = client.post(
        "/api/data/export-all",
        json={"format": "xlsx", "account_password": pw},
    )
    assert ok.status_code == 200
    import msoffcrypto
    dec_buf = io.BytesIO()
    off = msoffcrypto.OfficeFile(io.BytesIO(ok.content))
    off.load_key(password="exporttester01012000")
    off.decrypt(dec_buf)
    dec_buf.seek(0)
    wb = openpyxl.load_workbook(dec_buf)
    assert "Summary" in wb.sheetnames
    assert "All Investments" in wb.sheetnames
    assert "About this file" in wb.sheetnames

    # PDF summary exports encrypted %PDF
    pdf_res = client.post(
        "/api/data/export-all",
        json={"format": "pdf", "account_password": pw},
    )
    assert pdf_res.status_code == 200
    assert pdf_res.content[:4] == b"%PDF"
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf_res.content))
    assert reader.is_encrypted
    assert reader.decrypt("exporttester01012000") > 0


def test_export_all_sheets_formatting_masking_family_and_password(client_and_db, monkeypatch):
    client, _, pw = client_and_db
    sent_emails = []
    monkeypatch.setattr(
        "app.routers.data.send_security_alert_email",
        lambda to_email, subject, body, **kw: sent_emails.append((to_email, subject)),
    )

    # Create 1 investment in each category with leading-zero IDs, emoji, and long notes
    stock = client.post(
        "/api/investments",
        json={
            "name": "Coal India 🚀 & Co",
            "asset_type": "stock_etf",
            "symbol": "COALINDIA.NS",
            "platform": "Groww",
            "current_price": 390,
            "start_date": "2026-01-15",
            "notes": "Long note: " + ("A" * 1500),
        },
    ).json()
    client.post(
        "/api/transactions",
        json={
            "investment_id": stock["id"],
            "type": "buy",
            "date": "2026-01-15",
            "quantity": 50,
            "price": 350,
            "amount": 17500,
            "fees": 0,
        },
    )

    client.post(
        "/api/investments",
        json={
            "name": "PPFAS Flexi Cap",
            "asset_type": "mutual_fund",
            "platform": "Zerodha Coin",
            "folio_number": "00123456",
            "invested_amount": 50000,
            "current_value": 58000,
            "sip_status": "active",
            "sip_amount": 5000,
            "sip_frequency": "monthly",
            "sip_day": 5,
            "sip_start_date": "2025-06-05",
        },
    )

    client.post(
        "/api/investments",
        json={
            "name": "HDFC FD",
            "asset_type": "fd",
            "platform": "HDFC Bank",
            "fd_number": "00998877",
            "principal_amount": 100000,
            "interest_rate": 7.0,
            "tenure_years": 1,
            "tenure_months": 0,
            "tenure_days": 0,
            "start_date": (date.today() - timedelta(days=340)).isoformat(),
            "maturity_date": (date.today() + timedelta(days=25)).isoformat(),
        },
    )

    client.post(
        "/api/investments",
        json={
            "name": "LIC Jeevan Anand",
            "asset_type": "lic",
            "platform": "LIC of India",
            "policy_number": "00776655",
            "sum_assured": 500000,
            "premium_amount": 25000,
            "premium_frequency": "yearly",
            "start_date": "2022-05-01",
            "maturity_date": "2042-05-01",
        },
    )

    client.post(
        "/api/investments",
        json={
            "name": "PPF Account",
            "asset_type": "other",
            "platform": "SBI",
            "current_value": 120000,
            "maturity_date": "2035-04-01",
        },
    )

    # Create a second locked family member (should be skipped in family scope)
    sp = client.post(
        "/api/profiles",
        json={"name": "Spouse", "relationship": "Spouse", "pin": "7391"},
    )
    assert sp.status_code in (200, 201)

    # Export Excel (unmasked to check leading zeros, family scope)
    res = client.post(
        "/api/data/export-all",
        json={
            "format": "xlsx",
            "scope": "family",
            "mask_numbers": False,
            "account_password": pw,
        },
    )
    assert res.status_code == 200
    assert res.headers.get("X-Skipped-Locked") == "Spouse"

    import msoffcrypto
    dec_xlsx = io.BytesIO()
    off = msoffcrypto.OfficeFile(io.BytesIO(res.content))
    off.load_key(password="exporttester01012000")
    off.decrypt(dec_xlsx)
    dec_xlsx.seek(0)
    wb = openpyxl.load_workbook(dec_xlsx)
    expected_sheets = [
        "Summary",
        "All Investments",
        "Stocks & ETFs",
        "Mutual Funds",
        "Fixed Deposits",
        "LIC & Insurance",
        "Other",
        "Transactions",
        "Alerts",
        "About this file",
    ]
    assert wb.sheetnames == expected_sheets

    ws_all = wb["All Investments"]
    headers = [c.value for c in ws_all[1]]
    assert headers == ALL_INVESTMENTS_HEADERS
    assert ws_all.freeze_panes == "A2"

    # Check Dashboard summary matches Summary sheet totals
    dash = client.get("/api/portfolio/summary").json()["summary"]
    ws_sum = wb["Summary"]
    sum_rows = {row[0]: row[1] for row in ws_sum.iter_rows(values_only=True) if row and row[0]}
    assert round(sum_rows["Total Invested"], 2) == round(dash["total_invested"], 2)
    assert round(sum_rows["Current Value"], 2) == round(dash["current_value"], 2)

    # Check leading-zero preservation + real date + INR format
    ws_lic = wb["LIC & Insurance"]
    lic_headers = [c.value for c in ws_lic[1]]
    pno_idx = lic_headers.index("Policy Number") + 1
    assert ws_lic.cell(row=2, column=pno_idx).value == "00776655"
    assert ws_lic.cell(row=2, column=pno_idx).number_format == "@"

    ws_tx = wb["Transactions"]
    assert ws_tx.cell(row=2, column=1).number_format == DATE_FORMAT
    assert ws_tx.cell(row=2, column=8).number_format == INR_FORMAT

    # Check masked export + AES-256 password-protected CSV ZIP
    csv_res = client.post(
        "/api/data/export-all",
        json={
            "format": "csv",
            "mask_numbers": True,
            "account_password": pw,
        },
    )
    assert csv_res.status_code == 200
    import pyzipper
    with pyzipper.AESZipFile(io.BytesIO(csv_res.content)) as zf:
        lic_csv = zf.read("LIC_Insurance.csv", pwd=b"exporttester01012000").decode("utf-8-sig")
        assert "XXXX6655" in lic_csv
        assert "00776655" not in lic_csv

    # Check audit log + email alert
    act = client.get("/api/auth/security-activity").json()
    assert any(a["action"] == "data_exported" for a in act)
    assert any("downloaded" in subj.lower() for _, subj in sent_emails)


def test_export_1000_transactions_memory_and_rate_limit(client_and_db):
    client, db, pw = client_and_db
    from app.models import Investment, Transaction

    # Seed 1 stock + 1050 transactions directly in test DB for speed
    inv_res = client.post(
        "/api/investments",
        json={"name": "Bulk Stock", "asset_type": "stock_etf", "current_price": 100},
    ).json()
    inv_id = inv_res["id"]
    txs = [
        Transaction(
            investment_id=inv_id,
            type="buy",
            date=date(2026, 1, 1) + timedelta(days=i % 300),
            quantity=1,
            price=100,
            amount=100,
            fees=0,
            notes=f"Batch tx {i}",
        )
        for i in range(1050)
    ]
    db.bulk_save_objects(txs)
    db.commit()

    tracemalloc.start()
    res = client.post(
        "/api/data/export-all",
        json={"format": "xlsx", "account_password": pw},
    )
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert res.status_code == 200
    assert peak < 150 * 1024 * 1024  # Well below 350 MB

    # Rate limit: 10 downloads per hour; 11th returns 429
    for _ in range(9):
        r = client.post(
            "/api/data/export-all",
            json={"format": "pdf", "account_password": pw},
        )
        assert r.status_code == 200
    limited = client.post(
        "/api/data/export-all",
        json={"format": "pdf", "account_password": pw},
    )
    assert limited.status_code == 429
