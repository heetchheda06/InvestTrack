from typing import Optional

from fastapi import APIRouter, Depends

from ..calculations import calculate_portfolio_summary
from ..schemas import AssetType
from ..store import get_store

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/summary")
def get_portfolio_summary(
    asset_type: Optional[AssetType] = None,
    search: Optional[str] = None,
    store=Depends(get_store),
):
    investments = store.list_investments(asset_type=asset_type, search=search)
    return calculate_portfolio_summary(investments)
