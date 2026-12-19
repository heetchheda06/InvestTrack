from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional

from fastapi import Depends
from pymongo import MongoClient, ReturnDocument
from pymongo.errors import AutoReconnect, ConnectionFailure
from sqlalchemy.orm import Session, joinedload, selectinload

from .crypto import decrypt_field, encrypt_field
from .database import get_db
from .models import (
    MAX_FAMILY_PROFILES,
    AlertState,
    AppNotice,
    AuditLog,
    AuthAttempt,
    ImportItem,
    ImportJob,
    Investment,
    OtpCode,
    Profile,
    RecoveryCode,
    Transaction,
    User,
    UserDevice,
    UserSession,
)


def _to_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val:
        return date.fromisoformat(val[:10])
    return None


def _to_dt(val: Any) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None)
    if isinstance(val, str) and val:
        return datetime.fromisoformat(val).replace(tzinfo=None)
    return None


def _ser_date(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, date):
        return val.isoformat()
    return str(val)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SQLStore:
    def __init__(self, db: Session):
        self.db = db

    # --- Users & Auth ---
    def count_users(self) -> int:
        return self.db.query(User).count()

    def get_user_by_id(self, user_id: int) -> Optional[User]:
        return self.db.query(User).filter(User.id == user_id).first()

    def find_user_by_identifier(self, identifier: str) -> Optional[User]:
        cleaned = identifier.strip().lower()
        return (
            self.db.query(User)
            .filter((User.email == cleaned) | (User.username == cleaned))
            .first()
        )

    def find_user_by_firebase_uid(self, uid: str) -> Optional[User]:
        return self.db.query(User).filter(User.firebase_uid == uid).first()

    def find_user_by_email(self, email: str) -> Optional[User]:
        return self.db.query(User).filter(User.email == email.strip().lower()).first()

    def create_user(
        self,
        name: str,
        email: str,
        username: str,
        password_hash: Optional[str],
        auth_provider: str = "local",
        firebase_uid: Optional[str] = None,
        avatar_url: Optional[str] = None,
    ) -> User:
        user = User(
            name=name,
            email=email,
            username=username,
            password_hash=password_hash,
            pin_hash=None,
            auth_provider=auth_provider,
            firebase_uid=firebase_uid,
            avatar_url=avatar_url,
        )
        self.db.add(user)
        self.db.flush()
        return user

    def update_user_fields(self, user_id: int, updates: dict[str, Any]) -> None:
        user = self.get_user_by_id(user_id)
        if user:
            for k, v in updates.items():
                setattr(user, k, v)
            self.db.commit()

    def create_recovery_codes(self, user_id: int, code_hashes: list[str]) -> None:
        for ch in code_hashes:
            self.db.add(RecoveryCode(user_id=user_id, code_hash=ch))
        self.db.commit()

    def list_unused_recovery_codes(self, user_id: int) -> list[RecoveryCode]:
        return (
            self.db.query(RecoveryCode)
            .filter(RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None))
            .all()
        )

    def mark_recovery_code_used(self, code_id: int, used_at: datetime) -> None:
        row = self.db.query(RecoveryCode).filter(RecoveryCode.id == code_id).first()
        if row:
            row.used_at = used_at
            self.db.commit()

    def create_otp(
        self, user_id: int, purpose: str, code_hash: str, expires_at: datetime
    ) -> None:
        self.db.add(
            OtpCode(
                user_id=user_id,
                purpose=purpose,
                code_hash=code_hash,
                expires_at=expires_at,
            )
        )
        self.db.commit()

    def list_active_otps(
        self, user_id: int, now: datetime, purpose: Optional[str] = None
    ) -> list[OtpCode]:
        q = self.db.query(OtpCode).filter(
            OtpCode.user_id == user_id,
            OtpCode.used_at.is_(None),
            OtpCode.expires_at > now,
        )
        if purpose:
            q = q.filter(OtpCode.purpose == purpose)
        return q.order_by(OtpCode.id.desc()).all()

    def mark_otp_used(self, otp_id: int, used_at: datetime) -> None:
        row = self.db.query(OtpCode).filter(OtpCode.id == otp_id).first()
        if row:
            row.used_at = used_at
            self.db.commit()

    def invalidate_user_otps(self, user_id: int, purpose: Optional[str] = None) -> None:
        q = self.db.query(OtpCode).filter(
            OtpCode.user_id == user_id, OtpCode.used_at.is_(None)
        )
        if purpose:
            q = q.filter(OtpCode.purpose == purpose)
        q.update({OtpCode.used_at: _utc_now()}, synchronize_session=False)
        self.db.commit()

    def get_auth_attempt(self, step: str, identifier: str) -> Optional[AuthAttempt]:
        return (
            self.db.query(AuthAttempt)
            .filter(AuthAttempt.step == step, AuthAttempt.identifier == identifier)
            .first()
        )

    def save_auth_attempt(
        self,
        step: str,
        identifier: str,
        failed_count: int,
        locked_until: Optional[datetime],
        last_failed_at: Optional[datetime],
    ) -> None:
        attempt = self.get_auth_attempt(step, identifier)
        if not attempt:
            attempt = AuthAttempt(
                step=step,
                identifier=identifier,
                failed_count=failed_count,
                locked_until=locked_until,
                last_failed_at=last_failed_at,
            )
            self.db.add(attempt)
        else:
            attempt.failed_count = failed_count
            attempt.locked_until = locked_until
            attempt.last_failed_at = last_failed_at
        self.db.commit()

    # --- Profiles & Audit ---
    def ensure_default_profile(self, user_id: int, name: str = "Self") -> Profile:
        prof = (
            self.db.query(Profile)
            .filter(Profile.owner_user_id == user_id, Profile.is_default.is_(True))
            .first()
        )
        if prof:
            return prof
        existing_any = (
            self.db.query(Profile)
            .filter(Profile.owner_user_id == user_id)
            .order_by(Profile.id.asc())
            .first()
        )
        if existing_any:
            existing_any.is_default = True
            self.db.commit()
            return existing_any
        prof = Profile(
            owner_user_id=user_id,
            name="Self",
            relationship="Self",
            avatar=json.dumps({"color": "#10b981", "emoji": "👤"}),
            is_default=True,
        )
        self.db.add(prof)
        self.db.commit()
        self.db.refresh(prof)
        return prof

    def list_profiles(self, owner_user_id: int) -> list[Profile]:
        self.ensure_default_profile(owner_user_id)
        return (
            self.db.query(Profile)
            .filter(Profile.owner_user_id == owner_user_id)
            .order_by(Profile.is_default.desc(), Profile.id.asc())
            .all()
        )

    def count_non_default_profiles(self, owner_user_id: int) -> int:
        return (
            self.db.query(Profile)
            .filter(Profile.owner_user_id == owner_user_id, Profile.is_default.is_(False))
            .count()
        )

    def get_profile(
        self, profile_id: int, owner_user_id: Optional[int] = None
    ) -> Optional[Profile]:
        q = self.db.query(Profile).filter(Profile.id == profile_id)
        if owner_user_id is not None:
            q = q.filter(Profile.owner_user_id == owner_user_id)
        return q.first()

    def create_profile(self, owner_user_id: int, data: dict[str, Any]) -> Profile:
        is_default = bool(data.get("is_default", False))
        if not is_default and self.count_non_default_profiles(owner_user_id) >= MAX_FAMILY_PROFILES:
            raise ValueError(f"You've reached the limit of {MAX_FAMILY_PROFILES} family profiles.")
        prof = Profile(owner_user_id=owner_user_id, **data)
        self.db.add(prof)
        self.db.commit()
        self.db.refresh(prof)
        return prof

    def update_profile(
        self, profile_id: int, owner_user_id: int, updates: dict[str, Any]
    ) -> Optional[Profile]:
        prof = self.get_profile(profile_id, owner_user_id=owner_user_id)
        if not prof:
            return None
        for k, v in updates.items():
            setattr(prof, k, v)
        self.db.commit()
        self.db.refresh(prof)
        return prof

    def delete_profile(self, profile_id: int, owner_user_id: int) -> bool:
        prof = self.get_profile(profile_id, owner_user_id=owner_user_id)
        if not prof or prof.is_default:
            return False
        self.db.query(ImportItem).filter(ImportItem.profile_id == profile_id).delete(synchronize_session=False)
        self.db.query(ImportJob).filter(ImportJob.profile_id == profile_id).delete(synchronize_session=False)
        self.db.query(AlertState).filter(AlertState.profile_id == profile_id).delete(synchronize_session=False)
        self.db.query(Transaction).filter(Transaction.profile_id == profile_id).delete(synchronize_session=False)
        self.db.query(Investment).filter(Investment.profile_id == profile_id).delete(synchronize_session=False)
        self.db.delete(prof)
        self.db.commit()
        return True

    def add_audit_log(
        self,
        user_id: int,
        action: str,
        target_id: Optional[str] = None,
        details: Optional[str] = None,
        device_info: Optional[str] = None,
        result: str = "success",
    ) -> None:
        self.db.add(
            AuditLog(
                user_id=user_id,
                action=action,
                target_id=target_id,
                details=details,
                device_info=device_info,
                result=result,
            )
        )
        self.db.commit()

    def list_audit_logs(self, user_id: int, limit: int = 100) -> list[AuditLog]:
        return (
            self.db.query(AuditLog)
            .filter(AuditLog.user_id == user_id)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .all()
        )

    # --- Sessions ---
    def create_session(
        self,
        session_id: str,
        family_id: str,
        user_id: int,
        refresh_token_hash: str,
        device_info: str,
        ip_masked: Optional[str],
        expires_at: datetime,
        device_id: Optional[str] = None,
    ) -> UserSession:
        now = _utc_now()
        sess = UserSession(
            id=session_id,
            family_id=family_id,
            user_id=user_id,
            refresh_token_hash=refresh_token_hash,
            device_id=device_id,
            device_info=device_info[:200],
            ip_masked=ip_masked,
            created_at=now,
            last_active_at=now,
            expires_at=expires_at,
            revoked=False,
        )
        self.db.add(sess)
        self.db.commit()
        self.db.refresh(sess)
        return sess

    def get_session(self, session_id: str) -> Optional[UserSession]:
        return self.db.query(UserSession).filter(UserSession.id == session_id).first()

    def rotate_session_refresh_token(
        self, session_id: str, new_refresh_hash: str, new_expires_at: datetime
    ) -> None:
        sess = self.get_session(session_id)
        if sess:
            sess.refresh_token_hash = new_refresh_hash
            sess.last_active_at = _utc_now()
            sess.expires_at = new_expires_at
            self.db.commit()

    def touch_session(self, session_id: str) -> None:
        sess = self.get_session(session_id)
        if sess and not sess.revoked:
            sess.last_active_at = _utc_now()
            self.db.commit()

    def revoke_session(self, session_id: str, user_id: Optional[int] = None) -> bool:
        q = self.db.query(UserSession).filter(UserSession.id == session_id)
        if user_id is not None:
            q = q.filter(UserSession.user_id == user_id)
        sess = q.first()
        if not sess:
            return False
        sess.revoked = True
        self.db.commit()
        return True

    def revoke_session_family(self, family_id: str) -> None:
        self.db.query(UserSession).filter(UserSession.family_id == family_id).update(
            {UserSession.revoked: True}, synchronize_session=False
        )
        self.db.commit()

    def revoke_all_user_sessions(
        self, user_id: int, except_session_id: Optional[str] = None
    ) -> int:
        q = self.db.query(UserSession).filter(
            UserSession.user_id == user_id, UserSession.revoked.is_(False)
        )
        if except_session_id:
            q = q.filter(UserSession.id != except_session_id)
        count = q.update({UserSession.revoked: True}, synchronize_session=False)
        if not except_session_id:
            self.db.query(UserDevice).filter(UserDevice.user_id == user_id).delete(
                synchronize_session=False
            )
        self.db.commit()
        return int(count)

    def upsert_device_on_login(
        self,
        user_id: int,
        device_id_hash: str,
        label: str,
        approx_location: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> tuple[UserDevice, bool, bool]:
        ts = now or _utc_now()
        existing = (
            self.db.query(UserDevice)
            .filter(
                UserDevice.user_id == user_id,
                UserDevice.device_id_hash == device_id_hash,
            )
            .first()
        )
        if existing is not None:
            existing.last_login_at = ts
            existing.label = label[:200]
            if approx_location is not None:
                existing.approx_location = approx_location[:120]
            self.db.commit()
            self.db.refresh(existing)
            return existing, False, False

        similar = (
            self.db.query(UserDevice)
            .filter(UserDevice.user_id == user_id, UserDevice.label == label[:200])
            .first()
        )
        dev = UserDevice(
            id=uuid.uuid4().hex,
            user_id=user_id,
            device_id_hash=device_id_hash,
            label=label[:200],
            approx_location=approx_location[:120] if approx_location else None,
            first_seen_at=ts,
            last_login_at=ts,
            trusted=True,
        )
        self.db.add(dev)
        self.db.commit()
        self.db.refresh(dev)
        return dev, True, similar is not None

    def list_user_devices(self, user_id: int) -> list[UserDevice]:
        cutoff = _utc_now() - timedelta(days=180)
        self.db.query(UserDevice).filter(
            UserDevice.user_id == user_id, UserDevice.last_login_at < cutoff
        ).delete(synchronize_session=False)
        self.db.commit()
        return (
            self.db.query(UserDevice)
            .filter(UserDevice.user_id == user_id)
            .order_by(UserDevice.last_login_at.desc())
            .all()
        )

    def revoke_device(self, device_id: str, user_id: int) -> bool:
        dev = (
            self.db.query(UserDevice)
            .filter(UserDevice.id == device_id, UserDevice.user_id == user_id)
            .first()
        )
        if not dev:
            return False
        self.db.query(UserSession).filter(
            UserSession.user_id == user_id, UserSession.device_id == device_id
        ).update({UserSession.revoked: True}, synchronize_session=False)
        self.db.delete(dev)
        self.db.commit()
        return True

    def revoke_other_devices(
        self,
        user_id: int,
        current_device_id: Optional[str] = None,
        except_session_id: Optional[str] = None,
    ) -> int:
        q_sess = self.db.query(UserSession).filter(
            UserSession.user_id == user_id, UserSession.revoked.is_(False)
        )
        if except_session_id:
            q_sess = q_sess.filter(UserSession.id != except_session_id)
        if current_device_id:
            q_sess = q_sess.filter(
                (UserSession.device_id.is_(None)) | (UserSession.device_id != current_device_id)
            )
        count = q_sess.update({UserSession.revoked: True}, synchronize_session=False)

        q_dev = self.db.query(UserDevice).filter(UserDevice.user_id == user_id)
        if current_device_id:
            q_dev = q_dev.filter(UserDevice.id != current_device_id)
        q_dev.delete(synchronize_session=False)
        self.db.commit()
        return int(count)

    def migrate_devices(self) -> None:
        """One-time merge of duplicate old sessions into unique UserDevice records & prune >30d expired."""
        cutoff_30d = _utc_now() - timedelta(days=30)
        self.db.query(UserSession).filter(
            (UserSession.expires_at < cutoff_30d) | ((UserSession.revoked.is_(True)) & (UserSession.last_active_at < cutoff_30d))
        ).delete(synchronize_session=False)

        unlinked = (
            self.db.query(UserSession)
            .filter(UserSession.device_id.is_(None), UserSession.revoked.is_(False))
            .all()
        )
        grouped: dict[tuple[int, str], list[UserSession]] = {}
        for s in unlinked:
            grouped.setdefault((s.user_id, s.device_info or "Unknown device"), []).append(s)

        for (uid, label), rows in grouped.items():
            newest = max(rows, key=lambda r: r.created_at)
            earliest = min(rows, key=lambda r: r.created_at)
            existing_dev = (
                self.db.query(UserDevice)
                .filter(UserDevice.user_id == uid, UserDevice.label == label[:200])
                .first()
            )
            if existing_dev is None:
                existing_dev = UserDevice(
                    id=uuid.uuid4().hex,
                    user_id=uid,
                    device_id_hash=f"migrated:{uuid.uuid4().hex}",
                    label=label[:200],
                    first_seen_at=earliest.created_at,
                    last_login_at=newest.created_at,
                    trusted=True,
                )
                self.db.add(existing_dev)
                self.db.flush()
            else:
                if newest.created_at > existing_dev.last_login_at:
                    existing_dev.last_login_at = newest.created_at
            for r in rows:
                r.device_id = existing_dev.id
        self.db.commit()

    def migrate_remove_totp(self) -> None:
        self.db.query(AuthAttempt).filter(AuthAttempt.step == "step_totp").delete()
        self.db.commit()

    def find_user_by_email_revert_token_hash(self, token_hash: str) -> Optional[User]:
        return (
            self.db.query(User)
            .filter(User.email_revert_token_hash == token_hash)
            .first()
        )

    def list_user_sessions(self, user_id: int) -> list[UserSession]:
        now = _utc_now()
        return (
            self.db.query(UserSession)
            .filter(
                UserSession.user_id == user_id,
                UserSession.revoked.is_(False),
                UserSession.expires_at > now,
            )
            .order_by(UserSession.last_active_at.desc())
            .all()
        )

    def delete_user_account(self, user_id: int) -> bool:
        user = self.get_user_by_id(user_id)
        if not user:
            return False
        prof_ids = [
            p.id for p in self.db.query(Profile).filter(Profile.owner_user_id == user_id).all()
        ]
        if prof_ids:
            self.db.query(ImportItem).filter(ImportItem.profile_id.in_(prof_ids)).delete(synchronize_session=False)
            self.db.query(ImportJob).filter(ImportJob.profile_id.in_(prof_ids)).delete(synchronize_session=False)
            self.db.query(AlertState).filter(AlertState.profile_id.in_(prof_ids)).delete(synchronize_session=False)
            self.db.query(Transaction).filter(Transaction.profile_id.in_(prof_ids)).delete(synchronize_session=False)
            self.db.query(Investment).filter(Investment.profile_id.in_(prof_ids)).delete(synchronize_session=False)
            self.db.query(Profile).filter(Profile.owner_user_id == user_id).delete(synchronize_session=False)
        self.db.query(UserSession).filter(UserSession.user_id == user_id).delete(synchronize_session=False)
        self.db.query(RecoveryCode).filter(RecoveryCode.user_id == user_id).delete(synchronize_session=False)
        self.db.query(OtpCode).filter(OtpCode.user_id == user_id).delete(synchronize_session=False)
        self.db.query(AuditLog).filter(AuditLog.user_id == user_id).delete(synchronize_session=False)
        self.db.delete(user)
        self.db.commit()
        return True

    def migrate_family_profiles(self) -> None:
        users = self.db.query(User).order_by(User.id.asc()).all()
        if not users:
            return
        primary_user = users[0]
        default_prof = self.ensure_default_profile(primary_user.id, primary_user.name)
        for u in users[1:]:
            self.ensure_default_profile(u.id, u.name)

        self.db.query(Investment).filter(Investment.profile_id.is_(None)).update(
            {Investment.profile_id: default_prof.id}, synchronize_session=False
        )
        self.db.query(Transaction).filter(Transaction.profile_id.is_(None)).update(
            {Transaction.profile_id: default_prof.id}, synchronize_session=False
        )
        self.db.query(AlertState).filter(AlertState.profile_id.is_(None)).update(
            {AlertState.profile_id: default_prof.id}, synchronize_session=False
        )
        self.db.query(ImportJob).filter(ImportJob.profile_id.is_(None)).update(
            {ImportJob.profile_id: default_prof.id}, synchronize_session=False
        )
        self.db.query(ImportItem).filter(ImportItem.profile_id.is_(None)).update(
            {ImportItem.profile_id: default_prof.id}, synchronize_session=False
        )
        self.db.commit()

    # --- Investments ---
    def list_investments(
        self,
        asset_type: Optional[str] = None,
        search: Optional[str] = None,
        profile_id: Optional[int] = None,
    ) -> list[Investment]:
        q = self.db.query(Investment).options(selectinload(Investment.transactions))
        if profile_id is not None:
            q = q.filter(Investment.profile_id == profile_id)
        if asset_type:
            q = q.filter(Investment.asset_type == asset_type)
        if search:
            term = f"%{search.strip()}%"
            q = q.filter(
                (Investment.name.ilike(term))
                | (Investment.symbol.ilike(term))
                | (Investment.platform.ilike(term))
            )
        return q.all()

    def get_investment(
        self, investment_id: int, profile_id: Optional[int] = None
    ) -> Optional[Investment]:
        q = (
            self.db.query(Investment)
            .options(selectinload(Investment.transactions))
            .filter(Investment.id == investment_id)
        )
        if profile_id is not None:
            q = q.filter(Investment.profile_id == profile_id)
        return q.first()

    def create_investment(self, data: dict[str, Any]) -> Investment:
        inv = Investment(**data)
        self.db.add(inv)
        self.db.commit()
        self.db.refresh(inv)
        return self.get_investment(inv.id)

    def update_investment(
        self,
        investment_id: int,
        updates: dict[str, Any],
        profile_id: Optional[int] = None,
    ) -> Optional[Investment]:
        inv = self.get_investment(investment_id, profile_id=profile_id)
        if not inv:
            return None
        for k, v in updates.items():
            setattr(inv, k, v)
        self.db.commit()
        return self.get_investment(investment_id, profile_id=profile_id)

    def delete_investment(
        self, investment_id: int, profile_id: Optional[int] = None
    ) -> bool:
        q = self.db.query(Investment).filter(Investment.id == investment_id)
        if profile_id is not None:
            q = q.filter(Investment.profile_id == profile_id)
        inv = q.first()
        if not inv:
            return False
        self.db.delete(inv)
        self.db.commit()
        return True

    # --- Transactions ---
    def list_transactions(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        tx_type: Optional[str] = None,
        investment_id: Optional[int] = None,
        asset_type: Optional[str] = None,
        search: Optional[str] = None,
        profile_id: Optional[int] = None,
    ) -> list[Transaction]:
        q = (
            self.db.query(Transaction)
            .options(joinedload(Transaction.investment))
            .join(Investment)
        )
        if profile_id is not None:
            q = q.filter(Investment.profile_id == profile_id)
        if start_date:
            q = q.filter(Transaction.date >= start_date)
        if end_date:
            q = q.filter(Transaction.date <= end_date)
        if tx_type:
            q = q.filter(Transaction.type == tx_type)
        if investment_id:
            q = q.filter(Transaction.investment_id == investment_id)
        if asset_type:
            q = q.filter(Investment.asset_type == asset_type)
        if search:
            term = f"%{search.strip()}%"
            q = q.filter(
                (Investment.name.ilike(term)) | (Transaction.notes.ilike(term))
            )
        return q.order_by(Transaction.date.desc(), Transaction.id.desc()).all()

    def get_transaction(
        self, transaction_id: int, profile_id: Optional[int] = None
    ) -> Optional[Transaction]:
        q = (
            self.db.query(Transaction)
            .options(joinedload(Transaction.investment))
            .filter(Transaction.id == transaction_id)
        )
        if profile_id is not None:
            q = q.join(Investment).filter(Investment.profile_id == profile_id)
        return q.first()

    def create_transaction(self, data: dict[str, Any]) -> Transaction:
        tx_data = dict(data)
        if tx_data.get("profile_id") is None:
            inv = (
                self.db.query(Investment)
                .filter(Investment.id == tx_data["investment_id"])
                .first()
            )
            if inv and inv.profile_id is not None:
                tx_data["profile_id"] = inv.profile_id
        tx = Transaction(**tx_data)
        self.db.add(tx)
        if tx_data.get("type") == "maturity":
            inv = (
                self.db.query(Investment)
                .filter(Investment.id == tx_data["investment_id"])
                .first()
            )
            if inv:
                inv.status = "closed"
        self.db.commit()
        return self.get_transaction(tx.id)

    def update_transaction(
        self,
        transaction_id: int,
        updates: dict[str, Any],
        profile_id: Optional[int] = None,
    ) -> Optional[Transaction]:
        tx = self.get_transaction(transaction_id, profile_id=profile_id)
        if not tx:
            return None
        for k, v in updates.items():
            setattr(tx, k, v)
        self.db.commit()
        return self.get_transaction(transaction_id, profile_id=profile_id)

    def delete_transaction(
        self, transaction_id: int, profile_id: Optional[int] = None
    ) -> bool:
        tx = self.get_transaction(transaction_id, profile_id=profile_id)
        if not tx:
            return False
        self.db.delete(tx)
        self.db.commit()
        return True

    # --- Alerts ---
    def list_alert_states(self, profile_id: Optional[int] = None) -> list[AlertState]:
        q = self.db.query(AlertState)
        if profile_id is not None:
            q = q.filter(AlertState.profile_id == profile_id)
        return q.all()

    def upsert_alert_state(
        self,
        investment_id: int,
        alert_type: str,
        dismissed_at: Optional[datetime],
        snoozed_until: Optional[date],
        profile_id: Optional[int] = None,
        target_date: Optional[date] = None,
        last_emailed_date: Optional[date] = None,
    ) -> None:
        state = (
            self.db.query(AlertState)
            .filter(
                AlertState.investment_id == investment_id,
                AlertState.alert_type == alert_type,
            )
            .first()
        )
        if state is None:
            state = AlertState(
                profile_id=profile_id,
                investment_id=investment_id,
                alert_type=alert_type,
                dismissed_at=dismissed_at,
                snoozed_until=snoozed_until,
                target_date=target_date,
                last_emailed_date=last_emailed_date,
            )
            self.db.add(state)
        else:
            state.dismissed_at = dismissed_at
            state.snoozed_until = snoozed_until
            if target_date is not None:
                state.target_date = target_date
            if last_emailed_date is not None:
                state.last_emailed_date = last_emailed_date
        self.db.commit()

    def clear_alert_state(
        self,
        investment_id: int,
        alert_type: Optional[str] = None,
        profile_id: Optional[int] = None,
    ) -> None:
        q = self.db.query(AlertState).filter(AlertState.investment_id == investment_id)
        if alert_type is not None:
            q = q.filter(AlertState.alert_type == alert_type)
        if profile_id is not None:
            q = q.filter(AlertState.profile_id == profile_id)
        q.delete(synchronize_session=False)
        self.db.commit()

    # --- Bulk CSV & Backup/Restore ---
    def export_all_for_backup(self, profile_id: Optional[int] = None) -> list[Investment]:
        q = self.db.query(Investment).options(selectinload(Investment.transactions))
        if profile_id is not None:
            q = q.filter(Investment.profile_id == profile_id)
        return q.order_by(Investment.id.asc()).all()

    def export_all_transactions_asc(self, profile_id: Optional[int] = None) -> list[Transaction]:
        q = (
            self.db.query(Transaction)
            .options(joinedload(Transaction.investment))
            .join(Investment)
        )
        if profile_id is not None:
            q = q.filter(Investment.profile_id == profile_id)
        return q.order_by(Transaction.date.asc(), Transaction.id.asc()).all()

    def restore_all(
        self,
        entries: list[tuple[dict[str, Any], list[dict[str, Any]]]],
        profile_id: Optional[int] = None,
    ) -> tuple[int, int]:
        if profile_id is not None:
            self.db.query(Transaction).filter(Transaction.profile_id == profile_id).delete(synchronize_session=False)
            self.db.query(Investment).filter(Investment.profile_id == profile_id).delete(synchronize_session=False)
        else:
            self.db.query(Transaction).delete()
            self.db.query(Investment).delete()
        self.db.flush()
        inv_count = 0
        tx_count = 0
        for inv_data, txs_data in entries:
            inv_copy = dict(inv_data)
            if profile_id is not None and inv_copy.get("profile_id") is None:
                inv_copy["profile_id"] = profile_id
            inv = Investment(**inv_copy)
            self.db.add(inv)
            self.db.flush()
            inv_count += 1
            for tx_data in txs_data:
                tx_data_copy = dict(tx_data)
                tx_data_copy["investment_id"] = inv.id
                if inv.profile_id is not None:
                    tx_data_copy["profile_id"] = inv.profile_id
                self.db.add(Transaction(**tx_data_copy))
                tx_count += 1
        self.db.commit()
        return inv_count, tx_count

    # --- Migration & Notices ---
    def migrate_removed_asset_types(self) -> list[dict[str, str]]:
        legacy = (
            self.db.query(Investment)
            .options(selectinload(Investment.transactions))
            .filter(Investment.asset_type.in_(["gold", "crypto"]))
            .all()
        )
        if not legacy:
            return []

        moved: list[dict[str, str]] = []
        for inv in legacy:
            old_type = inv.asset_type
            old_label = "Gold" if old_type == "gold" else "Crypto"
            if inv.current_value is None and inv.current_price is not None:
                units = 0.0
                for tx in inv.transactions:
                    if tx.type in ("buy", "sip", "deposit") and tx.quantity:
                        units += float(tx.quantity)
                    elif tx.type in ("sell", "withdrawal", "maturity") and tx.quantity:
                        units = max(0.0, units - float(tx.quantity))
                if units > 0:
                    inv.current_value = round(units * float(inv.current_price), 2)
            inv.asset_type = "other"
            tag = f"[Migrated from {old_label}]"
            if tag not in (inv.notes or ""):
                inv.notes = f"{inv.notes} {tag}".strip() if inv.notes else tag
            moved.append({"name": inv.name, "from_type": old_label})

        names_str = ", ".join(f"{m['name']} ({m['from_type']})" for m in moved)
        notice = AppNotice(
            notice_type="asset_type_migration",
            title="Gold & Crypto moved to Other",
            message=f"Moved {len(moved)} investment(s) from removed categories to Other without data loss: {names_str}.",
            details_json=json.dumps(moved),
        )
        self.db.add(notice)
        self.db.commit()
        return moved

    def list_active_notices(self) -> list[AppNotice]:
        return (
            self.db.query(AppNotice)
            .filter(AppNotice.dismissed_at.is_(None))
            .order_by(AppNotice.id.desc())
            .all()
        )

    def dismiss_notice(self, notice_id: int) -> bool:
        notice = self.db.query(AppNotice).filter(AppNotice.id == notice_id).first()
        if not notice:
            return False
        notice.dismissed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        self.db.commit()
        return True

    # --- Smart Import ---
    def create_import_job(
        self,
        job_id: str,
        status: str,
        file_names_json: str,
        expires_at: datetime,
        profile_id: Optional[int] = None,
    ) -> ImportJob:
        job = ImportJob(
            id=job_id,
            profile_id=profile_id,
            status=status,
            file_names_json=file_names_json,
            expires_at=expires_at,
        )
        self.db.add(job)
        self.db.commit()
        return self.get_import_job(job_id)

    def get_import_job(
        self, job_id: str, profile_id: Optional[int] = None
    ) -> Optional[ImportJob]:
        q = (
            self.db.query(ImportJob)
            .options(selectinload(ImportJob.items))
            .filter(ImportJob.id == job_id)
        )
        if profile_id is not None:
            q = q.filter(ImportJob.profile_id == profile_id)
        return q.first()

    def update_import_job(self, job_id: str, updates: dict[str, Any]) -> Optional[ImportJob]:
        job = self.db.query(ImportJob).filter(ImportJob.id == job_id).first()
        if not job:
            return None
        for k, v in updates.items():
            setattr(job, k, v)
        self.db.commit()
        return self.get_import_job(job_id)

    def replace_import_items(
        self, job_id: str, items: list[dict[str, Any]], profile_id: Optional[int] = None
    ) -> list[ImportItem]:
        self.db.query(ImportItem).filter(ImportItem.job_id == job_id).delete()
        job = self.db.query(ImportJob).filter(ImportJob.id == job_id).first()
        eff_profile = profile_id if profile_id is not None else (job.profile_id if job else None)
        for item_data in items:
            self.db.add(ImportItem(job_id=job_id, profile_id=eff_profile, **item_data))
        self.db.commit()
        job = self.get_import_job(job_id)
        return job.items if job else []

    def update_import_item(
        self, item_id: int, updates: dict[str, Any], profile_id: Optional[int] = None
    ) -> Optional[ImportItem]:
        q = self.db.query(ImportItem).filter(ImportItem.id == item_id)
        if profile_id is not None:
            q = q.filter(ImportItem.profile_id == profile_id)
        item = q.first()
        if not item:
            return None
        for k, v in updates.items():
            setattr(item, k, v)
        self.db.commit()
        self.db.refresh(item)
        return item

    def undo_import_batch(
        self, batch_id: str, profile_id: Optional[int] = None
    ) -> dict[str, int]:
        tx_q = self.db.query(Transaction).filter(Transaction.import_batch_id == batch_id)
        inv_q = self.db.query(Investment).filter(Investment.import_batch_id == batch_id)
        if profile_id is not None:
            tx_q = tx_q.filter(Transaction.profile_id == profile_id)
            inv_q = inv_q.filter(Investment.profile_id == profile_id)
        tx_deleted = tx_q.delete(synchronize_session=False)
        inv_deleted = inv_q.delete(synchronize_session=False)
        self.db.commit()
        return {"deleted_investments": inv_deleted, "deleted_transactions": tx_deleted}

    def check_and_record_rate_limit(
        self, key: str, max_calls: int = 20, window_seconds: int = 60
    ) -> bool:
        now = _utc_now()
        row = self.get_auth_attempt("rate_limit", key)
        if row and row.last_failed_at:
            age = (now - row.last_failed_at).total_seconds()
            if age <= window_seconds:
                if row.failed_count >= max_calls:
                    return False
                self.save_auth_attempt(
                    "rate_limit", key, row.failed_count + 1, None, row.last_failed_at
                )
                return True
        self.save_auth_attempt("rate_limit", key, 1, None, now)
        return True


# --- MongoDB Store ---

_mongo_client: Optional[MongoClient] = None
_mongo_indexes_ready: bool = False


def ensure_mongo_indexes(db) -> None:
    db["users"].create_index("id", unique=True)
    db["users"].create_index("email", unique=True)
    db["users"].create_index("username", unique=True)
    db["users"].create_index("firebase_uid", unique=True, sparse=True)
    db["profiles"].create_index("id", unique=True)
    db["profiles"].create_index("owner_user_id")
    db["investments"].create_index("id", unique=True)
    db["investments"].create_index("profile_id")
    db["investments"].create_index([("profile_id", 1), ("asset_type", 1)])
    db["investments"].create_index([("profile_id", 1), ("status", 1)])
    db["transactions"].create_index("id", unique=True)
    db["transactions"].create_index("investment_id")
    db["transactions"].create_index("profile_id")
    db["transactions"].create_index([("profile_id", 1), ("date", -1)])
    db["transactions"].create_index([("investment_id", 1), ("date", 1)])
    db["alert_states"].create_index(
        [("investment_id", 1), ("alert_type", 1), ("profile_id", 1)], unique=True
    )
    db["alert_states"].create_index([("profile_id", 1), ("investment_id", 1)])
    db["recovery_codes"].create_index("id", unique=True)
    db["recovery_codes"].create_index("user_id")
    db["otp_codes"].create_index("id", unique=True)
    db["otp_codes"].create_index([("user_id", 1), ("purpose", 1)])
    db["otp_codes"].create_index("expires_at", expireAfterSeconds=0)
    db["auth_attempts"].create_index([("step", 1), ("identifier", 1)], unique=True)
    db["import_jobs"].create_index("id", unique=True)
    db["import_jobs"].create_index([("owner_user_id", 1), ("profile_id", 1)])
    db["import_items"].create_index("id", unique=True)
    db["import_items"].create_index([("job_id", 1), ("profile_id", 1)])
    db["audit_logs"].create_index("id", unique=True)
    db["audit_logs"].create_index("user_id")
    db["audit_logs"].create_index("created_at", expireAfterSeconds=180 * 24 * 3600)
    db["user_sessions"].create_index("id", unique=True)
    db["user_sessions"].create_index("user_id")
    db["user_sessions"].create_index("family_id")
    db["user_sessions"].create_index("device_id")
    db["user_sessions"].create_index("expires_at", expireAfterSeconds=0)
    db["user_devices"].create_index("id", unique=True)
    db["user_devices"].create_index("user_id")
    db["user_devices"].create_index([("user_id", 1), ("device_id_hash", 1)])
    db["user_devices"].create_index("last_login_at", expireAfterSeconds=180 * 24 * 3600)
    db["rate_limits"].create_index("key", unique=True)
    db["rate_limits"].create_index("expires_at", expireAfterSeconds=0)


def _get_mongo_db():
    global _mongo_client, _mongo_indexes_ready
    uri = os.getenv("MONGODB_URI")
    if not uri or not uri.strip():
        raise RuntimeError(
            "MONGODB_URI environment variable is missing. Set MONGODB_URI to your MongoDB Atlas connection string."
        )
    db_name = os.getenv("MONGODB_DB_NAME", "investtrack")
    if _mongo_client is None:
        _mongo_client = MongoClient(
            uri.strip(),
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
            socketTimeoutMS=15000,
            maxIdleTimeMS=45000,
            maxPoolSize=10,
            minPoolSize=1,
            retryWrites=True,
            retryReads=True,
        )
    db = _mongo_client[db_name]
    if not _mongo_indexes_ready:
        ensure_mongo_indexes(db)
        _mongo_indexes_ready = True
    return db


def ping_mongo() -> None:
    global _mongo_client, _mongo_indexes_ready
    try:
        _get_mongo_db()
        _mongo_client.admin.command("ping")
    except (AutoReconnect, ConnectionFailure):
        # Reset client and retry once in case Atlas dropped an idle connection during sleep
        if _mongo_client is not None:
            try:
                _mongo_client.close()
            except Exception:
                pass
        _mongo_client = None
        _mongo_indexes_ready = False
        _get_mongo_db()
        _mongo_client.admin.command("ping")


def close_mongo() -> None:
    global _mongo_client, _mongo_indexes_ready
    if _mongo_client is not None:
        try:
            _mongo_client.close()
        except Exception:
            pass
    _mongo_client = None
    _mongo_indexes_ready = False


class MongoStore:
    def __init__(self):
        self.db = _get_mongo_db()

    def _next_id(self, name: str) -> int:
        doc = self.db["counters"].find_one_and_update(
            {"_id": name},
            {"$inc": {"seq": 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return int(doc["seq"])

    @staticmethod
    def _doc_to_user(doc: Optional[dict]) -> Optional[SimpleNamespace]:
        if not doc:
            return None
        return SimpleNamespace(
            id=doc["id"],
            name=doc["name"],
            email=doc["email"],
            username=doc["username"],
            password_hash=doc.get("password_hash"),
            pin_hash=doc.get("pin_hash"),
            auth_provider=doc.get("auth_provider", "local"),
            firebase_uid=doc.get("firebase_uid"),
            avatar_url=doc.get("avatar_url"),
            pending_deletion_at=_to_dt(doc.get("pending_deletion_at")),
            hide_amounts_auto_seconds=doc.get("hide_amounts_auto_seconds", 60),
            pin_to_reveal_amounts=bool(doc.get("pin_to_reveal_amounts", False)),
            also_hide_percentages=bool(doc.get("also_hide_percentages", False)),
            include_insurance_in_invested=bool(doc.get("include_insurance_in_invested", False)),
            date_of_birth_enc=decrypt_field(doc.get("date_of_birth_enc")),
            export_secret_word_enc=decrypt_field(doc.get("export_secret_word_enc")),
            pending_email=doc.get("pending_email"),
            pending_email_code_hash=doc.get("pending_email_code_hash"),
            pending_email_expires_at=_to_dt(doc.get("pending_email_expires_at")),
            pending_email_attempts=int(doc.get("pending_email_attempts", 0) or 0),
            email_revert_token_hash=doc.get("email_revert_token_hash"),
            email_revert_old_email=doc.get("email_revert_old_email"),
            email_revert_expires_at=_to_dt(doc.get("email_revert_expires_at")),
            profile_last_changed_at=_to_dt(doc.get("profile_last_changed_at")),
            reminder_start_days=int(doc.get("reminder_start_days", 10)),
            reminder_repeat_days=int(doc.get("reminder_repeat_days", 2)),
            reminder_lic_enabled=bool(doc.get("reminder_lic_enabled", True)),
            reminder_fd_enabled=bool(doc.get("reminder_fd_enabled", True)),
            reminder_other_enabled=bool(doc.get("reminder_other_enabled", True)),
            reminder_sip_enabled=bool(doc.get("reminder_sip_enabled", True)),
            reminder_email_enabled=bool(doc.get("reminder_email_enabled", False)),
            reminder_email_time=doc.get("reminder_email_time", "09:00"),
            reminder_last_email_date=_to_date(doc.get("reminder_last_email_date")),
            created_at=_to_dt(doc.get("created_at")),
            updated_at=_to_dt(doc.get("updated_at")),
        )

    @staticmethod
    def _doc_to_tx(doc: dict, inv: Optional[SimpleNamespace] = None) -> SimpleNamespace:
        return SimpleNamespace(
            id=doc["id"],
            investment_id=doc["investment_id"],
            profile_id=doc.get("profile_id"),
            import_batch_id=doc.get("import_batch_id"),
            type=doc["type"],
            date=_to_date(doc["date"]),
            quantity=doc.get("quantity"),
            price=doc.get("price"),
            amount=doc["amount"],
            fees=doc.get("fees", 0.0),
            notes=decrypt_field(doc.get("notes")),
            created_at=_to_dt(doc.get("created_at")) or _utc_now(),
            investment=inv,
        )

    @staticmethod
    def _doc_to_inv(doc: dict, txs: list[SimpleNamespace] = ()) -> SimpleNamespace:
        return SimpleNamespace(
            id=doc["id"],
            name=doc["name"],
            asset_type=doc["asset_type"],
            symbol=doc.get("symbol"),
            platform=doc.get("platform"),
            current_price=doc.get("current_price"),
            current_value=doc.get("current_value"),
            interest_rate=doc.get("interest_rate"),
            start_date=_to_date(doc.get("start_date")),
            maturity_date=_to_date(doc.get("maturity_date")),
            policy_number=decrypt_field(doc.get("policy_number")),
            sum_assured=doc.get("sum_assured"),
            premium_amount=doc.get("premium_amount"),
            premium_frequency=doc.get("premium_frequency"),
            premium_due_months_json=doc.get("premium_due_months_json"),
            premium_due_day=doc.get("premium_due_day"),
            premium_paid_up_to=_to_date(doc.get("premium_paid_up_to")),
            premium_manual_total=doc.get("premium_manual_total"),
            premium_overrides_json=doc.get("premium_overrides_json"),
            folio_number=decrypt_field(doc.get("folio_number")),
            invested_amount=doc.get("invested_amount"),
            sip_status=doc.get("sip_status"),
            sip_amount=doc.get("sip_amount"),
            sip_frequency=doc.get("sip_frequency"),
            sip_day=doc.get("sip_day"),
            sip_start_date=_to_date(doc.get("sip_start_date")),
            sip_end_date=_to_date(doc.get("sip_end_date")),
            sip_stop_date=_to_date(doc.get("sip_stop_date")),
            units_held_manual=doc.get("units_held_manual"),
            fd_number=decrypt_field(doc.get("fd_number")),
            principal_amount=doc.get("principal_amount"),
            tenure_years=doc.get("tenure_years"),
            tenure_months=doc.get("tenure_months"),
            tenure_days=doc.get("tenure_days"),
            tenure_value=doc.get("tenure_value"),
            tenure_unit=doc.get("tenure_unit"),
            compounding_frequency=doc.get("compounding_frequency"),
            fd_calc_method=doc.get("fd_calc_method"),
            fd_day_count_basis=doc.get("fd_day_count_basis"),
            fd_rounding_mode=doc.get("fd_rounding_mode"),
            maturity_amount=doc.get("maturity_amount"),
            maturity_amount_is_manual=bool(doc.get("maturity_amount_is_manual", False)),
            tds_note=doc.get("tds_note"),
            status=doc.get("status", "active"),
            notes=decrypt_field(doc.get("notes")),
            created_at=_to_dt(doc.get("created_at")) or _utc_now(),
            updated_at=_to_dt(doc.get("updated_at")) or _utc_now(),
            transactions=list(txs),
        )

    # --- Users & Auth ---
    def count_users(self) -> int:
        return self.db["users"].count_documents({})

    def get_user_by_id(self, user_id: int) -> Optional[SimpleNamespace]:
        return self._doc_to_user(self.db["users"].find_one({"id": user_id}))

    def find_user_by_identifier(self, identifier: str) -> Optional[SimpleNamespace]:
        cleaned = identifier.strip().lower()
        doc = self.db["users"].find_one(
            {"$or": [{"email": cleaned}, {"username": cleaned}]}
        )
        return self._doc_to_user(doc)

    def find_user_by_firebase_uid(self, uid: str) -> Optional[SimpleNamespace]:
        return self._doc_to_user(self.db["users"].find_one({"firebase_uid": uid}))

    def find_user_by_email(self, email: str) -> Optional[SimpleNamespace]:
        return self._doc_to_user(
            self.db["users"].find_one({"email": email.strip().lower()})
        )

    def create_user(
        self,
        name: str,
        email: str,
        username: str,
        password_hash: Optional[str],
        auth_provider: str = "local",
        firebase_uid: Optional[str] = None,
        avatar_url: Optional[str] = None,
    ) -> SimpleNamespace:
        now = _utc_now()
        doc = {
            "id": self._next_id("users"),
            "name": name,
            "email": email,
            "username": username,
            "password_hash": password_hash,
            "pin_hash": None,
            "auth_provider": auth_provider,
            "firebase_uid": firebase_uid,
            "avatar_url": avatar_url,
            "created_at": now,
            "updated_at": now,
        }
        self.db["users"].insert_one(doc)
        return self._doc_to_user(doc)

    def update_user_fields(self, user_id: int, updates: dict[str, Any]) -> None:
        upd = dict(updates)
        for sec_field in (
            "date_of_birth_enc",
            "export_secret_word_enc",
        ):
            if sec_field in upd and upd[sec_field] is not None:
                upd[sec_field] = encrypt_field(upd[sec_field])
        upd["updated_at"] = _utc_now()
        self.db["users"].update_one({"id": user_id}, {"$set": upd})

    def create_recovery_codes(self, user_id: int, code_hashes: list[str]) -> None:
        docs = [
            {
                "id": self._next_id("recovery_codes"),
                "user_id": user_id,
                "code_hash": ch,
                "used_at": None,
            }
            for ch in code_hashes
        ]
        if docs:
            self.db["recovery_codes"].insert_many(docs)

    def list_unused_recovery_codes(self, user_id: int) -> list[SimpleNamespace]:
        docs = self.db["recovery_codes"].find({"user_id": user_id, "used_at": None})
        return [
            SimpleNamespace(id=d["id"], user_id=d["user_id"], code_hash=d["code_hash"], used_at=None)
            for d in docs
        ]

    def mark_recovery_code_used(self, code_id: int, used_at: datetime) -> None:
        self.db["recovery_codes"].update_one({"id": code_id}, {"$set": {"used_at": used_at}})

    def create_otp(
        self, user_id: int, purpose: str, code_hash: str, expires_at: datetime
    ) -> None:
        self.db["otp_codes"].insert_one(
            {
                "id": self._next_id("otp_codes"),
                "user_id": user_id,
                "purpose": purpose,
                "code_hash": code_hash,
                "expires_at": expires_at,
                "used_at": None,
                "created_at": _utc_now(),
            }
        )

    def list_active_otps(
        self, user_id: int, now: datetime, purpose: Optional[str] = None
    ) -> list[SimpleNamespace]:
        q: dict[str, Any] = {
            "user_id": user_id,
            "used_at": None,
            "expires_at": {"$gt": now},
        }
        if purpose:
            q["purpose"] = purpose
        docs = self.db["otp_codes"].find(q).sort("id", -1)
        return [
            SimpleNamespace(
                id=d["id"],
                user_id=d["user_id"],
                purpose=d["purpose"],
                code_hash=d["code_hash"],
                expires_at=_to_dt(d["expires_at"]),
                used_at=None,
            )
            for d in docs
        ]

    def mark_otp_used(self, otp_id: int, used_at: datetime) -> None:
        self.db["otp_codes"].update_one({"id": otp_id}, {"$set": {"used_at": used_at}})

    def invalidate_user_otps(self, user_id: int, purpose: Optional[str] = None) -> None:
        q: dict[str, Any] = {"user_id": user_id, "used_at": None}
        if purpose:
            q["purpose"] = purpose
        self.db["otp_codes"].update_many(q, {"$set": {"used_at": _utc_now()}})

    def get_auth_attempt(self, step: str, identifier: str) -> Optional[SimpleNamespace]:
        d = self.db["auth_attempts"].find_one({"step": step, "identifier": identifier})
        if not d:
            return None
        return SimpleNamespace(
            step=d["step"],
            identifier=d["identifier"],
            failed_count=d.get("failed_count", 0),
            locked_until=_to_dt(d.get("locked_until")),
            last_failed_at=_to_dt(d.get("last_failed_at")),
        )

    def save_auth_attempt(
        self,
        step: str,
        identifier: str,
        failed_count: int,
        locked_until: Optional[datetime],
        last_failed_at: Optional[datetime],
    ) -> None:
        self.db["auth_attempts"].update_one(
            {"step": step, "identifier": identifier},
            {
                "$set": {
                    "failed_count": failed_count,
                    "locked_until": locked_until,
                    "last_failed_at": last_failed_at,
                }
            },
            upsert=True,
        )

    # --- Profiles & Audit ---
    @staticmethod
    def _doc_to_profile(doc: Optional[dict]) -> Optional[SimpleNamespace]:
        if not doc:
            return None
        return SimpleNamespace(
            id=doc["id"],
            owner_user_id=doc["owner_user_id"],
            name=doc["name"],
            relationship=doc.get("relationship", "Self"),
            avatar=doc.get("avatar"),
            dob=_to_date(doc.get("dob")),
            notes=decrypt_field(doc.get("notes")),
            pin_hash=doc.get("pin_hash"),
            is_default=bool(doc.get("is_default", False)),
            created_at=_to_dt(doc.get("created_at")) or _utc_now(),
            updated_at=_to_dt(doc.get("updated_at")) or _utc_now(),
        )

    def ensure_default_profile(self, user_id: int, name: str = "Self") -> SimpleNamespace:
        doc = self.db["profiles"].find_one({"owner_user_id": user_id, "is_default": True})
        if doc:
            return self._doc_to_profile(doc)
        any_doc = self.db["profiles"].find_one({"owner_user_id": user_id}, sort=[("id", 1)])
        if any_doc:
            self.db["profiles"].update_one({"id": any_doc["id"]}, {"$set": {"is_default": True}})
            any_doc["is_default"] = True
            return self._doc_to_profile(any_doc)
        now = _utc_now()
        new_doc = {
            "id": self._next_id("profiles"),
            "owner_user_id": user_id,
            "name": "Self",
            "relationship": "Self",
            "avatar": json.dumps({"color": "#10b981", "emoji": "👤"}),
            "dob": None,
            "notes": None,
            "pin_hash": None,
            "is_default": True,
            "created_at": now,
            "updated_at": now,
        }
        self.db["profiles"].insert_one(new_doc)
        return self._doc_to_profile(new_doc)

    def list_profiles(self, owner_user_id: int) -> list[SimpleNamespace]:
        self.ensure_default_profile(owner_user_id)
        docs = list(
            self.db["profiles"]
            .find({"owner_user_id": owner_user_id})
            .sort([("is_default", -1), ("id", 1)])
        )
        return [self._doc_to_profile(d) for d in docs]

    def count_non_default_profiles(self, owner_user_id: int) -> int:
        return self.db["profiles"].count_documents(
            {"owner_user_id": owner_user_id, "is_default": {"$ne": True}}
        )

    def get_profile(
        self, profile_id: int, owner_user_id: Optional[int] = None
    ) -> Optional[SimpleNamespace]:
        q: dict[str, Any] = {"id": profile_id}
        if owner_user_id is not None:
            q["owner_user_id"] = owner_user_id
        return self._doc_to_profile(self.db["profiles"].find_one(q))

    def create_profile(self, owner_user_id: int, data: dict[str, Any]) -> SimpleNamespace:
        is_default = bool(data.get("is_default", False))
        if not is_default and self.count_non_default_profiles(owner_user_id) >= MAX_FAMILY_PROFILES:
            raise ValueError(f"You've reached the limit of {MAX_FAMILY_PROFILES} family profiles.")
        now = _utc_now()
        doc = dict(data)
        doc["id"] = self._next_id("profiles")
        doc["owner_user_id"] = owner_user_id
        doc["dob"] = _ser_date(doc.get("dob"))
        if doc.get("notes") is not None:
            doc["notes"] = encrypt_field(doc["notes"])
        doc.setdefault("is_default", False)
        doc["created_at"] = now
        doc["updated_at"] = now
        self.db["profiles"].insert_one(doc)
        return self._doc_to_profile(doc)

    def update_profile(
        self, profile_id: int, owner_user_id: int, updates: dict[str, Any]
    ) -> Optional[SimpleNamespace]:
        upd = dict(updates)
        if "dob" in upd:
            upd["dob"] = _ser_date(upd["dob"])
        if "notes" in upd and upd["notes"] is not None:
            upd["notes"] = encrypt_field(upd["notes"])
        upd["updated_at"] = _utc_now()
        res = self.db["profiles"].update_one(
            {"id": profile_id, "owner_user_id": owner_user_id}, {"$set": upd}
        )
        if res.matched_count == 0:
            return None
        return self.get_profile(profile_id, owner_user_id=owner_user_id)

    def delete_profile(self, profile_id: int, owner_user_id: int) -> bool:
        prof = self.get_profile(profile_id, owner_user_id=owner_user_id)
        if not prof or prof.is_default:
            return False
        self.db["import_items"].delete_many({"profile_id": profile_id})
        self.db["import_jobs"].delete_many({"profile_id": profile_id})
        self.db["alert_states"].delete_many({"profile_id": profile_id})
        self.db["transactions"].delete_many({"profile_id": profile_id})
        self.db["investments"].delete_many({"profile_id": profile_id})
        self.db["profiles"].delete_one({"id": profile_id, "owner_user_id": owner_user_id})
        return True

    def add_audit_log(
        self,
        user_id: int,
        action: str,
        target_id: Optional[str] = None,
        details: Optional[str] = None,
        device_info: Optional[str] = None,
        result: str = "success",
    ) -> None:
        self.db["audit_logs"].insert_one(
            {
                "id": self._next_id("audit_logs"),
                "user_id": user_id,
                "action": action,
                "target_id": target_id,
                "details": details,
                "device_info": device_info,
                "result": result,
                "created_at": _utc_now(),
            }
        )

    def list_audit_logs(self, user_id: int, limit: int = 100) -> list[SimpleNamespace]:
        docs = list(
            self.db["audit_logs"]
            .find({"user_id": user_id})
            .sort([("created_at", -1), ("id", -1)])
            .limit(limit)
        )
        return [
            SimpleNamespace(
                id=d["id"],
                user_id=d["user_id"],
                action=d["action"],
                target_id=d.get("target_id"),
                details=d.get("details"),
                device_info=d.get("device_info"),
                result=d.get("result", "success"),
                created_at=_to_dt(d.get("created_at")) or _utc_now(),
            )
            for d in docs
        ]

    # --- Sessions ---
    def create_session(
        self,
        session_id: str,
        family_id: str,
        user_id: int,
        refresh_token_hash: str,
        device_info: str,
        ip_masked: Optional[str],
        expires_at: datetime,
        device_id: Optional[str] = None,
    ) -> SimpleNamespace:
        now = _utc_now()
        doc = {
            "id": session_id,
            "family_id": family_id,
            "user_id": user_id,
            "refresh_token_hash": refresh_token_hash,
            "device_id": device_id,
            "device_info": device_info[:200],
            "ip_masked": ip_masked,
            "created_at": now,
            "last_active_at": now,
            "expires_at": expires_at,
            "revoked": False,
        }
        self.db["user_sessions"].insert_one(doc)
        return SimpleNamespace(**doc)

    @staticmethod
    def _doc_to_session(doc: Optional[dict]) -> Optional[SimpleNamespace]:
        if not doc:
            return None
        return SimpleNamespace(
            id=doc["id"],
            family_id=doc["family_id"],
            user_id=doc["user_id"],
            refresh_token_hash=doc["refresh_token_hash"],
            device_id=doc.get("device_id"),
            device_info=doc.get("device_info", "Unknown device"),
            ip_masked=doc.get("ip_masked"),
            created_at=_to_dt(doc.get("created_at")) or _utc_now(),
            last_active_at=_to_dt(doc.get("last_active_at")) or _utc_now(),
            expires_at=_to_dt(doc.get("expires_at")) or _utc_now(),
            revoked=bool(doc.get("revoked", False)),
        )

    def get_session(self, session_id: str) -> Optional[SimpleNamespace]:
        return self._doc_to_session(self.db["user_sessions"].find_one({"id": session_id}))

    def rotate_session_refresh_token(
        self, session_id: str, new_refresh_hash: str, new_expires_at: datetime
    ) -> None:
        self.db["user_sessions"].update_one(
            {"id": session_id},
            {
                "$set": {
                    "refresh_token_hash": new_refresh_hash,
                    "last_active_at": _utc_now(),
                    "expires_at": new_expires_at,
                }
            },
        )

    def touch_session(self, session_id: str) -> None:
        self.db["user_sessions"].update_one(
            {"id": session_id, "revoked": {"$ne": True}},
            {"$set": {"last_active_at": _utc_now()}},
        )

    def revoke_session(self, session_id: str, user_id: Optional[int] = None) -> bool:
        q: dict[str, Any] = {"id": session_id}
        if user_id is not None:
            q["user_id"] = user_id
        res = self.db["user_sessions"].update_one(q, {"$set": {"revoked": True}})
        return res.matched_count > 0

    def revoke_session_family(self, family_id: str) -> None:
        self.db["user_sessions"].update_many(
            {"family_id": family_id}, {"$set": {"revoked": True}}
        )

    def revoke_all_user_sessions(
        self, user_id: int, except_session_id: Optional[str] = None
    ) -> int:
        q: dict[str, Any] = {"user_id": user_id, "revoked": {"$ne": True}}
        if except_session_id:
            q["id"] = {"$ne": except_session_id}
        res = self.db["user_sessions"].update_many(q, {"$set": {"revoked": True}})
        if not except_session_id:
            self.db["user_devices"].delete_many({"user_id": user_id})
        return int(res.modified_count)

    @staticmethod
    def _doc_to_device(doc: Optional[dict]) -> Optional[SimpleNamespace]:
        if not doc:
            return None
        return SimpleNamespace(
            id=doc["id"],
            user_id=doc["user_id"],
            device_id_hash=doc["device_id_hash"],
            label=doc.get("label", "Unknown device"),
            approx_location=doc.get("approx_location"),
            first_seen_at=_to_dt(doc.get("first_seen_at")) or _utc_now(),
            last_login_at=_to_dt(doc.get("last_login_at")) or _utc_now(),
            trusted=bool(doc.get("trusted", True)),
        )

    def upsert_device_on_login(
        self,
        user_id: int,
        device_id_hash: str,
        label: str,
        approx_location: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> tuple[SimpleNamespace, bool, bool]:
        ts = now or _utc_now()
        existing = self.db["user_devices"].find_one(
            {"user_id": user_id, "device_id_hash": device_id_hash}
        )
        if existing:
            upd: dict[str, Any] = {"last_login_at": ts, "label": label[:200]}
            if approx_location is not None:
                upd["approx_location"] = approx_location[:120]
            updated = self.db["user_devices"].find_one_and_update(
                {"id": existing["id"]},
                {"$set": upd},
                return_document=ReturnDocument.AFTER,
            )
            return self._doc_to_device(updated), False, False

        similar = self.db["user_devices"].find_one(
            {"user_id": user_id, "label": label[:200]}
        )
        doc = {
            "id": uuid.uuid4().hex,
            "user_id": user_id,
            "device_id_hash": device_id_hash,
            "label": label[:200],
            "approx_location": approx_location[:120] if approx_location else None,
            "first_seen_at": ts,
            "last_login_at": ts,
            "trusted": True,
        }
        self.db["user_devices"].insert_one(doc)
        return self._doc_to_device(doc), True, similar is not None

    def list_user_devices(self, user_id: int) -> list[SimpleNamespace]:
        cutoff = _utc_now() - timedelta(days=180)
        self.db["user_devices"].delete_many({"user_id": user_id, "last_login_at": {"$lt": cutoff}})
        docs = list(self.db["user_devices"].find({"user_id": user_id}).sort("last_login_at", -1))
        return [self._doc_to_device(d) for d in docs]

    def revoke_device(self, device_id: str, user_id: int) -> bool:
        res = self.db["user_devices"].delete_one({"id": device_id, "user_id": user_id})
        if res.deleted_count == 0:
            return False
        self.db["user_sessions"].update_many(
            {"user_id": user_id, "device_id": device_id},
            {"$set": {"revoked": True}},
        )
        return True

    def revoke_other_devices(
        self,
        user_id: int,
        current_device_id: Optional[str] = None,
        except_session_id: Optional[str] = None,
    ) -> int:
        q_sess: dict[str, Any] = {"user_id": user_id, "revoked": {"$ne": True}}
        if except_session_id:
            q_sess["id"] = {"$ne": except_session_id}
        if current_device_id:
            q_sess["device_id"] = {"$ne": current_device_id}
        res = self.db["user_sessions"].update_many(q_sess, {"$set": {"revoked": True}})
        q_dev: dict[str, Any] = {"user_id": user_id}
        if current_device_id:
            q_dev["id"] = {"$ne": current_device_id}
        self.db["user_devices"].delete_many(q_dev)
        return int(res.modified_count)

    def migrate_devices(self) -> None:
        cutoff_30d = _utc_now() - timedelta(days=30)
        self.db["user_sessions"].delete_many(
            {"$or": [{"expires_at": {"$lt": cutoff_30d}}, {"revoked": True, "last_active_at": {"$lt": cutoff_30d}}]}
        )
        unlinked = list(
            self.db["user_sessions"].find({"device_id": None, "revoked": {"$ne": True}})
        )
        grouped: dict[tuple[int, str], list[dict]] = {}
        for s in unlinked:
            grouped.setdefault((s["user_id"], s.get("device_info") or "Unknown device"), []).append(s)
        for (uid, label), rows in grouped.items():
            newest = max(rows, key=lambda r: _to_dt(r.get("created_at")) or _utc_now())
            earliest = min(rows, key=lambda r: _to_dt(r.get("created_at")) or _utc_now())
            existing_dev = self.db["user_devices"].find_one({"user_id": uid, "label": label[:200]})
            if not existing_dev:
                dev_id = uuid.uuid4().hex
                self.db["user_devices"].insert_one(
                    {
                        "id": dev_id,
                        "user_id": uid,
                        "device_id_hash": f"migrated:{uuid.uuid4().hex}",
                        "label": label[:200],
                        "first_seen_at": earliest.get("created_at") or _utc_now(),
                        "last_login_at": newest.get("created_at") or _utc_now(),
                        "trusted": True,
                    }
                )
            else:
                dev_id = existing_dev["id"]
            ids = [r["id"] for r in rows]
            self.db["user_sessions"].update_many(
                {"id": {"$in": ids}},
                {"$set": {"device_id": dev_id}},
            )

    def migrate_remove_totp(self) -> None:
        self.db["users"].update_many(
            {},
            {
                "$unset": {
                    "totp_enabled": "",
                    "totp_secret_enc": "",
                    "totp_pending_secret_enc": "",
                    "totp_backup_codes_json": "",
                }
            },
        )
        self.db["auth_attempts"].delete_many({"step": "step_totp"})

    def find_user_by_email_revert_token_hash(self, token_hash: str) -> Optional[SimpleNamespace]:
        doc = self.db["users"].find_one({"email_revert_token_hash": token_hash})
        return self._doc_to_user(doc)

    def list_user_sessions(self, user_id: int) -> list[SimpleNamespace]:
        now = _utc_now()
        docs = list(
            self.db["user_sessions"]
            .find({"user_id": user_id, "revoked": {"$ne": True}, "expires_at": {"$gt": now}})
            .sort([("last_active_at", -1)])
        )
        return [self._doc_to_session(d) for d in docs]

    def delete_user_account(self, user_id: int) -> bool:
        user = self.get_user_by_id(user_id)
        if not user:
            return False
        prof_ids = [
            d["id"] for d in self.db["profiles"].find({"owner_user_id": user_id}, {"id": 1})
        ]
        if prof_ids:
            self.db["import_items"].delete_many({"profile_id": {"$in": prof_ids}})
            self.db["import_jobs"].delete_many({"profile_id": {"$in": prof_ids}})
            self.db["alert_states"].delete_many({"profile_id": {"$in": prof_ids}})
            self.db["transactions"].delete_many({"profile_id": {"$in": prof_ids}})
            self.db["investments"].delete_many({"profile_id": {"$in": prof_ids}})
            self.db["profiles"].delete_many({"owner_user_id": user_id})
        self.db["user_sessions"].delete_many({"user_id": user_id})
        self.db["recovery_codes"].delete_many({"user_id": user_id})
        self.db["otp_codes"].delete_many({"user_id": user_id})
        self.db["audit_logs"].delete_many({"user_id": user_id})
        self.db["users"].delete_one({"id": user_id})
        return True

    def migrate_family_profiles(self) -> None:
        users = list(self.db["users"].find({}).sort("id", 1))
        if not users:
            return
        default_prof = self.ensure_default_profile(users[0]["id"], users[0]["name"])
        for u in users[1:]:
            self.ensure_default_profile(u["id"], u["name"])
        for coll in ("investments", "transactions", "alert_states", "import_jobs", "import_items"):
            self.db[coll].update_many(
                {"$or": [{"profile_id": None}, {"profile_id": {"$exists": False}}]},
                {"$set": {"profile_id": default_prof.id}},
            )

    # --- Investments ---
    def _attach_txs(self, inv_docs: list[dict]) -> list[SimpleNamespace]:
        if not inv_docs:
            return []
        ids = [d["id"] for d in inv_docs]
        tx_docs = list(
            self.db["transactions"]
            .find({"investment_id": {"$in": ids}})
            .sort([("date", 1), ("id", 1)])
        )
        by_inv: dict[int, list[SimpleNamespace]] = {i: [] for i in ids}
        for td in tx_docs:
            by_inv[td["investment_id"]].append(self._doc_to_tx(td))
        return [self._doc_to_inv(d, by_inv.get(d["id"], [])) for d in inv_docs]

    def list_investments(
        self,
        asset_type: Optional[str] = None,
        search: Optional[str] = None,
        profile_id: Optional[int] = None,
    ) -> list[SimpleNamespace]:
        q: dict[str, Any] = {}
        if profile_id is not None:
            q["profile_id"] = profile_id
        if asset_type:
            q["asset_type"] = asset_type
        if search:
            term = search.strip()
            q["$or"] = [
                {"name": {"$regex": term, "$options": "i"}},
                {"symbol": {"$regex": term, "$options": "i"}},
                {"platform": {"$regex": term, "$options": "i"}},
            ]
        docs = list(self.db["investments"].find(q))
        return self._attach_txs(docs)

    def get_investment(
        self, investment_id: int, profile_id: Optional[int] = None
    ) -> Optional[SimpleNamespace]:
        q: dict[str, Any] = {"id": investment_id}
        if profile_id is not None:
            q["profile_id"] = profile_id
        doc = self.db["investments"].find_one(q)
        if not doc:
            return None
        return self._attach_txs([doc])[0]

    def create_investment(self, data: dict[str, Any]) -> SimpleNamespace:
        now = _utc_now()
        doc = dict(data)
        doc["id"] = self._next_id("investments")
        doc["start_date"] = _ser_date(doc.get("start_date"))
        doc["maturity_date"] = _ser_date(doc.get("maturity_date"))
        doc["sip_start_date"] = _ser_date(doc.get("sip_start_date"))
        doc["sip_end_date"] = _ser_date(doc.get("sip_end_date"))
        doc["sip_stop_date"] = _ser_date(doc.get("sip_stop_date"))
        doc["premium_paid_up_to"] = _ser_date(doc.get("premium_paid_up_to"))
        doc.setdefault("status", "active")
        doc.setdefault("maturity_amount_is_manual", False)
        for enc_f in ("policy_number", "folio_number", "fd_number", "notes"):
            if doc.get(enc_f) is not None:
                doc[enc_f] = encrypt_field(doc[enc_f])
        doc["created_at"] = now
        doc["updated_at"] = now
        self.db["investments"].insert_one(doc)
        return self._doc_to_inv(doc, [])

    def update_investment(
        self,
        investment_id: int,
        updates: dict[str, Any],
        profile_id: Optional[int] = None,
    ) -> Optional[SimpleNamespace]:
        upd = dict(updates)
        for dfield in ("start_date", "maturity_date", "sip_start_date", "sip_end_date", "sip_stop_date", "premium_paid_up_to"):
            if dfield in upd:
                upd[dfield] = _ser_date(upd[dfield])
        for enc_f in ("policy_number", "folio_number", "fd_number", "notes"):
            if enc_f in upd and upd[enc_f] is not None:
                upd[enc_f] = encrypt_field(upd[enc_f])
        upd["updated_at"] = _utc_now()
        q: dict[str, Any] = {"id": investment_id}
        if profile_id is not None:
            q["profile_id"] = profile_id
        res = self.db["investments"].update_one(q, {"$set": upd})
        if res.matched_count == 0:
            return None
        return self.get_investment(investment_id, profile_id=profile_id)

    def delete_investment(
        self, investment_id: int, profile_id: Optional[int] = None
    ) -> bool:
        q: dict[str, Any] = {"id": investment_id}
        if profile_id is not None:
            q["profile_id"] = profile_id
        res = self.db["investments"].delete_one(q)
        if res.deleted_count == 0:
            return False
        self.db["transactions"].delete_many({"investment_id": investment_id})
        self.db["alert_states"].delete_many({"investment_id": investment_id})
        return True

    # --- Transactions ---
    def list_transactions(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        tx_type: Optional[str] = None,
        investment_id: Optional[int] = None,
        asset_type: Optional[str] = None,
        search: Optional[str] = None,
        profile_id: Optional[int] = None,
    ) -> list[SimpleNamespace]:
        inv_q: dict[str, Any] = {}
        if profile_id is not None:
            inv_q["profile_id"] = profile_id
        inv_map = {
            d["id"]: self._doc_to_inv(d, [])
            for d in self.db["investments"].find(inv_q)
        }
        q: dict[str, Any] = {}
        if start_date or end_date:
            q["date"] = {}
            if start_date:
                q["date"]["$gte"] = start_date.isoformat()
            if end_date:
                q["date"]["$lte"] = end_date.isoformat()
        if tx_type:
            q["type"] = tx_type
        if investment_id:
            q["investment_id"] = investment_id

        docs = list(self.db["transactions"].find(q).sort([("date", -1), ("id", -1)]))
        results = []
        term = search.strip().lower() if search else ""
        for d in docs:
            inv = inv_map.get(d["investment_id"])
            if not inv:
                continue
            if asset_type and inv.asset_type != asset_type:
                continue
            if term:
                notes = (decrypt_field(d.get("notes")) or "").lower()
                if term not in inv.name.lower() and term not in notes:
                    continue
            results.append(self._doc_to_tx(d, inv))
        return results

    def get_transaction(
        self, transaction_id: int, profile_id: Optional[int] = None
    ) -> Optional[SimpleNamespace]:
        doc = self.db["transactions"].find_one({"id": transaction_id})
        if not doc:
            return None
        inv_doc = self.db["investments"].find_one({"id": doc["investment_id"]})
        if profile_id is not None and (not inv_doc or inv_doc.get("profile_id") != profile_id):
            return None
        inv = self._doc_to_inv(inv_doc, []) if inv_doc else None
        return self._doc_to_tx(doc, inv)

    def create_transaction(self, data: dict[str, Any]) -> SimpleNamespace:
        doc = dict(data)
        doc["id"] = self._next_id("transactions")
        doc["date"] = _ser_date(doc["date"])
        if doc.get("notes") is not None:
            doc["notes"] = encrypt_field(doc["notes"])
        if doc.get("profile_id") is None:
            inv_doc = self.db["investments"].find_one({"id": doc["investment_id"]})
            if inv_doc and inv_doc.get("profile_id") is not None:
                doc["profile_id"] = inv_doc["profile_id"]
        doc["created_at"] = _utc_now()
        self.db["transactions"].insert_one(doc)
        if doc.get("type") == "maturity":
            self.db["investments"].update_one(
                {"id": doc["investment_id"]},
                {"$set": {"status": "closed", "updated_at": _utc_now()}},
            )
        return self.get_transaction(doc["id"])

    def update_transaction(
        self,
        transaction_id: int,
        updates: dict[str, Any],
        profile_id: Optional[int] = None,
    ) -> Optional[SimpleNamespace]:
        if profile_id is not None and not self.get_transaction(transaction_id, profile_id=profile_id):
            return None
        upd = dict(updates)
        if "date" in upd:
            upd["date"] = _ser_date(upd["date"])
        if "notes" in upd and upd["notes"] is not None:
            upd["notes"] = encrypt_field(upd["notes"])
        res = self.db["transactions"].update_one({"id": transaction_id}, {"$set": upd})
        if res.matched_count == 0:
            return None
        return self.get_transaction(transaction_id, profile_id=profile_id)

    def delete_transaction(
        self, transaction_id: int, profile_id: Optional[int] = None
    ) -> bool:
        if profile_id is not None and not self.get_transaction(transaction_id, profile_id=profile_id):
            return False
        res = self.db["transactions"].delete_one({"id": transaction_id})
        return res.deleted_count > 0

    # --- Alerts ---
    def list_alert_states(self, profile_id: Optional[int] = None) -> list[SimpleNamespace]:
        q: dict[str, Any] = {}
        if profile_id is not None:
            q["profile_id"] = profile_id
        docs = self.db["alert_states"].find(q)
        return [
            SimpleNamespace(
                id=d.get("id", 0),
                investment_id=d["investment_id"],
                alert_type=d["alert_type"],
                dismissed_at=_to_dt(d.get("dismissed_at")),
                snoozed_until=_to_date(d.get("snoozed_until")),
                target_date=_to_date(d.get("target_date")),
                last_emailed_date=_to_date(d.get("last_emailed_date")),
            )
            for d in docs
        ]

    def upsert_alert_state(
        self,
        investment_id: int,
        alert_type: str,
        dismissed_at: Optional[datetime],
        snoozed_until: Optional[date],
        profile_id: Optional[int] = None,
        target_date: Optional[date] = None,
        last_emailed_date: Optional[date] = None,
    ) -> None:
        upd: dict[str, Any] = {
            "dismissed_at": dismissed_at,
            "snoozed_until": _ser_date(snoozed_until),
        }
        if profile_id is not None:
            upd["profile_id"] = profile_id
        if target_date is not None:
            upd["target_date"] = _ser_date(target_date)
        if last_emailed_date is not None:
            upd["last_emailed_date"] = _ser_date(last_emailed_date)
        self.db["alert_states"].update_one(
            {"investment_id": investment_id, "alert_type": alert_type},
            {"$set": upd},
            upsert=True,
        )

    def clear_alert_state(
        self,
        investment_id: int,
        alert_type: Optional[str] = None,
        profile_id: Optional[int] = None,
    ) -> None:
        q: dict[str, Any] = {"investment_id": investment_id}
        if alert_type is not None:
            q["alert_type"] = alert_type
        if profile_id is not None:
            q["profile_id"] = profile_id
        self.db["alert_states"].delete_many(q)

    # --- Bulk CSV & Backup/Restore ---
    def export_all_for_backup(self, profile_id: Optional[int] = None) -> list[SimpleNamespace]:
        q: dict[str, Any] = {}
        if profile_id is not None:
            q["profile_id"] = profile_id
        docs = list(self.db["investments"].find(q).sort("id", 1))
        return self._attach_txs(docs)

    def export_all_transactions_asc(self, profile_id: Optional[int] = None) -> list[SimpleNamespace]:
        inv_q: dict[str, Any] = {}
        if profile_id is not None:
            inv_q["profile_id"] = profile_id
        inv_map = {
            d["id"]: self._doc_to_inv(d, [])
            for d in self.db["investments"].find(inv_q)
        }
        docs = list(self.db["transactions"].find({}).sort([("date", 1), ("id", 1)]))
        return [
            self._doc_to_tx(d, inv_map[d["investment_id"]])
            for d in docs
            if d["investment_id"] in inv_map
        ]

    def restore_all(
        self,
        entries: list[tuple[dict[str, Any], list[dict[str, Any]]]],
        profile_id: Optional[int] = None,
    ) -> tuple[int, int]:
        if profile_id is not None:
            self.db["transactions"].delete_many({"profile_id": profile_id})
            self.db["investments"].delete_many({"profile_id": profile_id})
        else:
            self.db["transactions"].delete_many({})
            self.db["investments"].delete_many({})
        inv_count = 0
        tx_count = 0
        for inv_data, txs_data in entries:
            inv_copy = dict(inv_data)
            if profile_id is not None and inv_copy.get("profile_id") is None:
                inv_copy["profile_id"] = profile_id
            inv = self.create_investment(inv_copy)
            inv_count += 1
            for tx_data in txs_data:
                tx_copy = dict(tx_data)
                tx_copy["investment_id"] = inv.id
                if inv_copy.get("profile_id") is not None:
                    tx_copy["profile_id"] = inv_copy["profile_id"]
                self.create_transaction(tx_copy)
                tx_count += 1
        return inv_count, tx_count

    # --- Migration & Notices ---
    def migrate_removed_asset_types(self) -> list[dict[str, str]]:
        docs = list(self.db["investments"].find({"asset_type": {"$in": ["gold", "crypto"]}}))
        if not docs:
            return []
        moved: list[dict[str, str]] = []
        for d in docs:
            old_type = d["asset_type"]
            old_label = "Gold" if old_type == "gold" else "Crypto"
            upd: dict[str, Any] = {"asset_type": "other", "updated_at": _utc_now()}
            if d.get("current_value") is None and d.get("current_price") is not None:
                txs = list(self.db["transactions"].find({"investment_id": d["id"]}))
                units = 0.0
                for tx in txs:
                    if tx.get("type") in ("buy", "sip", "deposit") and tx.get("quantity"):
                        units += float(tx["quantity"])
                    elif tx.get("type") in ("sell", "withdrawal", "maturity") and tx.get("quantity"):
                        units = max(0.0, units - float(tx["quantity"]))
                if units > 0:
                    upd["current_value"] = round(units * float(d["current_price"]), 2)
            tag = f"[Migrated from {old_label}]"
            notes = d.get("notes") or ""
            if tag not in notes:
                upd["notes"] = f"{notes} {tag}".strip() if notes else tag
            self.db["investments"].update_one({"id": d["id"]}, {"$set": upd})
            moved.append({"name": d["name"], "from_type": old_label})

        names_str = ", ".join(f"{m['name']} ({m['from_type']})" for m in moved)
        self.db["app_notices"].insert_one(
            {
                "id": self._next_id("app_notices"),
                "notice_type": "asset_type_migration",
                "title": "Gold & Crypto moved to Other",
                "message": f"Moved {len(moved)} investment(s) from removed categories to Other without data loss: {names_str}.",
                "details_json": json.dumps(moved),
                "created_at": _utc_now(),
                "dismissed_at": None,
            }
        )
        return moved

    def list_active_notices(self) -> list[SimpleNamespace]:
        docs = list(
            self.db["app_notices"].find({"dismissed_at": None}).sort("id", -1)
        )
        return [
            SimpleNamespace(
                id=d["id"],
                notice_type=d["notice_type"],
                title=d["title"],
                message=d["message"],
                details_json=d.get("details_json"),
                created_at=_to_dt(d.get("created_at")) or _utc_now(),
                dismissed_at=_to_dt(d.get("dismissed_at")),
            )
            for d in docs
        ]

    def dismiss_notice(self, notice_id: int) -> bool:
        res = self.db["app_notices"].update_one(
            {"id": notice_id}, {"$set": {"dismissed_at": _utc_now()}}
        )
        return res.matched_count > 0

    # --- Smart Import ---
    def create_import_job(
        self,
        job_id: str,
        status: str,
        file_names_json: str,
        expires_at: datetime,
        profile_id: Optional[int] = None,
    ) -> SimpleNamespace:
        now = _utc_now()
        doc = {
            "id": job_id,
            "profile_id": profile_id,
            "status": status,
            "file_names_json": file_names_json,
            "summary_json": None,
            "error_message": None,
            "created_at": now,
            "updated_at": now,
            "expires_at": expires_at,
        }
        self.db["import_jobs"].insert_one(doc)
        return self.get_import_job(job_id)

    def get_import_job(
        self, job_id: str, profile_id: Optional[int] = None
    ) -> Optional[SimpleNamespace]:
        q: dict[str, Any] = {"id": job_id}
        if profile_id is not None:
            q["profile_id"] = profile_id
        doc = self.db["import_jobs"].find_one(q)
        if not doc:
            return None
        item_docs = list(self.db["import_items"].find({"job_id": job_id}).sort("id", 1))
        items = [
            SimpleNamespace(
                id=d["id"],
                job_id=d["job_id"],
                profile_id=d.get("profile_id"),
                category=d["category"],
                confidence=d["confidence"],
                status=d["status"],
                action=d["action"],
                duplicate_of_id=d.get("duplicate_of_id"),
                duplicate_of_name=d.get("duplicate_of_name"),
                extracted_json=d["extracted_json"],
                source_ref_json=d.get("source_ref_json", "{}"),
                warnings_json=d.get("warnings_json", "[]"),
                needs_attention=bool(d.get("needs_attention", False)),
            )
            for d in item_docs
        ]
        return SimpleNamespace(
            id=doc["id"],
            profile_id=doc.get("profile_id"),
            status=doc["status"],
            file_names_json=doc["file_names_json"],
            summary_json=doc.get("summary_json"),
            error_message=doc.get("error_message"),
            created_at=_to_dt(doc.get("created_at")) or _utc_now(),
            updated_at=_to_dt(doc.get("updated_at")) or _utc_now(),
            expires_at=_to_dt(doc.get("expires_at")) or _utc_now(),
            items=items,
        )

    def update_import_job(self, job_id: str, updates: dict[str, Any]) -> Optional[SimpleNamespace]:
        upd = dict(updates)
        upd["updated_at"] = _utc_now()
        res = self.db["import_jobs"].update_one({"id": job_id}, {"$set": upd})
        if res.matched_count == 0:
            return None
        return self.get_import_job(job_id)

    def replace_import_items(
        self, job_id: str, items: list[dict[str, Any]], profile_id: Optional[int] = None
    ) -> list[SimpleNamespace]:
        self.db["import_items"].delete_many({"job_id": job_id})
        job_doc = self.db["import_jobs"].find_one({"id": job_id})
        eff_profile = profile_id if profile_id is not None else (job_doc.get("profile_id") if job_doc else None)
        for item_data in items:
            doc = dict(item_data)
            doc["id"] = self._next_id("import_items")
            doc["job_id"] = job_id
            doc["profile_id"] = eff_profile
            self.db["import_items"].insert_one(doc)
        job = self.get_import_job(job_id)
        return job.items if job else []

    def update_import_item(
        self, item_id: int, updates: dict[str, Any], profile_id: Optional[int] = None
    ) -> Optional[SimpleNamespace]:
        q: dict[str, Any] = {"id": item_id}
        if profile_id is not None:
            q["profile_id"] = profile_id
        res = self.db["import_items"].update_one(q, {"$set": dict(updates)})
        if res.matched_count == 0:
            return None
        d = self.db["import_items"].find_one({"id": item_id})
        return SimpleNamespace(
            id=d["id"],
            job_id=d["job_id"],
            profile_id=d.get("profile_id"),
            category=d["category"],
            confidence=d["confidence"],
            status=d["status"],
            action=d["action"],
            duplicate_of_id=d.get("duplicate_of_id"),
            duplicate_of_name=d.get("duplicate_of_name"),
            extracted_json=d["extracted_json"],
            source_ref_json=d.get("source_ref_json", "{}"),
            warnings_json=d.get("warnings_json", "[]"),
            needs_attention=bool(d.get("needs_attention", False)),
        )

    def undo_import_batch(
        self, batch_id: str, profile_id: Optional[int] = None
    ) -> dict[str, int]:
        tx_q: dict[str, Any] = {"import_batch_id": batch_id}
        inv_q: dict[str, Any] = {"import_batch_id": batch_id}
        if profile_id is not None:
            tx_q["profile_id"] = profile_id
            inv_q["profile_id"] = profile_id
        tx_res = self.db["transactions"].delete_many(tx_q)
        inv_res = self.db["investments"].delete_many(inv_q)
        return {
            "deleted_investments": int(inv_res.deleted_count),
            "deleted_transactions": int(tx_res.deleted_count),
        }

    def check_and_record_rate_limit(
        self, key: str, max_calls: int = 20, window_seconds: int = 60
    ) -> bool:
        now = _utc_now()
        doc = self.db["rate_limits"].find_one({"key": key})
        if doc and doc.get("expires_at") and _to_dt(doc["expires_at"]) > now:
            if int(doc.get("count", 0)) >= max_calls:
                return False
            self.db["rate_limits"].update_one({"key": key}, {"$inc": {"count": 1}})
            return True
        expires_at = now + timedelta(seconds=window_seconds)
        self.db["rate_limits"].update_one(
            {"key": key},
            {"$set": {"key": key, "count": 1, "expires_at": expires_at}},
            upsert=True,
        )
        return True


def get_store(db: Session = Depends(get_db)):
    if os.getenv("MONGODB_URI"):
        return MongoStore()
    return SQLStore(db)
