import logging
import os
import tracemalloc
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.security import CSRF_COOKIE_NAME
from app.smart_import.extractor import (
    DOCUMENT_TYPE_LABELS,
    ExtractedInvestmentItem,
    classify_document,
    extract_documents,
    parse_indian_number,
)
from app.smart_import.parser import (
    UnreadableFileError,
    mask_sensitive_text,
    parse_uploaded_file,
    validate_file_magic,
)

SAMPLES_DIR = Path(__file__).resolve().parents[2] / "samples"


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "test_smart_import_v2.db"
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
                "name": "Test User",
                "email": "testv2@example.com",
                "username": "testuserv2",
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


def test_classifier_accuracy_on_samples(monkeypatch):
    # Force heuristic classification (no external API calls)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    expected = {
        "lic_month_grid.xlsx": "lic_premium_chart",
        "mutual_fund_statement.csv": "mutual_fund_statement",
        "broker_contract_note.pdf": "broker_contract_note",
        "fd_certificate.pdf": "fd_certificate_or_receipt",
        "grocery_receipt.txt": "not_financial",
        "portfolio_sample.xlsx": "investment_tracking_spreadsheet",
    }
    for fname, expected_type in expected.items():
        fpath = SAMPLES_DIR / fname
        assert fpath.exists(), f"Missing sample: {fpath}"
        doc = parse_uploaded_file(fname, fpath.read_bytes())
        res = classify_document(doc)
        assert res.document_type == expected_type, f"{fname}: got {res.document_type}"
        assert res.document_type in DOCUMENT_TYPE_LABELS


def test_webp_and_scanned_pdf_and_blurry_image():
    # WebP magic + resize
    webp_bytes = (SAMPLES_DIR / "fd_photo.webp").read_bytes()
    assert validate_file_magic("fd_photo.webp", webp_bytes) == ".webp"
    doc_webp = parse_uploaded_file("fd_photo.webp", webp_bytes)
    assert len(doc_webp.chunks) == 1
    assert doc_webp.chunks[0].image_media_type == "image/jpeg"
    assert doc_webp.chunks[0].image_b64 is not None

    # Scanned PDF (image-only)
    scanned_bytes = (SAMPLES_DIR / "scanned_fd_page.pdf").read_bytes()
    doc_scanned = parse_uploaded_file("scanned_fd_page.pdf", scanned_bytes)
    assert len(doc_scanned.chunks) == 1
    assert doc_scanned.chunks[0].image_b64 is not None

    # Blurry/flat image should raise friendly UnreadableFileError
    blurry_bytes = (SAMPLES_DIR / "blurry_photo.png").read_bytes()
    with pytest.raises(UnreadableFileError):
        parse_uploaded_file("blurry_photo.png", blurry_bytes)


def test_not_financial_rejection_and_schema_validity(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    grocery_doc = parse_uploaded_file(
        "grocery_receipt.txt", (SAMPLES_DIR / "grocery_receipt.txt").read_bytes()
    )
    items, summary = extract_documents([grocery_doc], existing_investments=[])
    assert items == []
    assert summary["files_read"] == 1
    assert summary["file_reports"][0]["document_type"] == "not_financial"
    assert "doesn't look like an investment document" in summary["file_reports"][0]["message"]

    # Mutual fund & LIC month grid extraction produce valid schemas
    mf_doc = parse_uploaded_file(
        "mutual_fund_statement.csv", (SAMPLES_DIR / "mutual_fund_statement.csv").read_bytes()
    )
    mf_items, mf_summary = extract_documents([mf_doc], existing_investments=[])
    assert len(mf_items) >= 1
    for item in mf_items:
        assert item["category"] in {"stock", "mutual_fund", "fd", "lic", "other"}
        assert 0.0 <= item["confidence"] <= 1.0
        parsed_item = ExtractedInvestmentItem.model_validate_json(item["extracted_json"])
        assert parsed_item.name
    assert mf_summary["files_read"] == 1


def test_indian_number_formats_and_pii_masking_and_logs(caplog):
    assert parse_indian_number("₹1,25,000.50") == 125000.50
    assert parse_indian_number("2.5 lakh") == 250000.0
    assert parse_indian_number("1.2 crore") == 12000000.0

    raw = "PAN: ABCDE1234F | Aadhaar: 1234 5678 9012 | Card: 4111-2222-3333-4444 | Acct: 987654321098"
    masked = mask_sensitive_text(raw)
    assert "ABCDE1234F" not in masked
    assert "1234 5678" not in masked
    assert "4111-2222" not in masked
    assert "98765432" not in masked

    with caplog.at_level(logging.DEBUG):
        doc = parse_uploaded_file(
            "prompt_injection.txt", (SAMPLES_DIR / "prompt_injection.txt").read_bytes()
        )
        extract_documents([doc], existing_investments=[])
    combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "ABCDE1234F" not in combined_logs
    assert "4111-2222-3333-4444" not in combined_logs


def test_reclassify_endpoint_and_layout_memory(client_and_db, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client, _ = client_and_db

    # 1. Check document-types endpoint
    dt_res = client.get("/api/smart-import/document-types")
    assert dt_res.status_code == 200
    payload = dt_res.json()
    types = payload if isinstance(payload, list) else payload["document_types"]
    assert any(t["value"] == "fd_certificate_or_receipt" for t in types)

    # 2. Upload grocery_receipt.txt -> classified as not_financial
    fpath = SAMPLES_DIR / "grocery_receipt.txt"
    up_res = client.post(
        "/api/smart-import/upload",
        files={"files": ("grocery_receipt.txt", fpath.read_bytes(), "text/plain")},
        data={"consent": "true"},
    )
    assert up_res.status_code in (200, 202)
    job_id = up_res.json()["job_id"]

    # 3. Reclassify to unknown_financial_document -> re-runs & updates file_reports
    rec_res = client.post(
        f"/api/smart-import/jobs/{job_id}/reclassify",
        json={"file_name": "grocery_receipt.txt", "document_type": "fd_certificate_or_receipt"},
    )
    assert rec_res.status_code == 200
    job_data = rec_res.json()
    reports = job_data["summary"]["file_reports"]
    assert reports[0]["document_type"] == "fd_certificate_or_receipt"


def test_ten_page_pdf_memory_usage(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    doc = pymupdf.open()
    for i in range(10):
        page = doc.new_page()
        page.insert_text(
            (50, 60),
            f"Page {i + 1}\nTCS.NS Buy Qty 5 Price 3800 Amount 19000\nHDFC Bank FD 100000 7.0%",
            fontsize=11,
        )
    pdf_bytes = doc.tobytes()
    doc.close()

    tracemalloc.start()
    parsed = parse_uploaded_file("ten_pages.pdf", pdf_bytes)
    items, summary = extract_documents([parsed], existing_investments=[])
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert summary["files_read"] == 1
    # Peak traced Python allocation during parse+extract should stay well under 50 MB
    assert peak < 50 * 1024 * 1024


def test_commit_messy_extracted_fields_does_not_500(client_and_db, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client, _ = client_and_db

    # Upload FD sample and commit with messy string/int values patched onto an item
    fpath = SAMPLES_DIR / "fd_certificate.pdf"
    up = client.post(
        "/api/smart-import/upload",
        files={"files": ("fd_certificate.pdf", fpath.read_bytes(), "application/pdf")},
        data={"consent": "true"},
    )
    assert up.status_code in (200, 202)
    job_id = up.json()["job_id"]
    job = client.get(f"/api/smart-import/jobs/{job_id}").json()
    assert len(job["items"]) >= 1
    item_id = job["items"][0]["id"]

    # Patch extracted payload with messy types (string INR, float tenure, int fd_number, string tx qty/price)
    patch_res = client.patch(
        f"/api/smart-import/items/{item_id}",
        json={
            "category": "fd",
            "extracted": {
                "name": "Messy FD",
                "fd_number": 99887766,
                "principal_amount": "₹1,00,000",
                "interest_rate": "7.25",
                "tenure_value": "1.5",
                "tenure_unit": "years",
                "start_date": "15-01-2026",
                "transactions": [
                    {"type": "deposit", "date": "15-01-2026", "amount": "₹1,00,000", "fees": "0"}
                ],
            },
        },
    )
    assert patch_res.status_code == 200

    commit_res = client.post(
        f"/api/smart-import/jobs/{job_id}/commit",
        json={"item_ids": [item_id]},
    )
    assert commit_res.status_code == 200
    assert commit_res.json()["created_investments"] == 1


def test_commit_profile_id_fallback_cross_user_and_atomic_rollback(client_and_db, monkeypatch):
    from types import SimpleNamespace
    import app.routers.smart_import as si_router

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client, _ = client_and_db

    # Create 6-row LIC month-wise premium chart Excel file
    import io
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "LIC Chart"
    ws.append([
        "Sr. No.", "Name", "Policy No.", "Sum Assured", "Plan", "P/T/B",
        "Comm Dt", "Last Dt", "Pay Term",
        "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ])
    for i in range(1, 7):
        ws.append([
            i, f"Heet Policy {i}", f"90450000{i}", 500000, f"Plan 91{i}", "20/20/Q",
            "15-01-2022", "15-01-2042", 20,
            12000, "", "", 12000, "", "", 12000, "", "", 12000, "", "",
        ])
    buf = io.BytesIO()
    wb.save(buf)

    up = client.post(
        "/api/smart-import/upload",
        files={"files": ("lic_chart.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"consent": "true"},
    )
    assert up.status_code in (200, 202)
    job_id = up.json()["job_id"]
    job = client.get(f"/api/smart-import/jobs/{job_id}").json()
    assert job["summary"]["document_types"] == ["lic_premium_chart"]
    assert len(job["items"]) == 6
    assert all(not it["needs_attention"] for it in job["items"])

    item_ids = [it["id"] for it in job["items"]]

    # 1. Forced mid-commit failure rolls back all created investments (all-or-nothing)
    from app.store import SQLStore

    orig_create = SQLStore.create_investment
    call_count = {"n": 0}

    def flaky_create(self, data):
        call_count["n"] += 1
        if call_count["n"] == 3:
            raise RuntimeError("Simulated DB crash")
        return orig_create(self, data)

    monkeypatch.setattr(SQLStore, "create_investment", flaky_create)
    fail_res = client.post(
        f"/api/smart-import/jobs/{job_id}/commit",
        json={"item_ids": item_ids},
    )
    assert fail_res.status_code == 500
    assert "Nothing was imported" in fail_res.json()["detail"]
    assert len(client.get("/api/investments").json()) == 0
    monkeypatch.setattr(SQLStore, "create_investment", orig_create)

    # 2. Commit succeeds for all 6 LIC items
    ok_res = client.post(
        f"/api/smart-import/jobs/{job_id}/commit",
        json={"item_ids": item_ids},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["created_investments"] == 6
    assert len(client.get("/api/investments").json()) == 6

    # 3. Old job SimpleNamespace WITHOUT profile_id attribute falls back safely to active profile
    from app.store import SQLStore as _SQLStore

    orig_get_job = _SQLStore.get_import_job

    def legacy_job(self, jid, profile_id=None):
        real = orig_get_job(self, jid, profile_id=profile_id)
        if not real:
            return None
        return SimpleNamespace(
            id=real.id,
            status=real.status,
            file_names_json=real.file_names_json,
            summary_json=real.summary_json,
            error_message=real.error_message,
            created_at=real.created_at,
            updated_at=real.updated_at,
            expires_at=real.expires_at,
            items=real.items,
        )

    monkeypatch.setattr(_SQLStore, "get_import_job", legacy_job)
    legacy_commit = client.post(
        f"/api/smart-import/jobs/{job_id}/commit",
        json={"item_ids": [item_ids[0]]},
    )
    assert legacy_commit.status_code == 200

    # 4. Job belonging to another user's profile is rejected with 403
    def foreign_job(self, jid, profile_id=None):
        real = orig_get_job(self, jid, profile_id=profile_id)
        if not real:
            return None
        return SimpleNamespace(
            id=real.id,
            profile_id=999999,
            status=real.status,
            file_names_json=real.file_names_json,
            summary_json=real.summary_json,
            error_message=real.error_message,
            created_at=real.created_at,
            updated_at=real.updated_at,
            expires_at=real.expires_at,
            items=real.items,
        )

    monkeypatch.setattr(_SQLStore, "get_import_job", foreign_job)
    forbidden_res = client.post(
        f"/api/smart-import/jobs/{job_id}/commit",
        json={"item_ids": [item_ids[0]]},
    )
    assert forbidden_res.status_code == 403
    assert si_router is not None


