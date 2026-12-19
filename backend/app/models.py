from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, TypeDecorator, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .crypto import decrypt_field, encrypt_field
from .database import Base


class EncryptedText(TypeDecorator):
    """Transparently encrypts/decrypts sensitive text columns using AES-256-GCM."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt_field(value)

    def process_result_value(self, value, dialect):
        return decrypt_field(value)


ASSET_TYPES = (
    "stock_etf",
    "mutual_fund",
    "fd",
    "lic",
    "other",
)

UNIT_BASED_ASSET_TYPES = ("stock_etf",)

SIP_STATUSES = ("active", "stopped", "none")
FD_COMPOUNDING_OPTIONS = (
    "quarterly",
    "monthly",
    "half_yearly",
    "yearly",
    "simple",
    "payout_at_maturity",
)
TENURE_UNITS = ("years", "months", "days")

OUTFLOW_TYPES = ("buy", "sip", "deposit", "premium")
INFLOW_TYPES = ("sell", "maturity", "dividend", "interest", "withdrawal")
TRANSACTION_TYPES = OUTFLOW_TYPES + INFLOW_TYPES

PREMIUM_FREQUENCIES = ("monthly", "quarterly", "half-yearly", "yearly", "single", "custom")

PROFILE_RELATIONSHIPS = (
    "Self",
    "Spouse",
    "Father",
    "Mother",
    "Son",
    "Daughter",
    "Brother",
    "Sister",
    "Other",
)
MAX_FAMILY_PROFILES = 5


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    owner_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    relationship: Mapped[str] = mapped_column(String(40), nullable=False, default="Self")
    avatar: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    dob: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    pin_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    target_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    device_info: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    result: Mapped[str] = mapped_column(String(30), nullable=False, default="success")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class Investment(Base):
    __tablename__ = "investments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    symbol: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    platform: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    current_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    current_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    interest_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    maturity_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    policy_number: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    sum_assured: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    premium_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    premium_frequency: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    premium_due_months_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    premium_due_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    premium_paid_up_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    premium_manual_total: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    premium_overrides_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Mutual Fund fields
    folio_number: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    invested_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sip_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    sip_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sip_frequency: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    sip_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sip_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    sip_end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    sip_stop_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    units_held_manual: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Fixed Deposit fields
    fd_number: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    principal_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tenure_years: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tenure_months: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tenure_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tenure_value: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tenure_unit: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    compounding_frequency: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    fd_calc_method: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    fd_day_count_basis: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    fd_rounding_mode: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    maturity_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    maturity_amount_is_manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tds_note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=True, index=True
    )
    import_batch_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    notes: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )

    transactions: Mapped[List["Transaction"]] = relationship(
        "Transaction",
        back_populates="investment",
        cascade="all, delete-orphan",
        order_by="Transaction.date.asc(), Transaction.id.asc()",
    )


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    investment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("investments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    fees: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=True, index=True
    )
    import_batch_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    notes: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )

    investment: Mapped["Investment"] = relationship(
        "Investment", back_populates="transactions"
    )


class AlertState(Base):
    __tablename__ = "alert_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=True, index=True
    )
    investment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("investments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alert_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    dismissed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    snoozed_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    target_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    last_emailed_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(200), nullable=False, unique=True, index=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False, unique=True, index=True)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    pin_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    auth_provider: Mapped[str] = mapped_column(String(30), nullable=False, default="local")
    firebase_uid: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, unique=True, index=True)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    totp_secret_enc: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    totp_pending_secret_enc: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    totp_backup_codes_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pending_deletion_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    hide_amounts_auto_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    pin_to_reveal_amounts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    also_hide_percentages: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    include_insurance_in_invested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    date_of_birth_enc: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    export_secret_word_enc: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)
    pending_email: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    pending_email_code_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    pending_email_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    pending_email_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    email_revert_token_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    email_revert_old_email: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    email_revert_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    profile_last_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reminder_start_days: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    reminder_repeat_days: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    reminder_lic_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reminder_fd_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reminder_other_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reminder_sip_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reminder_email_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reminder_email_time: Mapped[str] = mapped_column(String(10), nullable=False, default="09:00")
    reminder_last_email_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    family_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    refresh_token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    device_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    device_info: Mapped[str] = mapped_column(String(200), nullable=False, default="Unknown device")
    ip_masked: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class UserDevice(Base):
    __tablename__ = "user_devices"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(200), nullable=False, default="Unknown device")
    approx_location: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    last_login_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    trusted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RecoveryCode(Base):
    __tablename__ = "recovery_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class OtpCode(Base):
    __tablename__ = "otp_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    purpose: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class AuthAttempt(Base):
    __tablename__ = "auth_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    step: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    identifier: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_failed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AppNotice(Base):
    __tablename__ = "app_notices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    notice_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    dismissed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class ImportJob(Base):
    __tablename__ = "import_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="uploading")
    file_names_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    summary_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    items: Mapped[List["ImportItem"]] = relationship(
        "ImportItem",
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="ImportItem.id.asc()",
    )


class ImportItem(Base):
    __tablename__ = "import_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("import_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=True, index=True
    )
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    action: Mapped[str] = mapped_column(String(30), nullable=False, default="create")
    duplicate_of_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    duplicate_of_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    extracted_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_ref_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    warnings_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    needs_attention: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    job: Mapped["ImportJob"] = relationship("ImportJob", back_populates="items")
