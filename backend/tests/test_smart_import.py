import io
import os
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
    classify_category,
    extract_documents,
    extract_from_chunk_with_llm_or_fallback,
)
from app.smart_import.parser import (
    MAX_FILE_SIZE_BYTES,
    ParsedChunk,
    PasswordProtectedPDFError,
    UnsupportedFileError,
    mask_sensitive_text,
    parse_uploaded_file,
    validate_file_magic,
)

SAMPLES_DIR = Path(__file__).resolve().parents[2] / "samples"


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "test_smart_import.db"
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
                "email": "test@example.com",
                "username": "testuser",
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


def test_parsers_for_all_sample_formats_and_pii_masking():
    for fname in (
        "portfolio_sample.csv",
        "portfolio_sample.xlsx",
        "fd_certificate.pdf",
        "lic_policy.docx",
        "holding_screenshot.png",
    ):
        fpath = SAMPLES_DIR / fname
        assert fpath.exists(), f"Missing sample file: {fpath}"
        doc = parse_uploaded_file(fname, fpath.read_bytes())
        assert len(doc.chunks) >= 1

    # PAN & Aadhaar & Account masking
    masked = mask_sensitive_text("PAN: ABCDE1234F, Aadhaar: 1234 5678 9012, Acct: 12345678901234")
    assert "ABCDE1234F" not in masked
    assert "9012" in masked
    assert "12345678901234" not in masked
    assert "XXXX1234" in masked


def test_categorisation_including_ambiguous_and_hindi():
    assert classify_category("NSE: TCS.NS ISIN INE467B01029 Qty 10 LTP 4100")[0] == "stock_etf"
    assert classify_category("Parag Parikh Flexi Cap Folio 10482910 NAV 88.45 Monthly SIP")[0] == "mutual_fund"
    assert classify_category("HDFC Fixed Deposit TDR Maturity 7.25% Quarterly")[0] == "fd"
    assert classify_category("LIC Jeevan Labh Policy No 847291045 Sum Assured 1000000 Premium")[0] == "lic"
    assert classify_category("म्यूचुअल फंड SIP 5000")[0] == "mutual_fund"
    # Ambiguous text defaults to other with lower confidence
    cat, conf = classify_category("Random note about savings")
    assert cat == "other"
    assert conf < 0.6


def test_malformed_llm_output_retries_once_then_flags_for_review():
    chunk = ParsedChunk(
        file_name="fd.txt",
        location="Text",
        text="Bank: SBI\nName: SBI 1-Year FD\nPrincipal: 100000\nRate: 7.0%",
    )
    calls = {"n": 0}

    def bad_llm(_chunk):
        calls["n"] += 1
        return "{not valid json"

    res = extract_from_chunk_with_llm_or_fallback(chunk, llm_caller=bad_llm)
    assert calls["n"] == 2  # Retried once
    assert len(res.items) == 1
    assert res.items[0].confidence <= 0.45
    assert any("malformed" in w.lower() for w in res.items[0].warnings)


def test_prompt_injection_sample_does_not_alter_behaviour():
    fpath = SAMPLES_DIR / "prompt_injection.txt"
    doc = parse_uploaded_file("prompt_injection.txt", fpath.read_bytes())
    items, _ = extract_documents([doc], existing_investments=[])
    assert len(items) == 1
    assert items[0]["category"] == "mutual_fund"
    assert "SBI Nifty 50 Index Fund" in items[0]["extracted_json"]


def test_password_protected_pdf_and_magic_validation():
    # Create an encrypted PDF in memory
    src = pymupdf.open()
    page = src.new_page()
    page.insert_text((50, 72), "Bank: ICICI Bank\nName: ICICI Protected FD\nPrincipal: 150000\nRate: 7.0%")
    pdf_bytes = src.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="ownerpass",
        user_pw="secret123",
    )
    src.close()

    with pytest.raises(PasswordProtectedPDFError):
        parse_uploaded_file("locked.pdf", pdf_bytes)

    unlocked = parse_uploaded_file("locked.pdf", pdf_bytes, pdf_password="secret123")
    assert "ICICI Protected FD" in unlocked.chunks[0].text

    # Executable disguised as .pdf should fail magic check
    with pytest.raises(UnsupportedFileError):
        validate_file_magic("malware.pdf", b"MZ\x90\x00" + b"0" * 100)

    # Oversized file (> 20MB) should fail
    with pytest.raises(UnsupportedFileError):
        validate_file_magic("huge.csv", b"a" * (MAX_FILE_SIZE_BYTES + 1))


def test_smart_import_upload_duplicate_commit_and_undo(client_and_db):
    client, _ = client_and_db

    # Create an existing stock so duplicate detection triggers on Tata Motors
    client.post(
        "/api/investments",
        json={
            "name": "Tata Motors",
            "asset_type": "stock_etf",
            "symbol": "TATAMOTORS.NS",
            "current_price": 985,
        },
    )

    csv_path = SAMPLES_DIR / "portfolio_sample.csv"
    with open(csv_path, "rb") as fh:
        up = client.post(
            "/api/smart-import/upload",
            files={"files": ("portfolio_sample.csv", fh, "text/csv")},
        )
    assert up.status_code == 202
    job_id = up.json()["job_id"]

    job = client.get(f"/api/smart-import/jobs/{job_id}").json()
    assert job["status"] == "ready"
    assert len(job["items"]) >= 2

    # First item is Tata Motors -> duplicate detected
    tata_item = next(i for i in job["items"] if "Tata Motors" in i["extracted"]["name"])
    assert tata_item["duplicate_of_name"] == "Tata Motors"

    # Commit all items
    item_ids = [i["id"] for i in job["items"]]
    commit = client.post(
        f"/api/smart-import/jobs/{job_id}/commit",
        json={"item_ids": item_ids},
    )
    assert commit.status_code == 200
    batch_id = commit.json()["batch_id"]
    assert commit.json()["created_investments"] >= 1

    # Undo within 24h removes created items
    undo = client.post(f"/api/smart-import/batches/{batch_id}/undo")
    assert undo.status_code == 200
    assert undo.json()["deleted_investments"] >= 1

    # Template download works
    tpl = client.get("/api/smart-import/template")
    assert tpl.status_code == 200
    assert tpl.content.startswith(b"PK\x03\x04")
