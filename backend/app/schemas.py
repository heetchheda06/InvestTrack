from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .calculations import calculate_fd_maturity_date

AssetType = Literal[
    "stock_etf",
    "mutual_fund",
    "fd",
    "lic",
    "other",
]

SipStatus = Literal["active", "stopped", "none"]
CompoundingFrequency = Literal[
    "quarterly",
    "monthly",
    "half_yearly",
    "yearly",
    "simple",
    "payout_at_maturity",
]
TenureUnit = Literal["years", "months", "days"]
FdCalcMethod = Literal["bank_style", "standard", "simple"]
FdDayCountBasis = Literal["365", "actual"]
FdRoundingMode = Literal["nearest", "floor", "none"]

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
    "custom",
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
    premium_due_months_json: Optional[str] = None
    premium_due_day: Optional[int] = Field(default=None, ge=1, le=31)
    premium_paid_up_to: Optional[date] = None
    premium_manual_total: Optional[float] = Field(default=None, ge=0)
    premium_overrides_json: Optional[str] = None
    premium_due_months_json: Optional[str] = None
    premium_due_day: Optional[int] = Field(default=None, ge=1, le=31)
    premium_paid_up_to: Optional[date] = None
    premium_manual_total: Optional[float] = Field(default=None, ge=0)
    premium_overrides_json: Optional[str] = None
    # Mutual Fund fields
    folio_number: Optional[str] = Field(default=None, max_length=80)
    invested_amount: Optional[float] = Field(default=None, ge=0)
    sip_status: Optional[SipStatus] = None
    sip_amount: Optional[float] = Field(default=None, ge=0)
    sip_frequency: Optional[PremiumFrequency] = None
    sip_day: Optional[int] = Field(default=None, ge=1, le=31)
    sip_start_date: Optional[date] = None
    sip_end_date: Optional[date] = None
    sip_stop_date: Optional[date] = None
    units_held_manual: Optional[float] = Field(default=None, ge=0)
    # Fixed Deposit fields
    fd_number: Optional[str] = Field(default=None, max_length=80)
    principal_amount: Optional[float] = Field(default=None, ge=0)
    tenure_years: Optional[int] = Field(default=None, ge=0, le=30)
    tenure_months: Optional[int] = Field(default=None, ge=0, le=11)
    tenure_days: Optional[int] = Field(default=None, ge=0, le=30)
    tenure_value: Optional[int] = Field(default=None, ge=1)
    tenure_unit: Optional[TenureUnit] = None
    compounding_frequency: Optional[CompoundingFrequency] = None
    fd_calc_method: Optional[FdCalcMethod] = None
    fd_day_count_basis: Optional[FdDayCountBasis] = None
    fd_rounding_mode: Optional[FdRoundingMode] = None
    maturity_amount: Optional[float] = Field(default=None, ge=0)
    maturity_amount_is_manual: bool = False
    tds_note: Optional[str] = Field(default=None, max_length=500)
    status: InvestmentStatus = "active"
    notes: Optional[str] = Field(default=None, max_length=2000)
    allow_missing_maturity_date: bool = Field(default=False, exclude=True)

    @model_validator(mode="after")
    def validate_dates(self) -> "InvestmentBase":
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Investment name cannot be blank.")
        if self.start_date and self.maturity_date:
            if self.asset_type == "fd" and self.maturity_date <= self.start_date:
                raise ValueError("Maturity date must be after start date.")
            if self.maturity_date < self.start_date:
                raise ValueError("Maturity date cannot be earlier than start date.")
        if self.asset_type == "fd" and not self.maturity_date:
            computed_mat = calculate_fd_maturity_date(
                self.start_date,
                tenure_value=self.tenure_value,
                tenure_unit=self.tenure_unit,
                tenure_years=self.tenure_years,
                tenure_months=self.tenure_months,
                tenure_days=self.tenure_days,
            )
            if computed_mat is not None:
                self.maturity_date = computed_mat
            elif not self.allow_missing_maturity_date:
                raise ValueError("Maturity Date is required.")
        if self.sip_start_date and self.sip_end_date and self.sip_end_date < self.sip_start_date:
            raise ValueError("SIP end date cannot be earlier than SIP start date.")
        if self.asset_type == "mutual_fund" and self.sip_status == "active":
            if self.sip_amount is None or self.sip_amount <= 0:
                raise ValueError("SIP amount > 0 is required when SIP status is active.")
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
    premium_due_months_json: Optional[str] = None
    premium_due_day: Optional[int] = Field(default=None, ge=1, le=31)
    premium_paid_up_to: Optional[date] = None
    premium_manual_total: Optional[float] = Field(default=None, ge=0)
    premium_overrides_json: Optional[str] = None
    premium_due_months_json: Optional[str] = None
    premium_due_day: Optional[int] = Field(default=None, ge=1, le=31)
    premium_paid_up_to: Optional[date] = None
    premium_manual_total: Optional[float] = Field(default=None, ge=0)
    premium_overrides_json: Optional[str] = None
    # Mutual Fund fields
    folio_number: Optional[str] = Field(default=None, max_length=80)
    invested_amount: Optional[float] = Field(default=None, ge=0)
    sip_status: Optional[SipStatus] = None
    sip_amount: Optional[float] = Field(default=None, ge=0)
    sip_frequency: Optional[PremiumFrequency] = None
    sip_day: Optional[int] = Field(default=None, ge=1, le=31)
    sip_start_date: Optional[date] = None
    sip_end_date: Optional[date] = None
    sip_stop_date: Optional[date] = None
    units_held_manual: Optional[float] = Field(default=None, ge=0)
    # Fixed Deposit fields
    fd_number: Optional[str] = Field(default=None, max_length=80)
    principal_amount: Optional[float] = Field(default=None, ge=0)
    tenure_years: Optional[int] = Field(default=None, ge=0, le=30)
    tenure_months: Optional[int] = Field(default=None, ge=0, le=11)
    tenure_days: Optional[int] = Field(default=None, ge=0, le=30)
    tenure_value: Optional[int] = Field(default=None, ge=1)
    tenure_unit: Optional[TenureUnit] = None
    compounding_frequency: Optional[CompoundingFrequency] = None
    fd_calc_method: Optional[FdCalcMethod] = None
    fd_day_count_basis: Optional[FdDayCountBasis] = None
    fd_rounding_mode: Optional[FdRoundingMode] = None
    maturity_amount: Optional[float] = Field(default=None, ge=0)
    maturity_amount_is_manual: Optional[bool] = None
    tds_note: Optional[str] = Field(default=None, max_length=500)
    status: Optional[InvestmentStatus] = None
    notes: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_fields(self) -> "InvestmentUpdate":
        if self.name is not None:
            self.name = self.name.strip()
            if not self.name:
                raise ValueError("Investment name cannot be blank.")
        if self.start_date and self.maturity_date:
            if self.asset_type == "fd" and self.maturity_date <= self.start_date:
                raise ValueError("Maturity date must be after start date.")
            if self.maturity_date < self.start_date:
                raise ValueError("Maturity date cannot be earlier than start date.")
        if self.sip_start_date and self.sip_end_date and self.sip_end_date < self.sip_start_date:
            raise ValueError("SIP end date cannot be earlier than SIP start date.")
        return self


class SipStatusUpdate(BaseModel):
    sip_status: SipStatus
    change_date: Optional[date] = None
    sip_amount: Optional[float] = Field(default=None, ge=0)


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
    current_value: Optional[float] = None
    realised_pnl: float
    unrealised_pnl: Optional[float] = None
    total_pnl: Optional[float] = None
    return_pct: Optional[float] = None
    has_current_value: bool = True
    xirr: Optional[float] = None
    xirr_is_approximate: bool = False
    next_premium_due: Optional[date] = None
    premium_due_months: Optional[dict[str, float]] = None
    premium_due_day: Optional[int] = None
    premium_per_year: Optional[float] = None
    premiums_remaining: Optional[int] = None
    premiums_paid_count: Optional[int] = None
    last_premium_paid_date: Optional[date] = None
    premium_is_manual: bool = False
    missing_premium_data: bool = False
    next_sip_date: Optional[date] = None
    fd_maturity_amount: Optional[float] = None
    fd_interest_earned: Optional[float] = None
    fd_effective_yield: Optional[float] = None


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
    premium_history: list[dict] = []
