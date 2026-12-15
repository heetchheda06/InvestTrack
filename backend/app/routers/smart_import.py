from __future__ import annotations

import io
import json
import logging
import os
import shutil
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from sqlalchemy.orm import sessionmaker

logger = logging.getLogger("investtrack.smart_import")

from ..calculations import calculate_fd_maturity, diff_tenure
from ..database import SessionLocal
from ..models import ASSET_TYPES, TRANSACTION_TYPES
from ..security import get_active_profile, get_current_user, get_unlocked_profile_ids
from ..smart_import.extractor import (
    DOCUMENT_TYPE_LABELS,
    DOCUMENT_TYPES,
    extract_documents,
    parse_flexible_date,
    parse_indian_number,
)
from ..smart_import.parser import (
    MAX_FILES_PER_BATCH,
    PasswordProtectedPDFError,
    UnreadableFileError,
    UnsupportedFileError,
    mask_identifier_display,
    parse_uploaded_file,
    validate_file_magic,
)
from ..store import MongoStore, SQLStore, get_store

router = APIRouter(prefix="/api/smart-import", tags=["smart-import"])

TEMP_ROOT = os.path.join(tempfile.gettempdir(), "investtrack_smart_import")
os.makedirs(TEMP_ROOT, exist_ok=True)


def _check_upload_rate_limit(store, client_ip: str, max_calls: int = 20, window_seconds: int = 60) -> None:
    if not store.check_and_record_rate_limit(f"smart_import:{client_ip}", max_calls, window_seconds):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many Smart Import uploads. Please wait a minute and try again.",
        )


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _cleanup_old_temp_dirs() -> None:
    cutoff = datetime.now(timezone.utc).timestamp() - 3600
    try:
        for entry in os.scandir(TEMP_ROOT):
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry.path, ignore_errors=True)
    except Exception:
        pass


_USER_LAYOUT_HINTS: dict[int, dict[str, str]] = {}
_USER_COLUMN_MAPPINGS: dict[int, dict[str, dict[str, str]]] = {}


def _get_bg_store(db_bind=None):
    if os.getenv("MONGODB_URI"):
        return MongoStore(), None
    if db_bind is not None:
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=db_bind)
        db = SessionMaker()
        return SQLStore(db), db
    db = SessionLocal()
    return SQLStore(db), db


def _process_job_files(
    job_id: str,
    temp_dir: str,
    file_records: list[dict[str, Any]],
    pdf_password: Optional[str] = None,
    db_bind=None,
    user_id: Optional[int] = None,
    forced_types: Optional[dict[str, str]] = None,
    column_mappings: Optional[dict[str, dict[str, str]]] = None,
) -> None:
    store, db = _get_bg_store(db_bind=db_bind)
    keep_temp = False
    try:
        store.update_import_job(job_id, {"status": "reading"})
        parsed_docs = []
        updated_files = []

        for rec in file_records:
            fpath = rec["temp_path"]
            fname = rec["name"]
            fsize = rec["size"]
            try:
                with open(fpath, "rb") as fh:
                    raw = fh.read()
                doc = parse_uploaded_file(fname, raw, pdf_password=pdf_password)
                parsed_docs.append(doc)
                updated_files.append(
                    {"name": fname, "size": fsize, "status": "parsed", "error": None}
                )
            except PasswordProtectedPDFError as exc:
                keep_temp = True
                updated_files.append(
                    {"name": fname, "size": fsize, "status": "needs_password", "error": str(exc)}
                )
                store.update_import_job(
                    job_id,
                    {
                        "status": "needs_password",
                        "file_names_json": json.dumps(updated_files),
                        "error_message": str(exc),
                    },
                )
                return
            except (UnsupportedFileError, UnreadableFileError) as exc:
                updated_files.append(
                    {"name": fname, "size": fsize, "status": "error", "error": str(exc)}
                )
            except Exception as exc:
                updated_files.append(
                    {"name": fname, "size": fsize, "status": "error", "error": f"Couldn't read this file ({type(exc).__name__})."}
                )

        if not parsed_docs:
            store.update_import_job(
                job_id,
                {
                    "status": "failed",
                    "file_names_json": json.dumps(updated_files),
                    "error_message": "We couldn't find any readable investment details in these files.",
                },
            )
            return

        store.update_import_job(
            job_id,
            {"status": "extracting", "file_names_json": json.dumps(updated_files)},
        )
        existing_invs = store.list_investments(profile_id=getattr(store.get_import_job(job_id), "profile_id", None))

        store.update_import_job(job_id, {"status": "categorising"})
        hints = _USER_LAYOUT_HINTS.get(user_id or 0)
        saved_col_maps = _USER_COLUMN_MAPPINGS.get(user_id or 0, {})
        eff_col_maps = {**saved_col_maps, **(column_mappings or {})}
        items_data, summary = extract_documents(
            parsed_docs,
            existing_invs,
            forced_types=forced_types,
            user_layout_hints=hints,
            column_mappings=eff_col_maps,
        )

        # Keep temp dir briefly (max 1h) only if user might re-classify, deleted on commit or 1h cleanup
        keep_temp = True
        store.replace_import_items(job_id, items_data)
        store.update_import_job(
            job_id,
            {
                "status": "ready",
                "summary_json": json.dumps(summary),
                "error_message": None,
            },
        )
    except Exception as exc:
        store.update_import_job(
            job_id,
            {"status": "failed", "error_message": f"Processing failed: {type(exc).__name__}"},
        )
    finally:
        if db is not None:
            db.close()
        if not keep_temp:
            shutil.rmtree(temp_dir, ignore_errors=True)


def _serialize_job(job) -> dict[str, Any]:
    items = []
    for it in job.items:
        extracted = json.loads(it.extracted_json)
        masked_id = (
            mask_identifier_display(extracted.get("policy_number"))
            or mask_identifier_display(extracted.get("fd_number"))
            or mask_identifier_display(extracted.get("folio_number"))
        )
        items.append(
            {
                "id": it.id,
                "job_id": it.job_id,
                "category": it.category,
                "confidence": it.confidence,
                "status": it.status,
                "action": it.action,
                "duplicate_of_id": it.duplicate_of_id,
                "duplicate_of_name": it.duplicate_of_name,
                "extracted": extracted,
                "masked_identifier": masked_id,
                "source_ref": json.loads(it.source_ref_json or "{}"),
                "warnings": json.loads(it.warnings_json or "[]"),
                "needs_attention": it.needs_attention,
            }
        )
    return {
        "id": job.id,
        "status": job.status,
        "files": json.loads(job.file_names_json or "[]"),
        "summary": json.loads(job.summary_json) if job.summary_json else None,
        "error_message": job.error_message,
        "created_at": job.created_at.isoformat(),
        "expires_at": job.expires_at.isoformat(),
        "items": items,
    }


@router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_files_for_smart_import(
    request: Request,
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    pdf_password: Optional[str] = Form(default=None),
    target_profile_id: Optional[int] = Form(default=None),
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    client_ip = request.client.host if request.client else "unknown"
    _check_upload_rate_limit(store, client_ip)
    if not store.check_and_record_rate_limit(f"smart_import_daily:{user.id}", max_calls=100, window_seconds=86400):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You've reached today's file reading limit. Please try again tomorrow.",
        )
    _cleanup_old_temp_dirs()

    if target_profile_id is not None:
        target_prof = store.get_profile(target_profile_id, owner_user_id=user.id)
        if not target_prof:
            raise HTTPException(status_code=404, detail="Target profile not found.")
        if getattr(target_prof, "pin_hash", None) and target_prof.id not in get_unlocked_profile_ids(request, user.id):
            raise HTTPException(status_code=403, detail="Target profile is locked.")
        active_pid = target_prof.id
    else:
        active_pid = get_active_profile(request, user=user, store=store).id

    if not files:
        raise HTTPException(status_code=400, detail="Please upload at least one file.")
    if len(files) > MAX_FILES_PER_BATCH:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {MAX_FILES_PER_BATCH} files allowed per import.",
        )

    job_id = str(uuid.uuid4())
    temp_dir = os.path.join(TEMP_ROOT, job_id)
    os.makedirs(temp_dir, exist_ok=True)

    file_records: list[dict[str, Any]] = []
    public_files: list[dict[str, Any]] = []

    try:
        for f in files:
            raw = await f.read()
            fname = os.path.basename(f.filename or "upload.bin")
            try:
                ext = validate_file_magic(fname, raw)
            except (UnsupportedFileError, UnreadableFileError) as exc:
                shutil.rmtree(temp_dir, ignore_errors=True)
                raise HTTPException(status_code=422, detail=str(exc))

            rand_name = f"{uuid.uuid4().hex}{ext}"
            temp_path = os.path.join(temp_dir, rand_name)
            with open(temp_path, "wb") as out:
                out.write(raw)

            file_records.append(
                {"name": fname, "size": len(raw), "temp_path": temp_path}
            )
            public_files.append(
                {"name": fname, "size": len(raw), "status": "uploading", "error": None}
            )

        expires_at = _utc_now_naive() + timedelta(hours=24)
        store.create_import_job(
            job_id=job_id,
            status="uploading",
            file_names_json=json.dumps(public_files),
            expires_at=expires_at,
            profile_id=active_pid,
        )
    except HTTPException:
        raise
    except Exception as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Upload failed: {type(exc).__name__}")

    db_bind = store.db.get_bind() if isinstance(store, SQLStore) else None
    background_tasks.add_task(
        _process_job_files, job_id, temp_dir, file_records, pdf_password, db_bind
    )
    return {"job_id": job_id, "status": "uploading"}


class UnlockPdfRequest(BaseModel):
    password: str


@router.post("/jobs/{job_id}/unlock")
def unlock_pdf_job(
    job_id: str,
    payload: UnlockPdfRequest,
    background_tasks: BackgroundTasks,
    store=Depends(get_store),
):
    job = store.get_import_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found.")
    temp_dir = os.path.join(TEMP_ROOT, job_id)
    if not os.path.isdir(temp_dir):
        raise HTTPException(
            status_code=410,
            detail="Temporary files have expired. Please upload the PDF again.",
        )

    orig_files = json.loads(job.file_names_json or "[]")
    disk_files = sorted(os.listdir(temp_dir))
    if not disk_files:
        raise HTTPException(status_code=410, detail="Temporary files not found.")

    file_records = []
    for idx, fname_disk in enumerate(disk_files):
        meta = orig_files[idx] if idx < len(orig_files) else {"name": fname_disk, "size": 0}
        file_records.append(
            {
                "name": meta["name"],
                "size": meta.get("size", 0),
                "temp_path": os.path.join(temp_dir, fname_disk),
            }
        )

    db_bind = store.db.get_bind() if isinstance(store, SQLStore) else None
    background_tasks.add_task(
        _process_job_files, job_id, temp_dir, file_records, payload.password, db_bind
    )
    return {"job_id": job_id, "status": "reading"}


@router.get("/jobs/{job_id}")
def get_import_job_status(
    job_id: str,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    job = store.get_import_job(job_id, profile_id=profile.id)
    if not job:
        job = store.get_import_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Import job not found.")
        if job.profile_id and not store.get_profile(job.profile_id, owner_user_id=profile.owner_user_id):
            raise HTTPException(status_code=404, detail="Import job not found.")
    return _serialize_job(job)


@router.get("/document-types")
def list_document_types():
    return [{"value": k, "label": v} for k, v in DOCUMENT_TYPE_LABELS.items()]


class ReclassifyRequest(BaseModel):
    file_name: str
    document_type: str


@router.post("/jobs/{job_id}/reclassify")
def reclassify_job_file(
    job_id: str,
    payload: ReclassifyRequest,
    user=Depends(get_current_user),
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    if payload.document_type not in DOCUMENT_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported document type.")
    job = store.get_import_job(job_id, profile_id=profile.id) or store.get_import_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found.")

    summary_prev = json.loads(job.summary_json) if job.summary_json else {}
    for rep in summary_prev.get("file_reports", []):
        if rep.get("file_name") == payload.file_name and rep.get("layout_signature"):
            _USER_LAYOUT_HINTS.setdefault(user.id, {})[rep["layout_signature"]] = payload.document_type

    temp_dir = os.path.join(TEMP_ROOT, job_id)
    if os.path.isdir(temp_dir):
        orig_files = json.loads(job.file_names_json or "[]")
        disk_files = sorted(os.listdir(temp_dir))
        file_records = []
        for idx, fname_disk in enumerate(disk_files):
            meta = orig_files[idx] if idx < len(orig_files) else {"name": fname_disk, "size": 0}
            file_records.append(
                {"name": meta["name"], "size": meta.get("size", 0), "temp_path": os.path.join(temp_dir, fname_disk)}
            )
        db_bind = store.db.get_bind() if isinstance(store, SQLStore) else None
        _process_job_files(
            job_id,
            temp_dir,
            file_records,
            db_bind=db_bind,
            user_id=user.id,
            forced_types={payload.file_name: payload.document_type},
        )
    if isinstance(store, SQLStore):
        store.db.expire_all()
    updated = store.get_import_job(job_id, profile_id=profile.id) or store.get_import_job(job_id)
    return _serialize_job(updated)


class RemapColumnsRequest(BaseModel):
    file_name: str
    layout_signature: Optional[str] = None
    mapping: dict[str, str]


@router.post("/jobs/{job_id}/remap-columns")
def remap_job_columns(
    job_id: str,
    payload: RemapColumnsRequest,
    user=Depends(get_current_user),
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    job = store.get_import_job(job_id, profile_id=profile.id) or store.get_import_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found.")

    user_maps = _USER_COLUMN_MAPPINGS.setdefault(user.id, {})
    if payload.layout_signature:
        user_maps[payload.layout_signature] = payload.mapping
    user_maps[payload.file_name] = payload.mapping

    temp_dir = os.path.join(TEMP_ROOT, job_id)
    if os.path.isdir(temp_dir):
        orig_files = json.loads(job.file_names_json or "[]")
        disk_files = sorted(os.listdir(temp_dir))
        file_records = []
        for idx, fname_disk in enumerate(disk_files):
            meta = orig_files[idx] if idx < len(orig_files) else {"name": fname_disk, "size": 0}
            file_records.append(
                {"name": meta["name"], "size": meta.get("size", 0), "temp_path": os.path.join(temp_dir, fname_disk)}
            )
        db_bind = store.db.get_bind() if isinstance(store, SQLStore) else None
        _process_job_files(
            job_id,
            temp_dir,
            file_records,
            db_bind=db_bind,
            user_id=user.id,
            column_mappings={payload.file_name: payload.mapping},
        )
    if isinstance(store, SQLStore):
        store.db.expire_all()
    updated = store.get_import_job(job_id, profile_id=profile.id) or store.get_import_job(job_id)
    return _serialize_job(updated)


class UpdateImportItemRequest(BaseModel):
    category: Optional[str] = None
    action: Optional[str] = None
    extracted: Optional[dict[str, Any]] = None


@router.patch("/items/{item_id}")
def update_import_item_route(
    item_id: int, payload: UpdateImportItemRequest, store=Depends(get_store)
):
    updates: dict[str, Any] = {}
    if payload.category in ("stock_etf", "mutual_fund", "fd", "lic", "other"):
        updates["category"] = payload.category
    if payload.action in ("create", "merge", "update", "skip"):
        updates["action"] = payload.action
    if payload.extracted is not None:
        updates["extracted_json"] = json.dumps(payload.extracted)
    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update.")
    updated = store.update_import_item(item_id, updates)
    if not updated:
        raise HTTPException(status_code=404, detail="Import item not found.")
    return {"status": "ok", "id": updated.id}


class CommitImportRequest(BaseModel):
    item_ids: list[int]


def _to_date_obj(val: Any) -> Optional[date]:
    if not val:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    parsed = parse_flexible_date(str(val))
    if not parsed:
        return None
    try:
        return date.fromisoformat(parsed)
    except Exception:
        return None


def _to_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    return parse_indian_number(str(val))


def _to_int(val: Any) -> Optional[int]:
    num = _to_float(val)
    if num is None:
        return None
    return int(round(num))


def _to_str(val: Any, max_len: Optional[int] = None) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        s = json.dumps(val, ensure_ascii=False)
    else:
        s = str(val).strip()
    if not s:
        return None
    return s[:max_len] if max_len else s


@router.post("/jobs/{job_id}/commit")
def commit_import_job(
    job_id: str,
    payload: CommitImportRequest,
    request: Request,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    job = store.get_import_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found.")
    target_pid = getattr(job, "profile_id", None) or profile.id
    if not store.get_profile(target_pid, owner_user_id=profile.owner_user_id):
        raise HTTPException(
            status_code=403,
            detail="You don't have access to that family member's portfolio.",
        )

    selected = set(payload.item_ids)
    created_investments = 0
    updated_investments = 0
    created_transactions = 0
    by_category: dict[str, int] = {}
    created_inv_ids: list[int] = []
    created_tx_ids: list[int] = []
    prev_item_statuses: list[tuple[int, str]] = []

    try:
        for it in job.items:
            prev_item_statuses.append((it.id, getattr(it, "status", "pending")))
            if it.id not in selected or it.action == "skip":
                store.update_import_item(it.id, {"status": "skipped"})
                continue

            ext = json.loads(it.extracted_json) if it.extracted_json else {}
            cat = "stock_etf" if it.category == "stock" else it.category
            if cat not in ASSET_TYPES:
                cat = "other"
            by_category[cat] = by_category.get(cat, 0) + 1

            inv_payload: dict[str, Any] = {
                "name": (_to_str(ext.get("name"), 200) or "Imported Holding"),
                "asset_type": cat,
                "symbol": _to_str(ext.get("symbol"), 60),
                "platform": _to_str(ext.get("platform"), 120),
                "notes": _to_str(ext.get("notes")),
                "import_batch_id": job_id,
                "profile_id": target_pid,
            }

            if cat == "stock_etf":
                inv_payload["current_price"] = _to_float(ext.get("current_price")) or _to_float(ext.get("avg_buy_price"))
                inv_payload["start_date"] = _to_date_obj(ext.get("purchase_date"))
            elif cat == "mutual_fund":
                inv_payload["folio_number"] = _to_str(ext.get("folio_number"), 80)
                inv_payload["invested_amount"] = _to_float(ext.get("invested_amount"))
                inv_payload["current_value"] = _to_float(ext.get("current_value"))
                sip_st = _to_str(ext.get("sip_status")) or "none"
                inv_payload["sip_status"] = sip_st if sip_st in ("active", "stopped", "none") else "none"
                inv_payload["sip_amount"] = _to_float(ext.get("sip_amount"))
                inv_payload["sip_frequency"] = _to_str(ext.get("sip_frequency"), 30) or (
                    "monthly" if inv_payload["sip_status"] == "active" else None
                )
                inv_payload["sip_day"] = _to_int(ext.get("sip_day"))
                inv_payload["sip_start_date"] = _to_date_obj(ext.get("sip_start_date"))
            elif cat == "fd":
                p_amt = _to_float(ext.get("principal_amount"))
                rate = _to_float(ext.get("interest_rate"))
                s_date = _to_date_obj(ext.get("start_date"))
                m_date = _to_date_obj(ext.get("maturity_date"))
                comp = _to_str(ext.get("compounding_frequency"), 30) or "quarterly"
                t_val = _to_float(ext.get("tenure_value"))
                t_unit = _to_str(ext.get("tenure_unit"), 20) or "years"
                t_y = _to_int(ext.get("tenure_years"))
                t_m = _to_int(ext.get("tenure_months"))
                t_d = _to_int(ext.get("tenure_days"))
                if t_y is None and t_m is None and t_d is None and t_val:
                    if t_unit == "years":
                        t_y, t_m, t_d = int(t_val), 0, 0
                    elif t_unit == "months":
                        t_y, t_m, t_d = int(t_val) // 12, int(t_val) % 12, 0
                    elif t_unit == "days":
                        t_y, t_m, t_d = 0, int(t_val) // 30, int(t_val) % 30
                calc_mat, calc_mat_date = None, None
                try:
                    calc_mat, _, _, calc_mat_date = calculate_fd_maturity(
                        principal=p_amt,
                        interest_rate=rate,
                        tenure_value=int(t_val) if t_val is not None else None,
                        tenure_unit=t_unit,
                        start_date=s_date,
                        maturity_date=m_date,
                        compounding_frequency=comp,
                        tenure_years=t_y,
                        tenure_months=t_m,
                        tenure_days=t_d,
                    )
                except Exception:
                    pass
                final_mat_date = m_date or calc_mat_date
                if t_y is None and t_m is None and t_d is None and s_date and final_mat_date and final_mat_date > s_date:
                    t_y, t_m, t_d = diff_tenure(s_date, final_mat_date)
                manual_mat = _to_float(ext.get("maturity_amount"))
                inv_payload.update(
                    {
                        "fd_number": _to_str(ext.get("fd_number"), 80),
                        "principal_amount": p_amt,
                        "interest_rate": rate,
                        "tenure_years": t_y,
                        "tenure_months": t_m,
                        "tenure_days": t_d,
                        "tenure_value": int(t_val) if t_val is not None else None,
                        "tenure_unit": t_unit if t_val else None,
                        "compounding_frequency": comp,
                        "start_date": s_date,
                        "maturity_date": final_mat_date,
                        "maturity_amount": manual_mat if manual_mat is not None else calc_mat,
                        "maturity_amount_is_manual": manual_mat is not None,
                        "tds_note": _to_str(ext.get("tds_note"), 200),
                    }
                )
            elif cat == "lic":
                due_months = ext.get("premium_due_months")
                inv_payload.update(
                    {
                        "policy_number": _to_str(ext.get("policy_number"), 80),
                        "premium_amount": _to_float(ext.get("premium_amount")),
                        "premium_frequency": _to_str(ext.get("premium_frequency"), 30) or "yearly",
                        "premium_due_months_json": json.dumps(due_months) if isinstance(due_months, dict) and due_months else None,
                        "premium_due_day": _to_int(ext.get("premium_due_day")),
                        "sum_assured": _to_float(ext.get("sum_assured")),
                        "start_date": _to_date_obj(ext.get("start_date")),
                        "maturity_date": _to_date_obj(ext.get("maturity_date")),
                        "current_value": _to_float(ext.get("current_value")),
                    }
                )
            else:
                inv_payload.update(
                    {
                        "current_value": _to_float(ext.get("current_value")),
                        "interest_rate": _to_float(ext.get("interest_rate")),
                        "start_date": _to_date_obj(ext.get("start_date")),
                        "maturity_date": _to_date_obj(ext.get("maturity_date")),
                    }
                )

            target_inv = None
            if it.action in ("merge", "update") and it.duplicate_of_id:
                if it.action == "update":
                    upd = {
                        k: v
                        for k, v in inv_payload.items()
                        if v is not None and k not in ("import_batch_id", "asset_type", "profile_id")
                    }
                    target_inv = store.update_investment(it.duplicate_of_id, upd, profile_id=target_pid)
                    if target_inv:
                        updated_investments += 1
                else:
                    target_inv = store.get_investment(it.duplicate_of_id, profile_id=target_pid)
                    if target_inv:
                        updated_investments += 1

            if target_inv is None:
                target_inv = store.create_investment(inv_payload)
                created_inv_ids.append(target_inv.id)
                created_investments += 1

            txs = ext.get("transactions") or []
            if txs:
                for tx in txs:
                    if not isinstance(tx, dict):
                        continue
                    tx_date = _to_date_obj(tx.get("date")) or date.today()
                    qty = _to_float(tx.get("quantity"))
                    price = _to_float(tx.get("price"))
                    amt = _to_float(tx.get("amount"))
                    if qty and price is not None:
                        amt = round(float(qty) * float(price), 2)
                    if not amt or amt <= 0:
                        continue
                    tx_type = _to_str(tx.get("type"), 30) or "buy"
                    if tx_type not in TRANSACTION_TYPES:
                        tx_type = "buy"
                    created_tx = store.create_transaction(
                        {
                            "investment_id": target_inv.id,
                            "type": tx_type,
                            "date": tx_date,
                            "quantity": qty,
                            "price": price,
                            "amount": amt,
                            "fees": _to_float(tx.get("fees")) or 0.0,
                            "notes": _to_str(tx.get("notes")) or "Smart Import",
                            "import_batch_id": job_id,
                        }
                    )
                    created_tx_ids.append(created_tx.id)
                    created_transactions += 1
            elif it.action == "create":
                if cat == "stock_etf" and _to_float(ext.get("quantity")) and _to_float(ext.get("avg_buy_price")) is not None:
                    qty = _to_float(ext["quantity"]) or 0.0
                    pr = _to_float(ext["avg_buy_price"]) or 0.0
                    if qty > 0:
                        created_tx = store.create_transaction(
                            {
                                "investment_id": target_inv.id,
                                "type": "buy",
                                "date": _to_date_obj(ext.get("purchase_date")) or date.today(),
                                "quantity": qty,
                                "price": pr,
                                "amount": round(qty * pr, 2),
                                "fees": 0.0,
                                "notes": "Smart Import opening position",
                                "import_batch_id": job_id,
                            }
                        )
                        created_tx_ids.append(created_tx.id)
                        created_transactions += 1
                elif cat == "mutual_fund" and _to_float(ext.get("invested_amount")):
                    amt = _to_float(ext["invested_amount"]) or 0.0
                    if amt > 0:
                        created_tx = store.create_transaction(
                            {
                                "investment_id": target_inv.id,
                                "type": "sip" if ext.get("sip_status") == "active" else "buy",
                                "date": _to_date_obj(ext.get("sip_start_date")) or date.today(),
                                "amount": amt,
                                "fees": 0.0,
                                "notes": "Smart Import",
                                "import_batch_id": job_id,
                            }
                        )
                        created_tx_ids.append(created_tx.id)
                        created_transactions += 1
                elif cat == "fd" and _to_float(ext.get("principal_amount")):
                    amt = _to_float(ext["principal_amount"]) or 0.0
                    if amt > 0:
                        created_tx = store.create_transaction(
                            {
                                "investment_id": target_inv.id,
                                "type": "deposit",
                                "date": _to_date_obj(ext.get("start_date")) or date.today(),
                                "amount": amt,
                                "fees": 0.0,
                                "notes": "Smart Import FD deposit",
                                "import_batch_id": job_id,
                            }
                        )
                        created_tx_ids.append(created_tx.id)
                        created_transactions += 1

            store.update_import_item(it.id, {"status": "imported"})
    except HTTPException:
        raise
    except Exception:
        req_id = getattr(request.state, "request_id", "-")
        logger.exception("Smart Import commit failed [request_id=%s job_id=%s]", req_id, job_id)
        for tx_id in reversed(created_tx_ids):
            try:
                store.delete_transaction(tx_id, profile_id=target_pid)
            except Exception:
                pass
        for inv_id in reversed(created_inv_ids):
            try:
                store.delete_investment(inv_id, profile_id=target_pid)
            except Exception:
                pass
        for item_id, prev_status in prev_item_statuses:
            try:
                store.update_import_item(item_id, {"status": prev_status})
            except Exception:
                pass
        return JSONResponse(
            status_code=500,
            content={
                "detail": "We couldn't save these items. Nothing was imported. Please try again.",
                "request_id": req_id,
            },
        )

    store.update_import_job(job_id, {"status": "imported"})
    shutil.rmtree(os.path.join(TEMP_ROOT, job_id), ignore_errors=True)

    return {
        "batch_id": job_id,
        "created_investments": created_investments,
        "updated_investments": updated_investments,
        "created_transactions": created_transactions,
        "by_category": by_category,
    }


@router.post("/batches/{batch_id}/undo")
def undo_smart_import_batch(
    batch_id: str,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    job = store.get_import_job(batch_id)
    if job and job.expires_at < _utc_now_naive():
        raise HTTPException(
            status_code=410,
            detail="The 24-hour undo window for this import has expired.",
        )
    target_pid = (getattr(job, "profile_id", None) if job else None) or profile.id
    res = store.undo_import_batch(batch_id, profile_id=target_pid)
    if job:
        store.update_import_job(batch_id, {"status": "undone"})
    return res


@router.get("/template")
def download_smart_import_template():
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Investments"
    headers = [
        "Category",
        "Name",
        "Symbol",
        "Platform",
        "Quantity",
        "Avg Buy Price",
        "Current Price",
        "Invested Amount",
        "Current Value",
        "SIP Status",
        "SIP Amount",
        "Principal",
        "Interest Rate",
        "Tenure",
        "Compounding",
        "Start Date",
        "Maturity Date",
        "Policy Number",
        "Premium Amount",
        "Premium Frequency",
        "Sum Assured",
        "Notes",
    ]
    ws.append(headers)
    ws.append(
        [
            "stock_etf",
            "Reliance Industries",
            "RELIANCE.NS",
            "Zerodha Kite",
            10,
            2650,
            2890,
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "2024-06-15",
            "",
            "",
            "",
            "",
            "",
            "Core holding",
        ]
    )
    ws.append(
        [
            "mutual_fund",
            "HDFC Mid-Cap Opportunities",
            "HDFC-MCAP",
            "HDFC AMC",
            "",
            "",
            "",
            120000,
            142500,
            "active",
            10000,
            "",
            "",
            "",
            "",
            "2024-01-05",
            "",
            "",
            "",
            "",
            "",
            "Monthly SIP on 5th",
        ]
    )
    ws.append(
        [
            "fd",
            "SBI 2-Year FD",
            "",
            "State Bank of India",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            200000,
            7.0,
            "2 years",
            "quarterly",
            "2025-01-10",
            "2027-01-10",
            "",
            "",
            "",
            "",
            "Senior citizen FD",
        ]
    )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="investtrack_smart_import_template.xlsx"'
        },
    )
