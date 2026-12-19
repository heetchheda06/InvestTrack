import csv
import io
import json
from datetime import date, datetime, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from ..export_engine import (
    build_csv_zip_bytes,
    build_encrypted_zip,
    build_excel_bytes,
    build_export_filename,
    build_pdf_summary_bytes,
    build_user_export_password,
    collect_export_dataset,
)
from ..models import ASSET_TYPES, TRANSACTION_TYPES
from ..schemas import InvestmentCreate, TransactionCreate
from ..security import (
    decrypt_backup_bytes,
    encrypt_backup_bytes,
    get_active_profile,
    get_current_user,
    get_unlocked_profile_ids,
    parse_device_info,
    send_security_alert_email,
    verify_secret,
    verify_totp_code,
)
from ..store import get_store

router = APIRouter(prefix="/api/data", tags=["data"])

CSV_COLUMNS = [
    "name",
    "asset_type",
    "date",
    "type",
    "quantity",
    "price",
    "amount",
    "fees",
    "notes",
    "sip_status",
    "sip_amount",
    "principal",
    "rate",
    "tenure",
    "tenure_years",
    "tenure_months",
    "tenure_days",
    "compounding",
    "maturity_amount",
]


def _parse_tenure(val: Optional[str]) -> tuple[Optional[int], Optional[str]]:
    if not val or not val.strip():
        return None, None
    parts = val.strip().lower().split()
    try:
        num = int(float(parts[0]))
    except ValueError:
        return None, None
    if num <= 0:
        return None, None
    unit = "years"
    if len(parts) > 1:
        u = parts[1]
        if u.startswith("m"):
            unit = "months"
        elif u.startswith("d"):
            unit = "days"
        else:
            unit = "years"
    return num, unit


def _parse_optional_float(val: Optional[str], field_name: str, row_num: int) -> Optional[float]:
    if val is None or val.strip() == "":
        return None
    try:
        return float(val.strip())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Row {row_num}: invalid number for '{field_name}': '{val}'.",
        )


@router.get("/transactions/csv")
def export_transactions_csv(
    profile=Depends(get_active_profile), store=Depends(get_store)
):
    txs = store.export_all_transactions_asc(profile_id=profile.id)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    for tx in txs:
        inv = tx.investment
        tenure_str = ""
        t_y = getattr(inv, "tenure_years", None) if inv else None
        t_m = getattr(inv, "tenure_months", None) if inv else None
        t_d = getattr(inv, "tenure_days", None) if inv else None
        if inv and (t_y is not None or t_m is not None or t_d is not None):
            parts = []
            if t_y:
                parts.append(f"{t_y}y")
            if t_m:
                parts.append(f"{t_m}m")
            if t_d:
                parts.append(f"{t_d}d")
            tenure_str = " ".join(parts)
        elif inv and getattr(inv, "tenure_value", None):
            tenure_str = f"{inv.tenure_value} {getattr(inv, 'tenure_unit', None) or 'years'}"
        writer.writerow(
            [
                inv.name if inv else "",
                inv.asset_type if inv else "",
                tx.date.isoformat(),
                tx.type,
                "" if tx.quantity is None else tx.quantity,
                "" if tx.price is None else tx.price,
                tx.amount,
                tx.fees,
                tx.notes or "",
                (getattr(inv, "sip_status", None) or "") if inv else "",
                "" if (not inv or getattr(inv, "sip_amount", None) is None) else inv.sip_amount,
                "" if (not inv or getattr(inv, "principal_amount", None) is None) else inv.principal_amount,
                "" if (not inv or getattr(inv, "interest_rate", None) is None) else inv.interest_rate,
                tenure_str,
                "" if t_y is None else t_y,
                "" if t_m is None else t_m,
                "" if t_d is None else t_d,
                (getattr(inv, "compounding_frequency", None) or "") if inv else "",
                "" if (not inv or getattr(inv, "maturity_amount", None) is None) else inv.maturity_amount,
            ]
        )

    output.seek(0)
    filename = f"investtrack_transactions_{date.today().isoformat()}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/transactions/csv")
async def import_transactions_csv(
    file: UploadFile = File(...),
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    raw_bytes = await file.read()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file must be UTF-8 encoded.",
        )

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file is empty or missing headers.",
        )

    headers = {h.strip().lower() for h in reader.fieldnames if h}
    required_headers = {"name", "asset_type", "date", "type"}
    missing = required_headers - headers
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"CSV is missing required columns: {', '.join(sorted(missing))}",
        )

    existing_investments = store.list_investments(profile_id=profile.id)
    inv_lookup: dict[tuple[str, str], Any] = {
        (inv.name.strip().lower(), inv.asset_type): inv for inv in existing_investments
    }

    parsed_rows = []
    for row_num, raw_row in enumerate(reader, start=2):
        row = {k.strip().lower(): (v.strip() if v is not None else "") for k, v in raw_row.items() if k}
        if not any(row.values()):
            continue

        name = row.get("name", "")
        asset_type = row.get("asset_type", "")
        tx_date_str = row.get("date", "")
        tx_type = row.get("type", "").lower()

        if not name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row_num}: 'name' is required.",
            )
        if asset_type not in ASSET_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row_num}: invalid asset_type '{asset_type}'. Allowed: {', '.join(ASSET_TYPES)}",
            )
        if tx_type not in TRANSACTION_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row_num}: invalid type '{tx_type}'. Allowed: {', '.join(TRANSACTION_TYPES)}",
            )
        try:
            tx_date = date.fromisoformat(tx_date_str)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row_num}: invalid date '{tx_date_str}'. Expected YYYY-MM-DD.",
            )

        quantity = _parse_optional_float(row.get("quantity"), "quantity", row_num)
        price = _parse_optional_float(row.get("price"), "price", row_num)
        amount = _parse_optional_float(row.get("amount"), "amount", row_num)
        fees = _parse_optional_float(row.get("fees"), "fees", row_num) or 0.0
        notes = row.get("notes") or None
        sip_status = (row.get("sip_status") or "").lower() or None
        sip_amount = _parse_optional_float(row.get("sip_amount"), "sip_amount", row_num)
        principal = _parse_optional_float(row.get("principal"), "principal", row_num)
        rate = _parse_optional_float(row.get("rate"), "rate", row_num)
        tenure_val, tenure_unit = _parse_tenure(row.get("tenure"))
        compounding = (row.get("compounding") or "").lower() or None
        maturity_amount = _parse_optional_float(row.get("maturity_amount"), "maturity_amount", row_num)

        if quantity is not None and price is not None:
            amount = round(quantity * price, 2)
        elif amount is None or amount <= 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row_num}: 'amount' > 0 is required when quantity and price are not both provided.",
            )

        if quantity is not None and quantity <= 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row_num}: 'quantity' must be greater than 0.",
            )
        if price is not None and price < 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row_num}: 'price' cannot be negative.",
            )
        if fees < 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {row_num}: 'fees' cannot be negative.",
            )

        parsed_rows.append(
            {
                "name": name,
                "asset_type": asset_type,
                "tx_type": tx_type,
                "tx_date": tx_date,
                "quantity": quantity,
                "price": price,
                "amount": amount,
                "fees": fees,
                "notes": notes,
                "sip_status": sip_status if sip_status in ("active", "stopped", "none") else None,
                "sip_amount": sip_amount,
                "principal": principal,
                "rate": rate,
                "tenure_value": tenure_val,
                "tenure_unit": tenure_unit,
                "tenure_years": int(float(row["tenure_years"])) if (row.get("tenure_years") or "").strip() else None,
                "tenure_months": int(float(row["tenure_months"])) if (row.get("tenure_months") or "").strip() else None,
                "tenure_days": int(float(row["tenure_days"])) if (row.get("tenure_days") or "").strip() else None,
                "compounding": compounding,
                "maturity_amount": maturity_amount,
            }
        )

    created_investments = 0
    imported_transactions = 0
    for item in parsed_rows:
        key = (item["name"].lower(), item["asset_type"])
        inv = inv_lookup.get(key)
        if inv is None:
            inv_payload: dict[str, Any] = {
                "name": item["name"],
                "asset_type": item["asset_type"],
                "current_price": item["price"] if item["price"] is not None else None,
                "profile_id": profile.id,
            }
            if item["sip_status"]:
                inv_payload["sip_status"] = item["sip_status"]
            if item["sip_amount"] is not None:
                inv_payload["sip_amount"] = item["sip_amount"]
            if item["principal"] is not None:
                inv_payload["principal_amount"] = item["principal"]
            if item["rate"] is not None:
                inv_payload["interest_rate"] = item["rate"]
            if item["tenure_value"] is not None:
                inv_payload["tenure_value"] = item["tenure_value"]
                inv_payload["tenure_unit"] = item["tenure_unit"]
            if item["tenure_years"] is not None:
                inv_payload["tenure_years"] = item["tenure_years"]
            if item["tenure_months"] is not None:
                inv_payload["tenure_months"] = item["tenure_months"]
            if item["tenure_days"] is not None:
                inv_payload["tenure_days"] = item["tenure_days"]
            if item["compounding"]:
                inv_payload["compounding_frequency"] = item["compounding"]
            if item["maturity_amount"] is not None:
                inv_payload["maturity_amount"] = item["maturity_amount"]
                inv_payload["maturity_amount_is_manual"] = True
            inv = store.create_investment(inv_payload)
            inv_lookup[key] = inv
            created_investments += 1

        store.create_transaction(
            {
                "investment_id": inv.id,
                "type": item["tx_type"],
                "date": item["tx_date"],
                "quantity": item["quantity"],
                "price": item["price"],
                "amount": item["amount"],
                "fees": item["fees"],
                "notes": item["notes"],
            }
        )
        imported_transactions += 1

    return {
        "created_investments": created_investments,
        "imported_transactions": imported_transactions,
    }


class BackupRequest(BaseModel):
    password: str = Field(..., min_length=8, max_length=200)
    scope: str = Field(default="profile")


@router.post("/backup")
def export_backup(
    payload_req: BackupRequest,
    request: Request,
    profile=Depends(get_active_profile),
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    if payload_req.scope == "family":
        unlocked = get_unlocked_profile_ids(request, user.id)
        investments = []
        for p in store.list_profiles(user.id):
            if getattr(p, "pin_hash", None) and p.id not in unlocked:
                continue
            investments.extend(store.export_all_for_backup(profile_id=p.id))
    else:
        investments = store.export_all_for_backup(profile_id=profile.id)
    payload: dict[str, Any] = {
        "app": "InvestTrack",
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "investments": [],
    }
    for inv in investments:
        payload["investments"].append(
            {
                "name": inv.name,
                "asset_type": inv.asset_type,
                "symbol": inv.symbol,
                "platform": inv.platform,
                "current_price": inv.current_price,
                "current_value": inv.current_value,
                "interest_rate": inv.interest_rate,
                "start_date": inv.start_date.isoformat() if inv.start_date else None,
                "maturity_date": inv.maturity_date.isoformat() if inv.maturity_date else None,
                "policy_number": inv.policy_number,
                "sum_assured": inv.sum_assured,
                "premium_amount": inv.premium_amount,
                "premium_frequency": inv.premium_frequency,
                "folio_number": getattr(inv, "folio_number", None),
                "invested_amount": getattr(inv, "invested_amount", None),
                "sip_status": getattr(inv, "sip_status", None),
                "sip_amount": getattr(inv, "sip_amount", None),
                "sip_frequency": getattr(inv, "sip_frequency", None),
                "sip_day": getattr(inv, "sip_day", None),
                "sip_start_date": inv.sip_start_date.isoformat() if getattr(inv, "sip_start_date", None) else None,
                "sip_end_date": inv.sip_end_date.isoformat() if getattr(inv, "sip_end_date", None) else None,
                "sip_stop_date": inv.sip_stop_date.isoformat() if getattr(inv, "sip_stop_date", None) else None,
                "units_held_manual": getattr(inv, "units_held_manual", None),
                "fd_number": getattr(inv, "fd_number", None),
                "principal_amount": getattr(inv, "principal_amount", None),
                "tenure_years": getattr(inv, "tenure_years", None),
                "tenure_months": getattr(inv, "tenure_months", None),
                "tenure_days": getattr(inv, "tenure_days", None),
                "tenure_value": getattr(inv, "tenure_value", None),
                "tenure_unit": getattr(inv, "tenure_unit", None),
                "compounding_frequency": getattr(inv, "compounding_frequency", None),
                "fd_calc_method": getattr(inv, "fd_calc_method", None),
                "fd_day_count_basis": getattr(inv, "fd_day_count_basis", None),
                "fd_rounding_mode": getattr(inv, "fd_rounding_mode", None),
                "maturity_amount": getattr(inv, "maturity_amount", None),
                "maturity_amount_is_manual": bool(getattr(inv, "maturity_amount_is_manual", False)),
                "tds_note": getattr(inv, "tds_note", None),
                "status": inv.status,
                "notes": inv.notes,
                "transactions": [
                    {
                        "type": tx.type,
                        "date": tx.date.isoformat(),
                        "quantity": tx.quantity,
                        "price": tx.price,
                        "amount": tx.amount,
                        "fees": tx.fees,
                        "notes": tx.notes,
                    }
                    for tx in inv.transactions
                ],
            }
        )

    encrypted = encrypt_backup_bytes(
        json.dumps(payload, indent=2).encode("utf-8"), payload_req.password
    )
    filename = f"investtrack_backup_{date.today().isoformat()}.enc"
    return Response(
        content=encrypted,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/restore")
async def restore_backup(
    request: Request,
    file: UploadFile = File(...),
    backup_password: str = Form(...),
    account_password: str = Form(...),
    totp_code: Optional[str] = Form(default=None),
    target_profile_id: Optional[int] = Form(default=None),
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    if not user.password_hash or not verify_secret(account_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account password is incorrect.",
        )
    if getattr(user, "totp_enabled", False):
        if not totp_code or not verify_totp_code(getattr(user, "totp_secret_enc", None), totp_code):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Valid 2FA code is required to restore a backup.",
            )

    if target_profile_id is not None:
        target_prof = store.get_profile(target_profile_id, owner_user_id=user.id)
        if not target_prof:
            raise HTTPException(status_code=404, detail="Target profile not found.")
        if getattr(target_prof, "pin_hash", None) and target_prof.id not in get_unlocked_profile_ids(request, user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Target profile is locked. Unlock it first.",
            )
        restore_pid = target_prof.id
    else:
        restore_pid = get_active_profile(request, user=user, store=store).id

    raw = await file.read()
    try:
        decrypted = decrypt_backup_bytes(raw, backup_password)
        data = json.loads(decrypted.decode("utf-8"))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid backup file.",
        )

    if not isinstance(data, dict) or not isinstance(data.get("investments"), list):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Backup JSON must contain an 'investments' list.",
        )

    validated_entries: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    try:
        for item in data["investments"]:
            txs_raw = item.get("transactions", [])
            inv_data = {k: v for k, v in item.items() if k != "transactions"}
            inv_schema = InvestmentCreate(**inv_data, allow_missing_maturity_date=True)
            tx_dicts = []
            for tx_raw in txs_raw:
                tx_schema = TransactionCreate(investment_id=1, **tx_raw)
                tx_dicts.append(tx_schema.model_dump())
            validated_entries.append((inv_schema.model_dump(), tx_dicts))
    except (ValidationError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Backup validation failed: {exc}",
        )

    inv_count, tx_count = store.restore_all(validated_entries, profile_id=restore_pid)
    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(
        user.id,
        "backup_restored",
        target_id=str(restore_pid),
        details=f"Restored {inv_count} investments, {tx_count} transactions",
        device_info=dev,
        result="success",
    )
    send_security_alert_email(
        user.email,
        "Encrypted Backup Restored",
        f"A backup was restored ({inv_count} investments, {tx_count} transactions).",
        device_info=dev,
    )
    return {"restored_investments": inv_count, "restored_transactions": tx_count}


@router.get("/export-all")
def export_all_user_data(
    request: Request,
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    """Export all data owned by the authenticated user across unlocked profiles as an AES-256 encrypted zip."""
    if not getattr(user, "username", None) or not str(user.username).strip():
        raise HTTPException(status_code=400, detail="Add a username in Profile to protect your download.")
    dob_val = getattr(user, "date_of_birth_enc", None)
    if not dob_val:
        raise HTTPException(status_code=400, detail="Add your date of birth in Profile to protect your download.")
    file_pw = build_user_export_password(
        user.username,
        dob_val,
        getattr(user, "export_secret_word_enc", None),
    )
    profiles = store.list_profiles(user.id)
    unlocked = get_unlocked_profile_ids(request, user.id)
    export_profiles = []
    for p in profiles:
        if getattr(p, "pin_hash", None) and p.id not in unlocked:
            export_profiles.append({"id": p.id, "name": p.name, "relationship": p.relationship, "locked": True})
            continue
        invs = store.list_investments(profile_id=p.id)
        export_profiles.append(
            {
                "id": p.id,
                "name": p.name,
                "relationship": p.relationship,
                "dob": p.dob.isoformat() if p.dob else None,
                "notes": p.notes,
                "investments": [
                    {
                        "name": inv.name,
                        "asset_type": inv.asset_type,
                        "symbol": inv.symbol,
                        "platform": inv.platform,
                        "status": inv.status,
                        "notes": inv.notes,
                        "transactions": [
                            {
                                "type": tx.type,
                                "date": tx.date.isoformat(),
                                "quantity": tx.quantity,
                                "price": tx.price,
                                "amount": tx.amount,
                                "fees": tx.fees,
                                "notes": tx.notes,
                            }
                            for tx in inv.transactions
                        ],
                    }
                    for inv in invs
                ],
            }
        )
    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": {"name": user.name, "email": user.email, "username": user.username},
        "profiles": export_profiles,
    }
    zip_bytes = build_encrypted_zip(
        {f"investtrack_export_{date.today().isoformat()}.json": json.dumps(payload, indent=2).encode("utf-8")},
        password=file_pw,
    )
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="investtrack_export_{date.today().isoformat()}.zip"'
        },
    )


@router.get("/privacy")
def get_privacy_info():
    return {
        "stored_data": [
            "Account profile (name, email, username, Argon2id-hashed password and PIN, optional encrypted TOTP secret).",
            "Family profiles and portfolio records (policy numbers, FD numbers, folio numbers, and notes are encrypted at rest with AES-256-GCM).",
            "Session metadata (browser/OS, masked IP) and security activity logs (retained for 180 days).",
        ],
        "ai_processing": [
            "Only used when you explicitly trigger Smart Import and give consent.",
            "PAN, Aadhaar, bank account, and policy numbers are masked before sending extracted text to the AI model.",
            "Uploaded files are stored under random names in a private temporary folder and deleted immediately after import (or within 1 hour).",
        ],
    }


class ExportAllInvestmentsRequest(BaseModel):
    format: Literal["xlsx", "csv", "pdf"] = "xlsx"
    scope: Literal["profile", "family"] = "profile"
    category: str = "all"
    include_investments: bool = True
    include_transactions: bool = True
    include_alerts: bool = True
    include_summary: bool = True
    include_closed: bool = True
    mask_numbers: bool = True
    account_password: str = Field(..., min_length=1, max_length=200)
    profile_pin: Optional[str] = None
    file_password: Optional[str] = Field(default=None, max_length=200)


@router.post("/export-all")
def export_all_investments(
    req: ExportAllInvestmentsRequest,
    request: Request,
    profile=Depends(get_active_profile),
    user=Depends(get_current_user),
    store=Depends(get_store),
):
    if req.category != "all" and req.category not in ASSET_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported investment category.")

    if not getattr(user, "username", None) or not str(user.username).strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add a username in Profile to protect your download.",
        )
    dob_val = getattr(user, "date_of_birth_enc", None)
    if not dob_val:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add your date of birth in Profile to protect your download.",
        )

    pw_ok = bool(user.password_hash and verify_secret(req.account_password, user.password_hash))
    pin_ok = bool(user.pin_hash and verify_secret(req.account_password, user.pin_hash))
    if not (pw_ok or pin_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password or PIN.",
        )

    unlocked = get_unlocked_profile_ids(request, user.id)
    if req.scope == "profile" and getattr(profile, "pin_hash", None) and profile.id not in unlocked:
        if not req.profile_pin or not verify_secret(req.profile_pin, profile.pin_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Family member PIN is required.",
            )

    allowed = store.check_and_record_rate_limit(
        f"export_all:{user.id}", max_calls=10, window_seconds=3600
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many downloads. Please try again in an hour.",
        )

    skipped_locked: list[str] = []
    profiles_to_export = []
    if req.scope == "family":
        for p in store.list_profiles(user.id):
            if getattr(p, "pin_hash", None) and p.id not in unlocked:
                skipped_locked.append(p.name)
                continue
            profiles_to_export.append(p)
        member_label = "Everyone_in_Family"
        member_display = "Everyone in my family"
    else:
        profiles_to_export = [profile]
        member_label = profile.name
        member_display = profile.name

    profiles_with_data = []
    for p in profiles_to_export:
        invs = store.export_all_for_backup(profile_id=p.id)
        alert_states = store.list_alert_states(profile_id=p.id) if hasattr(store, "list_alert_states") else []
        profiles_with_data.append((p, invs, alert_states))

    dataset = collect_export_dataset(
        profiles_with_data,
        category=req.category,
        include_closed=req.include_closed,
        mask_numbers=req.mask_numbers,
        include_insurance_in_invested=bool(getattr(user, "include_insurance_in_invested", False)),
    )

    file_pw = build_user_export_password(
        user.username,
        dob_val,
        getattr(user, "export_secret_word_enc", None),
    )
    if req.format == "xlsx":
        raw_xlsx_name = build_export_filename(member_label, "xlsx", dataset["generated_at_ist"])
        out_bytes = build_excel_bytes(
            dataset,
            member_label=member_display,
            include_investments=req.include_investments,
            include_transactions=req.include_transactions,
            include_alerts=req.include_alerts,
            include_summary=req.include_summary,
            skipped_locked=skipped_locked,
            file_password=file_pw,
            filename_for_zip=raw_xlsx_name,
        )
        filename = raw_xlsx_name
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif req.format == "csv":
        out_bytes = build_csv_zip_bytes(
            dataset,
            member_label=member_display,
            include_investments=req.include_investments,
            include_transactions=req.include_transactions,
            include_alerts=req.include_alerts,
            include_summary=req.include_summary,
            file_password=file_pw,
        )
        filename = build_export_filename(member_label, "zip", dataset["generated_at_ist"])
        media_type = "application/zip"
    else:
        out_bytes = build_pdf_summary_bytes(
            dataset,
            member_label=member_display,
            file_password=file_pw,
        )
        filename = build_export_filename(member_label, "pdf", dataset["generated_at_ist"])
        media_type = "application/pdf"

    dev = parse_device_info(request.headers.get("user-agent"))
    store.add_audit_log(
        user.id,
        "data_exported",
        details=f"Downloaded {req.format.upper()} ({req.scope})",
        device_info=dev,
        result="success",
    )
    send_security_alert_email(
        user.email,
        "Your investment data was downloaded",
        (
            f"Your InvestTrack investment data ({req.format.upper()}) was downloaded. "
            "Your file is locked with your username followed by your date of birth (DDMMYYYY)."
        ),
        device_info=dev,
    )

    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
    }
    if skipped_locked:
        headers["X-Skipped-Locked"] = ", ".join(skipped_locked)

    return Response(content=out_bytes, media_type=media_type, headers=headers)
