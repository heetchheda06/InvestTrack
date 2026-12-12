from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..calculations import calculate_investment_metrics
from ..schemas import (
    AssetType,
    InvestmentCreate,
    InvestmentDetailResponse,
    InvestmentMetricsSchema,
    InvestmentResponse,
    InvestmentUpdate,
    QuickValueUpdate,
    TransactionResponse,
)
from ..store import get_store

router = APIRouter(prefix="/api/investments", tags=["investments"])


def _serialize_investment(inv) -> InvestmentResponse:
    metrics = calculate_investment_metrics(inv, inv.transactions)
    effective_status = getattr(inv, "status", "active") or "active"
    if effective_status != "closed" and inv.maturity_date and inv.maturity_date <= date.today():
        effective_status = "matured"

    return InvestmentResponse(
        id=inv.id,
        name=inv.name,
        asset_type=inv.asset_type,
        symbol=inv.symbol,
        platform=inv.platform,
        current_price=inv.current_price,
        current_value=inv.current_value,
        interest_rate=inv.interest_rate,
        start_date=inv.start_date,
        maturity_date=inv.maturity_date,
        policy_number=inv.policy_number,
        sum_assured=inv.sum_assured,
        premium_amount=inv.premium_amount,
        premium_frequency=inv.premium_frequency,
        status=effective_status,
        notes=inv.notes,
        created_at=inv.created_at,
        updated_at=inv.updated_at,
        metrics=InvestmentMetricsSchema(**metrics.__dict__),
    )


@router.get("", response_model=list[InvestmentResponse])
def list_investments(
    asset_type: Optional[AssetType] = None,
    search: Optional[str] = None,
    sort_by: str = Query(default="current_value"),
    sort_dir: str = Query(default="desc"),
    store=Depends(get_store),
):
    raw_items = store.list_investments(asset_type=asset_type, search=search)
    items = [_serialize_investment(inv) for inv in raw_items]

    reverse = sort_dir.lower() != "asc"
    sort_key_map = {
        "name": lambda x: x.name.lower(),
        "asset_type": lambda x: x.asset_type,
        "total_invested": lambda x: x.metrics.total_invested,
        "current_value": lambda x: x.metrics.current_value,
        "total_pnl": lambda x: x.metrics.total_pnl,
        "return_pct": lambda x: x.metrics.return_pct,
        "created_at": lambda x: x.created_at,
    }
    key_fn = sort_key_map.get(sort_by)
    if key_fn is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid sort_by '{sort_by}'. Allowed: {', '.join(sort_key_map.keys())}",
        )
    items.sort(key=key_fn, reverse=reverse)
    return items


@router.post("", response_model=InvestmentResponse, status_code=status.HTTP_201_CREATED)
def create_investment(payload: InvestmentCreate, store=Depends(get_store)):
    inv = store.create_investment(payload.model_dump())
    return _serialize_investment(inv)


@router.get("/{investment_id}", response_model=InvestmentDetailResponse)
def get_investment(investment_id: int, store=Depends(get_store)):
    inv = store.get_investment(investment_id)
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")

    base = _serialize_investment(inv)
    txs = [
        TransactionResponse(
            id=tx.id,
            investment_id=tx.investment_id,
            investment_name=inv.name,
            asset_type=inv.asset_type,
            type=tx.type,
            date=tx.date,
            quantity=tx.quantity,
            price=tx.price,
            amount=tx.amount,
            fees=tx.fees,
            notes=tx.notes,
            created_at=tx.created_at,
        )
        for tx in sorted(inv.transactions, key=lambda t: (t.date, t.id), reverse=True)
    ]
    return InvestmentDetailResponse(**base.model_dump(), transactions=txs)


@router.put("/{investment_id}", response_model=InvestmentResponse)
def update_investment(
    investment_id: int, payload: InvestmentUpdate, store=Depends(get_store)
):
    inv = store.get_investment(investment_id)
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")

    updates = payload.model_dump(exclude_unset=True)
    new_start = updates.get("start_date", inv.start_date)
    new_maturity = updates.get("maturity_date", inv.maturity_date)
    if new_start and new_maturity and new_maturity < new_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Maturity date cannot be earlier than start date.",
        )

    updated = store.update_investment(investment_id, updates)
    return _serialize_investment(updated)


@router.patch("/{investment_id}/value", response_model=InvestmentResponse)
def quick_update_value(
    investment_id: int, payload: QuickValueUpdate, store=Depends(get_store)
):
    updates = {}
    if payload.current_price is not None:
        updates["current_price"] = payload.current_price
    if payload.current_value is not None:
        updates["current_value"] = payload.current_value

    updated = store.update_investment(investment_id, updates)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")
    return _serialize_investment(updated)


@router.delete("/{investment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_investment(investment_id: int, store=Depends(get_store)):
    if not store.delete_investment(investment_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")
    return None
