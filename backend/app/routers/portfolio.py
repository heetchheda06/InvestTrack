from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, selectinload

from ..calculations import calculate_portfolio_summary
from ..database import get_db
from ..models import Investment
from ..schemas import AssetType

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/summary")
def get_portfolio_summary(
    asset_type: Optional[AssetType] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
):
    query = db.query(Investment).options(selectinload(Investment.transactions))
    if asset_type:
        query = query.filter(Investment.asset_type == asset_type)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            (Investment.name.ilike(term))
            | (Investment.symbol.ilike(term))
            | (Investment.platform.ilike(term))
        )
    investments = query.all()
    return calculate_portfolio_summary(investments)
