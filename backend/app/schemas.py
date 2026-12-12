from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

AssetType = Literal[
    "stock_etf",
    "mutual_fund",
    "crypto",
    "gold",
    "fd",
    "lic",
    "other",
]

TransactionType = Literal[
    "buy",
    "sip",
    "deposit",
    "premium",
    "sell",
    "maturity",
    "dividend",
    "interest",
    "withdrawal",
]

PremiumFrequency = Literal[
    "monthly",
    "quarterly",
    "half-yearly",
    "yearly",
    "single",
]

InvestmentStatus = Literal["active", "matured", "closed"]


class InvestmentBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    asset_type: AssetType
    symbol: Optional[str] = Field(default=None, max_length=50)
    platform: Optional[str] = Field(default=None, max_length=120)
    current_price: Optional[float] = Field(default=None, ge=0)
    current_value: Optional[float] = Field(default=None, ge=0)
    interest_rate: Optional[float] = Field(default=None, ge=0, le=100)
    start_date: Optional[date] = None
    maturity_date: Optional[date] = None
    policy_number: Optional[str] = Field(default=None, max_length=100)
    sum_assured: Optional[float] = Field(default=None, ge=0)
    premium_amount: Optional[float] = Field(default=None, ge=0)
    premium_frequency: Optional[PremiumFrequency] = None
    status: InvestmentStatus = "active"
    notes: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_dates(self) -> "InvestmentBase":
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Investment name cannot be blank.")
        if self.start_date and self.maturity_date and self.maturity_date < self.start_date:
            raise ValueError("Maturity date cannot be earlier than start date.")
        return self


class InvestmentCreate(InvestmentBase):
    pass


class InvestmentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    asset_type: Optional[AssetType] = None
    symbol: Optional[str] = Field(default=None, max_length=50)
    platform: Optional[str] = Field(default=None, max_length=120)
    current_price: Optional[float] = Field(default=None, ge=0)
    current_value: Optional[float] = Field(default=None, ge=0)
    interest_rate: Optional[float] = Field(default=None, ge=0, le=100)
    start_date: Optional[date] = None
    maturity_date: Optional[date] = None
    policy_number: Optional[str] = Field(default=None, max_length=100)
    sum_assured: Optional[float] = Field(default=None, ge=0)
    premium_amount: Optional[float] = Field(default=None, ge=0)
    premium_frequency: Optional[PremiumFrequency] = None
    status: Optional[InvestmentStatus] = None
    notes: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_fields(self) -> "InvestmentUpdate":
        if self.name is not None:
            self.name = self.name.strip()
            if not self.name:
                raise ValueError("Investment name cannot be blank.")
        if self.start_date and self.maturity_date and self.maturity_date < self.start_date:
            raise ValueError("Maturity date cannot be earlier than start date.")
        return self


class QuickValueUpdate(BaseModel):
    current_price: Optional[float] = Field(default=None, ge=0)
    current_value: Optional[float] = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_at_least_one(self) -> "QuickValueUpdate":
        if self.current_price is None and self.current_value is None:
            raise ValueError("Provide either current_price or current_value.")
        return self


class InvestmentMetricsSchema(BaseModel):
    total_invested: float
    total_returned: float
    units_held: float
    average_buy_price: Optional[float] = None
    cost_basis: float
    current_value: float
    realised_pnl: float
    unrealised_pnl: float
    total_pnl: float
    return_pct: float
    xirr: Optional[float] = None
    next_premium_due: Optional[date] = None


class InvestmentResponse(InvestmentBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime
    metrics: InvestmentMetricsSchema


class TransactionBase(BaseModel):
    investment_id: int = Field(..., gt=0)
    type: TransactionType
    date: date
    quantity: Optional[float] = Field(default=None, gt=0)
    price: Optional[float] = Field(default=None, ge=0)
    amount: Optional[float] = Field(default=None, gt=0)
    fees: float = Field(default=0.0, ge=0)
    notes: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def compute_or_validate_amount(self) -> "TransactionBase":
        if self.quantity is not None and self.price is not None:
            self.amount = round(self.quantity * self.price, 2)
            if self.amount <= 0:
                raise ValueError("Computed amount (quantity x price) must be greater than 0.")
        elif self.amount is None or self.amount <= 0:
            raise ValueError("Amount is required and must be greater than 0 when quantity and price are not both provided.")
        return self


class TransactionCreate(TransactionBase):
    pass


class TransactionUpdate(BaseModel):
    investment_id: Optional[int] = Field(default=None, gt=0)
    type: Optional[TransactionType] = None
    date: Optional[date] = None
    quantity: Optional[float] = Field(default=None, gt=0)
    price: Optional[float] = Field(default=None, ge=0)
    amount: Optional[float] = Field(default=None, gt=0)
    fees: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = Field(default=None, max_length=2000)


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    investment_id: int
    investment_name: Optional[str] = None
    asset_type: Optional[AssetType] = None
    type: TransactionType
    date: date
    quantity: Optional[float] = None
    price: Optional[float] = None
    amount: float
    fees: float
    notes: Optional[str] = None
    created_at: datetime


class InvestmentDetailResponse(InvestmentResponse):
    transactions: list[TransactionResponse] = []
