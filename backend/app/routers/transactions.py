from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from ..database import get_db
from ..models import Investment, Transaction
from ..schemas import (
    AssetType,
    TransactionCreate,
    TransactionResponse,
    TransactionType,
    TransactionUpdate,
)

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


def _serialize_transaction(tx: Transaction) -> TransactionResponse:
    return TransactionResponse(
        id=tx.id,
        investment_id=tx.investment_id,
        investment_name=tx.investment.name if tx.investment else None,
        asset_type=tx.investment.asset_type if tx.investment else None,  # type: ignore[arg-type]
        type=tx.type,  # type: ignore[arg-type]
        date=tx.date,
        quantity=tx.quantity,
        price=tx.price,
        amount=tx.amount,
        fees=tx.fees,
        notes=tx.notes,
        created_at=tx.created_at,
    )


@router.get("", response_model=list[TransactionResponse])
def list_transactions(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    type: Optional[TransactionType] = None,
    investment_id: Optional[int] = None,
    asset_type: Optional[AssetType] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
):
    if start_date and end_date and end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_date cannot be earlier than start_date.",
        )

    query = db.query(Transaction).options(joinedload(Transaction.investment)).join(Investment)

    if start_date:
        query = query.filter(Transaction.date >= start_date)
    if end_date:
        query = query.filter(Transaction.date <= end_date)
    if type:
        query = query.filter(Transaction.type == type)
    if investment_id:
        query = query.filter(Transaction.investment_id == investment_id)
    if asset_type:
        query = query.filter(Investment.asset_type == asset_type)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            (Investment.name.ilike(term)) | (Transaction.notes.ilike(term))
        )

    txs = query.order_by(Transaction.date.desc(), Transaction.id.desc()).all()
    return [_serialize_transaction(tx) for tx in txs]


@router.post("", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_transaction(payload: TransactionCreate, db: Session = Depends(get_db)):
    inv = db.query(Investment).filter(Investment.id == payload.investment_id).first()
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Investment {payload.investment_id} not found.",
        )

    tx = Transaction(
        investment_id=payload.investment_id,
        type=payload.type,
        date=payload.date,
        quantity=payload.quantity,
        price=payload.price,
        amount=payload.amount,  # validated/computed by schema
        fees=payload.fees,
        notes=payload.notes,
    )
    db.add(tx)
    if payload.type == "maturity":
        inv.status = "closed"
    db.commit()
    db.refresh(tx)
    tx = (
        db.query(Transaction)
        .options(joinedload(Transaction.investment))
        .filter(Transaction.id == tx.id)
        .first()
    )
    return _serialize_transaction(tx)


@router.put("/{transaction_id}", response_model=TransactionResponse)
def update_transaction(
    transaction_id: int, payload: TransactionUpdate, db: Session = Depends(get_db)
):
    tx = (
        db.query(Transaction)
        .options(joinedload(Transaction.investment))
        .filter(Transaction.id == transaction_id)
        .first()
    )
    if not tx:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "investment_id" in updates:
        inv = db.query(Investment).filter(Investment.id == updates["investment_id"]).first()
        if not inv:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Investment {updates['investment_id']} not found.",
            )

    for field, value in updates.items():
        setattr(tx, field, value)

    if tx.quantity is not None and tx.price is not None:
        tx.amount = round(tx.quantity * tx.price, 2)

    if tx.amount is None or tx.amount <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Transaction amount must be greater than 0.",
        )

    db.commit()
    db.refresh(tx)
    tx = (
        db.query(Transaction)
        .options(joinedload(Transaction.investment))
        .filter(Transaction.id == tx.id)
        .first()
    )
    return _serialize_transaction(tx)


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(transaction_id: int, db: Session = Depends(get_db)):
    tx = db.query(Transaction).filter(Transaction.id == transaction_id).first()
    if not tx:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found.")
    db.delete(tx)
    db.commit()
    return None
