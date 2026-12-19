import io
from datetime import date

import msoffcrypto
import openpyxl
import pytest
import pyzipper
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.export_engine import build_user_export_password
from app.main import app
from app.models import User
from app.security import CSRF_COOKIE_NAME


@pytest.fixture()
def client_and_db(tmp_path):
    db_file = tmp_path / "export_enc_test.db"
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
                "name": "Heet Test",
                "email": "heet@example.com",
                "username": "Heet",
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
            yield c, db, pw
        finally:
            db.close()
    app.dependency_overrides.clear()


def test_password_builder_normalization_and_secret_word():
    assert build_user_export_password("heet", "2000-01-01") == "heet01012000"
    assert build_user_export_password("  HeEt 06 ", date(2001, 2, 3)) == "heet0603022001"
    assert build_user_export_password("12345", "1995-11-09") == "1234509111995"
    assert build_user_export_password("heet", "2000-01-01", "mango") == "heetmango01012000"


def test_dob_blocking_reauth_and_all_format_encryption(client_and_db):
    client, db, pw = client_and_db

    # 1. Blocked when DOB is missing
    blocked = client.post(
        "/api/data/export-all",
        json={"format": "xlsx", "account_password": pw},
    )
    assert blocked.status_code == 400
    assert "date of birth" in blocked.json()["detail"].lower()

    blocked_get = client.get("/api/data/export-all")
    assert blocked_get.status_code == 400

    # 2. Updating DOB without password/PIN fails with 401
    unauth = client.put("/api/auth/profile", json={"date_of_birth": "2000-01-01"})
    assert unauth.status_code == 401

    # 3. Updating DOB with password succeeds & stores encrypted in DB
    upd = client.put(
        "/api/auth/profile",
        json={"date_of_birth": "2000-01-01", "current_password": pw},
    )
    assert upd.status_code == 200
    assert upd.json()["user"]["date_of_birth"] == "2000-01-01"

    raw_user = db.query(User).first()
    assert raw_user.date_of_birth_enc == "2000-01-01"

    # 4. Excel (.xlsx) encrypted with msoffcrypto-tool
    xlsx_res = client.post(
        "/api/data/export-all",
        json={"format": "xlsx", "account_password": pw},
    )
    assert xlsx_res.status_code == 200
    with pytest.raises(Exception):
        openpyxl.load_workbook(io.BytesIO(xlsx_res.content))
    off = msoffcrypto.OfficeFile(io.BytesIO(xlsx_res.content))
    with pytest.raises(Exception):
        off.load_key(password="wrongpassword")
        off.decrypt(io.BytesIO())
    dec = io.BytesIO()
    off = msoffcrypto.OfficeFile(io.BytesIO(xlsx_res.content))
    off.load_key(password="heet01012000")
    off.decrypt(dec)
    dec.seek(0)
    wb = openpyxl.load_workbook(dec)
    assert "Summary" in wb.sheetnames

    # 5. CSV (.zip) encrypted with pyzipper AES-256
    csv_res = client.post(
        "/api/data/export-all",
        json={"format": "csv", "account_password": pw},
    )
    assert csv_res.status_code == 200
    with pyzipper.AESZipFile(io.BytesIO(csv_res.content)) as zf:
        with pytest.raises(Exception):
            zf.read("Summary.csv", pwd=b"wrong")
        summary_csv = zf.read("Summary.csv", pwd=b"heet01012000").decode("utf-8-sig")
        assert "Invested" in summary_csv

    # 6. PDF encrypted with pypdf AES-256
    pdf_res = client.post(
        "/api/data/export-all",
        json={"format": "pdf", "account_password": pw},
    )
    assert pdf_res.status_code == 200
    reader = PdfReader(io.BytesIO(pdf_res.content))
    assert reader.is_encrypted
    assert reader.decrypt("wrong") == 0
    assert reader.decrypt("heet01012000") > 0

    # 7. Adding secret word changes password for new downloads only
    upd_sw = client.put(
        "/api/auth/profile",
        json={"secret_word": "vault", "current_pin": "2580"},
    )
    assert upd_sw.status_code == 200
    assert upd_sw.json()["user"]["has_secret_word"] is True
    assert "secret_word" not in upd_sw.json()["user"]

    pdf_res2 = client.post(
        "/api/data/export-all",
        json={"format": "pdf", "account_password": pw},
    )
    assert pdf_res2.status_code == 200
    reader2 = PdfReader(io.BytesIO(pdf_res2.content))
    assert reader2.decrypt("heet01012000") == 0
    assert reader2.decrypt("heetvault01012000") > 0
