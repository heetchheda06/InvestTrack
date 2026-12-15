from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..calculations import calculate_fd_maturity, calculate_investment_metrics, diff_tenure
from ..schemas import (
    AssetType,
    InvestmentCreate,
    InvestmentDetailResponse,
    InvestmentMetricsSchema,
    InvestmentResponse,
    InvestmentUpdate,
    QuickValueUpdate,
    SipStatusUpdate,
    TransactionResponse,
)
from ..security import get_active_profile
from ..store import get_store

router = APIRouter(prefix="/api/investments", tags=["investments"])


def _serialize_investment(inv) -> InvestmentResponse:
    metrics = calculate_investment_metrics(inv, inv.transactions)
    effective_status = getattr(inv, "status", "active") or "active"
    if inv.asset_type == "stock_etf":
        if metrics.units_held <= 0 and (len(inv.transactions) > 0 or effective_status == "closed"):
            effective_status = "closed"
        else:
            effective_status = "active"
    elif effective_status != "closed" and inv.maturity_date and inv.maturity_date <= date.today():
        effective_status = "matured"

    t_years = getattr(inv, "tenure_years", None)
    t_months = getattr(inv, "tenure_months", None)
    t_days = getattr(inv, "tenure_days", None)
    if (
        inv.asset_type == "fd"
        and t_years is None
        and t_months is None
        and t_days is None
        and inv.start_date
        and inv.maturity_date
        and inv.maturity_date > inv.start_date
    ):
        t_years, t_months, t_days = diff_tenure(inv.start_date, inv.maturity_date)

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
        premium_due_months_json=getattr(inv, "premium_due_months_json", None),
        premium_due_day=getattr(inv, "premium_due_day", None),
        folio_number=getattr(inv, "folio_number", None),
        invested_amount=getattr(inv, "invested_amount", None),
        sip_status=getattr(inv, "sip_status", None),
        sip_amount=getattr(inv, "sip_amount", None),
        sip_frequency=getattr(inv, "sip_frequency", None),
        sip_day=getattr(inv, "sip_day", None),
        sip_start_date=getattr(inv, "sip_start_date", None),
        sip_end_date=getattr(inv, "sip_end_date", None),
        sip_stop_date=getattr(inv, "sip_stop_date", None),
        units_held_manual=getattr(inv, "units_held_manual", None),
        fd_number=getattr(inv, "fd_number", None),
        principal_amount=getattr(inv, "principal_amount", None),
        tenure_years=t_years,
        tenure_months=t_months,
        tenure_days=t_days,
        tenure_value=getattr(inv, "tenure_value", None),
        tenure_unit=getattr(inv, "tenure_unit", None),
        compounding_frequency=getattr(inv, "compounding_frequency", None),
        fd_calc_method=getattr(inv, "fd_calc_method", None),
        fd_day_count_basis=getattr(inv, "fd_day_count_basis", None),
        fd_rounding_mode=getattr(inv, "fd_rounding_mode", None),
        maturity_amount=getattr(inv, "maturity_amount", None),
        maturity_amount_is_manual=bool(getattr(inv, "maturity_amount_is_manual", False)),
        tds_note=getattr(inv, "tds_note", None),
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
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    raw_items = store.list_investments(
        asset_type=asset_type, search=search, profile_id=profile.id
    )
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
def create_investment(
    payload: InvestmentCreate,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    data = payload.model_dump()
    data["profile_id"] = profile.id
    if data.get("asset_type") == "stock_etf":
        data["maturity_date"] = None
    if data.get("asset_type") == "fd":
        if not data.get("fd_calc_method"):
            data["fd_calc_method"] = "bank_style"
        if not data.get("fd_day_count_basis"):
            data["fd_day_count_basis"] = "365"
        if not data.get("fd_rounding_mode"):
            data["fd_rounding_mode"] = "nearest" if data["fd_calc_method"] == "bank_style" else "none"
        calc_mat, _, _, calc_mat_date = calculate_fd_maturity(
            principal=data.get("principal_amount"),
            interest_rate=data.get("interest_rate"),
            tenure_value=data.get("tenure_value"),
            tenure_unit=data.get("tenure_unit"),
            start_date=data.get("start_date"),
            maturity_date=data.get("maturity_date"),
            compounding_frequency=data.get("compounding_frequency") or "quarterly",
            tenure_years=data.get("tenure_years"),
            tenure_months=data.get("tenure_months"),
            tenure_days=data.get("tenure_days"),
            fd_calc_method=data.get("fd_calc_method"),
            day_count_basis=data.get("fd_day_count_basis"),
            rounding_mode=data.get("fd_rounding_mode"),
        )
        if not data.get("maturity_date") and calc_mat_date:
            data["maturity_date"] = calc_mat_date
        if (
            data.get("tenure_years") is None
            and data.get("tenure_months") is None
            and data.get("tenure_days") is None
            and data.get("start_date")
            and data.get("maturity_date")
            and data["maturity_date"] > data["start_date"]
        ):
            y, m, d = diff_tenure(data["start_date"], data["maturity_date"])
            data["tenure_years"], data["tenure_months"], data["tenure_days"] = y, m, d
        if not data.get("maturity_amount_is_manual") and calc_mat is not None:
            data["maturity_amount"] = calc_mat
    inv = store.create_investment(data)
    return _serialize_investment(inv)


@router.get("/{investment_id}", response_model=InvestmentDetailResponse)
def get_investment(
    investment_id: int,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    inv = store.get_investment(investment_id, profile_id=profile.id)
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
    investment_id: int,
    payload: InvestmentUpdate,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    inv = store.get_investment(investment_id, profile_id=profile.id)
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")

    updates = payload.model_dump(exclude_unset=True)
    new_start = updates.get("start_date", inv.start_date)
    new_maturity = updates.get("maturity_date", inv.maturity_date)
    new_type = updates.get("asset_type", inv.asset_type)
    if new_type == "stock_etf":
        updates["maturity_date"] = None
        new_maturity = None
    if new_start and new_maturity:
        if new_type == "fd" and new_maturity <= new_start:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Maturity date must be after start date.",
            )
        if new_maturity < new_start:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Maturity date cannot be earlier than start date.",
            )
    if new_type == "fd":
        eff_method = updates.get("fd_calc_method", getattr(inv, "fd_calc_method", None)) or "bank_style"
        eff_basis = updates.get("fd_day_count_basis", getattr(inv, "fd_day_count_basis", None)) or "365"
        eff_round = updates.get("fd_rounding_mode", getattr(inv, "fd_rounding_mode", None)) or (
            "nearest" if eff_method == "bank_style" else "none"
        )
        calc_mat, _, _, calc_mat_date = calculate_fd_maturity(
            principal=updates.get("principal_amount", inv.principal_amount),
            interest_rate=updates.get("interest_rate", inv.interest_rate),
            tenure_value=updates.get("tenure_value", inv.tenure_value),
            tenure_unit=updates.get("tenure_unit", inv.tenure_unit),
            start_date=new_start,
            maturity_date=new_maturity,
            compounding_frequency=updates.get("compounding_frequency", inv.compounding_frequency) or "quarterly",
            tenure_years=updates.get("tenure_years", getattr(inv, "tenure_years", None)),
            tenure_months=updates.get("tenure_months", getattr(inv, "tenure_months", None)),
            tenure_days=updates.get("tenure_days", getattr(inv, "tenure_days", None)),
            fd_calc_method=eff_method,
            day_count_basis=eff_basis,
            rounding_mode=eff_round,
        )
        if not new_maturity and calc_mat_date:
            updates["maturity_date"] = calc_mat_date
        is_manual = updates.get("maturity_amount_is_manual", getattr(inv, "maturity_amount_is_manual", False))
        if not is_manual and calc_mat is not None:
            updates["maturity_amount"] = calc_mat

    updated = store.update_investment(investment_id, updates, profile_id=profile.id)
    return _serialize_investment(updated)


@router.patch("/{investment_id}/sip-status", response_model=InvestmentResponse)
def update_sip_status(
    investment_id: int,
    payload: SipStatusUpdate,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    inv = store.get_investment(investment_id, profile_id=profile.id)
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")
    if inv.asset_type != "mutual_fund":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="SIP status is only applicable to mutual funds.",
        )

    change_dt = payload.change_date or date.today()
    updates: dict = {"sip_status": payload.sip_status}
    if payload.sip_status == "stopped":
        updates["sip_stop_date"] = change_dt
    elif payload.sip_status == "active":
        updates["sip_stop_date"] = None
        if payload.sip_amount is not None:
            updates["sip_amount"] = payload.sip_amount
        elif not getattr(inv, "sip_amount", None) or inv.sip_amount <= 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="SIP amount > 0 is required to resume an active SIP.",
            )
    updated = store.update_investment(investment_id, updates, profile_id=profile.id)
    return _serialize_investment(updated)


@router.patch("/{investment_id}/value", response_model=InvestmentResponse)
def quick_update_value(
    investment_id: int,
    payload: QuickValueUpdate,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    updates = {}
    if payload.current_price is not None:
        updates["current_price"] = payload.current_price
    if payload.current_value is not None:
        updates["current_value"] = payload.current_value

    updated = store.update_investment(investment_id, updates, profile_id=profile.id)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")
    return _serialize_investment(updated)


@router.post("/{investment_id}/mark-premium-paid", response_model=InvestmentResponse)
def mark_premium_paid(
    investment_id: int,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    from ..calculations import compute_insurance_schedule, today_ist

    inv = store.get_investment(investment_id, profile_id=profile.id)
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")
    if inv.asset_type != "lic":
        raise HTTPException(status_code=400, detail="Only insurance policies support premium payments.")

    sched = compute_insurance_schedule(inv, inv.transactions or [])
    paid_date = sched["next_premium_due"] or today_ist()
    due_map = sched["due_months"] or {}
    amount = due_map.get(str(paid_date.month)) or inv.premium_amount or 0.0
    store.create_transaction(
        {
            "investment_id": inv.id,
            "type": "premium",
            "date": paid_date,
            "amount": round(float(amount), 2),
            "fees": 0.0,
            "notes": "Premium marked paid",
        }
    )
    refreshed = store.get_investment(investment_id, profile_id=profile.id)
    return _serialize_investment(refreshed)


@router.delete("/{investment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_investment(
    investment_id: int,
    profile=Depends(get_active_profile),
    store=Depends(get_store),
):
    if not store.delete_investment(investment_id, profile_id=profile.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investment not found.")
    return None
