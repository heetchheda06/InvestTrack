from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status

from ..cache import response_cache
from ..calculations import UNIT_BASED_ASSET_TYPES, calculate_investment_metrics
from ..schemas import (
    AssetType,
    TransactionCreate,
    TransactionResponse,
    TransactionType,
    TransactionUpdate,
)
from ..security import get_active_profile
from ..store import get_store

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


def _serialize_transaction(tx) -> TransactionResponse:
    return TransactionResponse(
        id=tx.id,
        investment_id=tx.investment_id,
        investment_name=tx.investment.name if tx.investment else None,
        asset_type=tx.investment.asset_type if tx.investment else None,
        type=tx.type,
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
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    if start_date and end_date and end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_date cannot be earlier than start_date.",
        )

    txs = store.list_transactions(
        start_date=start_date,
        end_date=end_date,
        tx_type=type,
        investment_id=investment_id,
        asset_type=asset_type,
        search=search,
        profile_id=profile.id,
    )
    return [_serialize_transaction(tx) for tx in txs]


@router.post("", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_transaction(
    payload: TransactionCreate,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    inv = store.get_investment(payload.investment_id, profile_id=profile.id)
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Investment {payload.investment_id} not found.",
        )

    if inv.asset_type in UNIT_BASED_ASSET_TYPES and payload.type == "sell" and payload.quantity is not None:
        metrics = calculate_investment_metrics(inv, inv.transactions)
        if payload.quantity > metrics.units_held + 1e-9:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Cannot sell {payload.quantity:g} units; only {metrics.units_held:g} units held.",
            )

    tx = store.create_transaction(
        {
            "investment_id": payload.investment_id,
            "type": payload.type,
            "date": payload.date,
            "quantity": payload.quantity,
            "price": payload.price,
            "amount": payload.amount,
            "fees": payload.fees,
            "notes": payload.notes,
            "profile_id": profile.id,
        }
    )
    if payload.type in ("premium", "maturity"):
        store.clear_alert_state(payload.investment_id, profile_id=profile.id)
    response_cache.invalidate_profile(profile.id)
    return _serialize_transaction(tx)


@router.put("/{transaction_id}", response_model=TransactionResponse)
def update_transaction(
    transaction_id: int,
    payload: TransactionUpdate,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    tx = store.get_transaction(transaction_id, profile_id=profile.id)
    if not tx:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "investment_id" in updates:
        inv = store.get_investment(updates["investment_id"], profile_id=profile.id)
        if not inv:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Investment {updates['investment_id']} not found.",
            )

    new_qty = updates.get("quantity", tx.quantity)
    new_price = updates.get("price", tx.price)
    new_amount = updates.get("amount", tx.amount)

    if new_qty is not None and new_price is not None:
        new_amount = round(new_qty * new_price, 2)
        updates["amount"] = new_amount

    if new_amount is None or new_amount <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Transaction amount must be greater than 0.",
        )

    eff_inv_id = updates.get("investment_id", tx.investment_id)
    eff_type = updates.get("type", tx.type)
    inv = store.get_investment(eff_inv_id, profile_id=profile.id)
    if inv and inv.asset_type in UNIT_BASED_ASSET_TYPES and eff_type == "sell" and new_qty is not None:
        other_txs = [t for t in inv.transactions if t.id != transaction_id]
        metrics = calculate_investment_metrics(inv, other_txs)
        if new_qty > metrics.units_held + 1e-9:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Cannot sell {new_qty:g} units; only {metrics.units_held:g} units held.",
            )

    updated = store.update_transaction(transaction_id, updates, profile_id=profile.id)
    response_cache.invalidate_profile(profile.id)
    return _serialize_transaction(updated)


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(
    transaction_id: int,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    if not store.delete_transaction(transaction_id, profile_id=profile.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found.")
    response_cache.invalidate_profile(profile.id)
    return None
