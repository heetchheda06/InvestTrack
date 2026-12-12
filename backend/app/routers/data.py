import csv
import io
import json
from datetime import date, datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session, joinedload, selectinload

from ..database import get_db
from ..models import ASSET_TYPES, TRANSACTION_TYPES, Investment, Transaction, User
from ..schemas import InvestmentCreate, TransactionCreate
from ..security import (
    decrypt_backup_bytes,
    encrypt_backup_bytes,
    get_current_user,
    verify_secret,
)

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
]


def _parse_optional_float(val: Optional[str], field_name: str, row_num: int) -> Optional[float]:
    if val is None or val.strip() == "":
        return None
    try:
        return float(val.strip())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Row {row_num}: invalid number for '{field_name}': '{val}'.",
        )


@router.get("/transactions/csv")
def export_transactions_csv(db: Session = Depends(get_db)):
    txs = (
        db.query(Transaction)
        .options(joinedload(Transaction.investment))
        .order_by(Transaction.date.asc(), Transaction.id.asc())
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    for tx in txs:
        writer.writerow(
            [
                tx.investment.name if tx.investment else "",
                tx.investment.asset_type if tx.investment else "",
                tx.date.isoformat(),
                tx.type,
                "" if tx.quantity is None else tx.quantity,
                "" if tx.price is None else tx.price,
                tx.amount,
                tx.fees,
                tx.notes or "",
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
    file: UploadFile = File(...), db: Session = Depends(get_db)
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

    existing_investments = db.query(Investment).all()
    inv_lookup: dict[tuple[str, str], Investment] = {
        (inv.name.strip().lower(), inv.asset_type): inv for inv in existing_investments
    }

    created_investments = 0
    imported_transactions = 0

    try:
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
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Row {row_num}: 'name' is required.",
                )
            if asset_type not in ASSET_TYPES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Row {row_num}: invalid asset_type '{asset_type}'. Allowed: {', '.join(ASSET_TYPES)}",
                )
            if tx_type not in TRANSACTION_TYPES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Row {row_num}: invalid type '{tx_type}'. Allowed: {', '.join(TRANSACTION_TYPES)}",
                )
            try:
                tx_date = date.fromisoformat(tx_date_str)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Row {row_num}: invalid date '{tx_date_str}'. Expected YYYY-MM-DD.",
                )

            quantity = _parse_optional_float(row.get("quantity"), "quantity", row_num)
            price = _parse_optional_float(row.get("price"), "price", row_num)
            amount = _parse_optional_float(row.get("amount"), "amount", row_num)
            fees = _parse_optional_float(row.get("fees"), "fees", row_num) or 0.0
            notes = row.get("notes") or None

            if quantity is not None and price is not None:
                amount = round(quantity * price, 2)
            elif amount is None or amount <= 0:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Row {row_num}: 'amount' > 0 is required when quantity and price are not both provided.",
                )

            if quantity is not None and quantity <= 0:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Row {row_num}: 'quantity' must be greater than 0.",
                )
            if price is not None and price < 0:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Row {row_num}: 'price' cannot be negative.",
                )
            if fees < 0:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Row {row_num}: 'fees' cannot be negative.",
                )

            key = (name.lower(), asset_type)
            inv = inv_lookup.get(key)
            if inv is None:
                inv = Investment(
                    name=name,
                    asset_type=asset_type,
                    current_price=price if price is not None else None,
                )
                db.add(inv)
                db.flush()
                inv_lookup[key] = inv
                created_investments += 1

            tx = Transaction(
                investment_id=inv.id,
                type=tx_type,
                date=tx_date,
                quantity=quantity,
                price=price,
                amount=amount,
                fees=fees,
                notes=notes,
            )
            db.add(tx)
            imported_transactions += 1

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to import CSV: {exc}",
        )

    return {
        "created_investments": created_investments,
        "imported_transactions": imported_transactions,
    }


class BackupRequest(BaseModel):
    password: str = Field(..., min_length=8, max_length=200)


@router.post("/backup")
def export_backup(payload_req: BackupRequest, db: Session = Depends(get_db)):
    investments = (
        db.query(Investment)
        .options(selectinload(Investment.transactions))
        .order_by(Investment.id.asc())
        .all()
    )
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
    file: UploadFile = File(...),
    backup_password: str = Form(...),
    account_password: str = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_secret(account_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account password is incorrect.",
        )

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

    # Validate everything before modifying DB
    validated_entries: list[tuple[InvestmentCreate, list[dict[str, Any]]]] = []
    try:
        for idx, item in enumerate(data["investments"]):
            txs_raw = item.get("transactions", [])
            inv_data = {k: v for k, v in item.items() if k != "transactions"}
            inv_schema = InvestmentCreate(**inv_data)
            for tx_raw in txs_raw:
                TransactionCreate(investment_id=1, **tx_raw)
            validated_entries.append((inv_schema, txs_raw))
    except (ValidationError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Backup validation failed: {exc}",
        )

    try:
        db.query(Transaction).delete()
        db.query(Investment).delete()
        db.flush()

        inv_count = 0
        tx_count = 0
        for inv_schema, txs_raw in validated_entries:
            inv = Investment(**inv_schema.model_dump())
            db.add(inv)
            db.flush()
            inv_count += 1
            for tx_raw in txs_raw:
                tx_schema = TransactionCreate(investment_id=inv.id, **tx_raw)
                tx = Transaction(**tx_schema.model_dump())
                db.add(tx)
                tx_count += 1
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to restore backup: {exc}",
        )

    return {"restored_investments": inv_count, "restored_transactions": tx_count}
