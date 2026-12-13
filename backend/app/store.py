from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional

from fastapi import Depends
from pymongo import MongoClient, ReturnDocument
from sqlalchemy.orm import Session, joinedload, selectinload

from .database import get_db
from .models import (
    AlertState,
    AppNotice,
    AuthAttempt,
    ImportItem,
    ImportJob,
    Investment,
    OtpCode,
    RecoveryCode,
    Transaction,
    User,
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

    # --- Investments ---
    def list_investments(
        self, asset_type: Optional[str] = None, search: Optional[str] = None
    ) -> list[Investment]:
        q = self.db.query(Investment).options(selectinload(Investment.transactions))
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

    def get_investment(self, investment_id: int) -> Optional[Investment]:
        return (
            self.db.query(Investment)
            .options(selectinload(Investment.transactions))
            .filter(Investment.id == investment_id)
            .first()
        )

    def create_investment(self, data: dict[str, Any]) -> Investment:
        inv = Investment(**data)
        self.db.add(inv)
        self.db.commit()
        self.db.refresh(inv)
        return self.get_investment(inv.id)

    def update_investment(
        self, investment_id: int, updates: dict[str, Any]
    ) -> Optional[Investment]:
        inv = self.get_investment(investment_id)
        if not inv:
            return None
        for k, v in updates.items():
            setattr(inv, k, v)
        self.db.commit()
        return self.get_investment(investment_id)

    def delete_investment(self, investment_id: int) -> bool:
        inv = self.db.query(Investment).filter(Investment.id == investment_id).first()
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
    ) -> list[Transaction]:
        q = (
            self.db.query(Transaction)
            .options(joinedload(Transaction.investment))
            .join(Investment)
        )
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

    def get_transaction(self, transaction_id: int) -> Optional[Transaction]:
        return (
            self.db.query(Transaction)
            .options(joinedload(Transaction.investment))
            .filter(Transaction.id == transaction_id)
            .first()
        )

    def create_transaction(self, data: dict[str, Any]) -> Transaction:
        tx = Transaction(**data)
        self.db.add(tx)
        if data.get("type") == "maturity":
            inv = (
                self.db.query(Investment)
                .filter(Investment.id == data["investment_id"])
                .first()
            )
            if inv:
                inv.status = "closed"
        self.db.commit()
        return self.get_transaction(tx.id)

    def update_transaction(
        self, transaction_id: int, updates: dict[str, Any]
    ) -> Optional[Transaction]:
        tx = self.get_transaction(transaction_id)
        if not tx:
            return None
        for k, v in updates.items():
            setattr(tx, k, v)
        self.db.commit()
        return self.get_transaction(transaction_id)

    def delete_transaction(self, transaction_id: int) -> bool:
        tx = self.db.query(Transaction).filter(Transaction.id == transaction_id).first()
        if not tx:
            return False
        self.db.delete(tx)
        self.db.commit()
        return True

    # --- Alerts ---
    def list_alert_states(self) -> list[AlertState]:
        return self.db.query(AlertState).all()

    def upsert_alert_state(
        self,
        investment_id: int,
        alert_type: str,
        dismissed_at: Optional[datetime],
        snoozed_until: Optional[date],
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
                investment_id=investment_id,
                alert_type=alert_type,
                dismissed_at=dismissed_at,
                snoozed_until=snoozed_until,
            )
            self.db.add(state)
        else:
            state.dismissed_at = dismissed_at
            state.snoozed_until = snoozed_until
        self.db.commit()

    # --- Bulk CSV & Backup/Restore ---
    def export_all_for_backup(self) -> list[Investment]:
        return (
            self.db.query(Investment)
            .options(selectinload(Investment.transactions))
            .order_by(Investment.id.asc())
            .all()
        )

    def export_all_transactions_asc(self) -> list[Transaction]:
        return (
            self.db.query(Transaction)
            .options(joinedload(Transaction.investment))
            .order_by(Transaction.date.asc(), Transaction.id.asc())
            .all()
        )

    def restore_all(self, entries: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> tuple[int, int]:
        self.db.query(Transaction).delete()
        self.db.query(Investment).delete()
        self.db.flush()
        inv_count = 0
        tx_count = 0
        for inv_data, txs_data in entries:
            inv = Investment(**inv_data)
            self.db.add(inv)
            self.db.flush()
            inv_count += 1
            for tx_data in txs_data:
                tx_data_copy = dict(tx_data)
                tx_data_copy["investment_id"] = inv.id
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
    ) -> ImportJob:
        job = ImportJob(
            id=job_id,
            status=status,
            file_names_json=file_names_json,
            expires_at=expires_at,
        )
        self.db.add(job)
        self.db.commit()
        return self.get_import_job(job_id)

    def get_import_job(self, job_id: str) -> Optional[ImportJob]:
        return (
            self.db.query(ImportJob)
            .options(selectinload(ImportJob.items))
            .filter(ImportJob.id == job_id)
            .first()
        )

    def update_import_job(self, job_id: str, updates: dict[str, Any]) -> Optional[ImportJob]:
        job = self.db.query(ImportJob).filter(ImportJob.id == job_id).first()
        if not job:
            return None
        for k, v in updates.items():
            setattr(job, k, v)
        self.db.commit()
        return self.get_import_job(job_id)

    def replace_import_items(self, job_id: str, items: list[dict[str, Any]]) -> list[ImportItem]:
        self.db.query(ImportItem).filter(ImportItem.job_id == job_id).delete()
        for item_data in items:
            self.db.add(ImportItem(job_id=job_id, **item_data))
        self.db.commit()
        job = self.get_import_job(job_id)
        return job.items if job else []

    def update_import_item(self, item_id: int, updates: dict[str, Any]) -> Optional[ImportItem]:
        item = self.db.query(ImportItem).filter(ImportItem.id == item_id).first()
        if not item:
            return None
        for k, v in updates.items():
            setattr(item, k, v)
        self.db.commit()
        self.db.refresh(item)
        return item

    def undo_import_batch(self, batch_id: str) -> dict[str, int]:
        tx_deleted = (
            self.db.query(Transaction)
            .filter(Transaction.import_batch_id == batch_id)
            .delete(synchronize_session=False)
        )
        inv_deleted = (
            self.db.query(Investment)
            .filter(Investment.import_batch_id == batch_id)
            .delete(synchronize_session=False)
        )
        self.db.commit()
        return {"deleted_investments": inv_deleted, "deleted_transactions": tx_deleted}


# --- MongoDB Store ---

_mongo_client: Optional[MongoClient] = None


def _get_mongo_db():
    global _mongo_client
    uri = os.getenv("MONGODB_URI")
    db_name = os.getenv("MONGODB_DB_NAME", "investtrack")
    if _mongo_client is None:
        _mongo_client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        db = _mongo_client[db_name]
        db["users"].create_index("email", unique=True)
        db["users"].create_index("username", unique=True)
        db["users"].create_index("firebase_uid", unique=True, sparse=True)
        db["investments"].create_index("id", unique=True)
        db["transactions"].create_index("id", unique=True)
        db["transactions"].create_index("investment_id")
        db["alert_states"].create_index([("investment_id", 1), ("alert_type", 1)], unique=True)
    return _mongo_client[db_name]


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
            created_at=_to_dt(doc.get("created_at")),
            updated_at=_to_dt(doc.get("updated_at")),
        )

    @staticmethod
    def _doc_to_tx(doc: dict, inv: Optional[SimpleNamespace] = None) -> SimpleNamespace:
        return SimpleNamespace(
            id=doc["id"],
            investment_id=doc["investment_id"],
            type=doc["type"],
            date=_to_date(doc["date"]),
            quantity=doc.get("quantity"),
            price=doc.get("price"),
            amount=doc["amount"],
            fees=doc.get("fees", 0.0),
            notes=doc.get("notes"),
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
            policy_number=doc.get("policy_number"),
            sum_assured=doc.get("sum_assured"),
            premium_amount=doc.get("premium_amount"),
            premium_frequency=doc.get("premium_frequency"),
            folio_number=doc.get("folio_number"),
            invested_amount=doc.get("invested_amount"),
            sip_status=doc.get("sip_status"),
            sip_amount=doc.get("sip_amount"),
            sip_frequency=doc.get("sip_frequency"),
            sip_day=doc.get("sip_day"),
            sip_start_date=_to_date(doc.get("sip_start_date")),
            sip_end_date=_to_date(doc.get("sip_end_date")),
            sip_stop_date=_to_date(doc.get("sip_stop_date")),
            units_held_manual=doc.get("units_held_manual"),
            fd_number=doc.get("fd_number"),
            principal_amount=doc.get("principal_amount"),
            tenure_value=doc.get("tenure_value"),
            tenure_unit=doc.get("tenure_unit"),
            compounding_frequency=doc.get("compounding_frequency"),
            maturity_amount=doc.get("maturity_amount"),
            maturity_amount_is_manual=bool(doc.get("maturity_amount_is_manual", False)),
            tds_note=doc.get("tds_note"),
            status=doc.get("status", "active"),
            notes=doc.get("notes"),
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
        self, asset_type: Optional[str] = None, search: Optional[str] = None
    ) -> list[SimpleNamespace]:
        q: dict[str, Any] = {}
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

    def get_investment(self, investment_id: int) -> Optional[SimpleNamespace]:
        doc = self.db["investments"].find_one({"id": investment_id})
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
        doc.setdefault("status", "active")
        doc.setdefault("maturity_amount_is_manual", False)
        doc["created_at"] = now
        doc["updated_at"] = now
        self.db["investments"].insert_one(doc)
        return self._doc_to_inv(doc, [])

    def update_investment(
        self, investment_id: int, updates: dict[str, Any]
    ) -> Optional[SimpleNamespace]:
        upd = dict(updates)
        for dfield in ("start_date", "maturity_date", "sip_start_date", "sip_end_date", "sip_stop_date"):
            if dfield in upd:
                upd[dfield] = _ser_date(upd[dfield])
        upd["updated_at"] = _utc_now()
        res = self.db["investments"].update_one({"id": investment_id}, {"$set": upd})
        if res.matched_count == 0:
            return None
        return self.get_investment(investment_id)

    def delete_investment(self, investment_id: int) -> bool:
        res = self.db["investments"].delete_one({"id": investment_id})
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
    ) -> list[SimpleNamespace]:
        inv_map = {
            d["id"]: self._doc_to_inv(d, [])
            for d in self.db["investments"].find({})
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
                notes = (d.get("notes") or "").lower()
                if term not in inv.name.lower() and term not in notes:
                    continue
            results.append(self._doc_to_tx(d, inv))
        return results

    def get_transaction(self, transaction_id: int) -> Optional[SimpleNamespace]:
        doc = self.db["transactions"].find_one({"id": transaction_id})
        if not doc:
            return None
        inv_doc = self.db["investments"].find_one({"id": doc["investment_id"]})
        inv = self._doc_to_inv(inv_doc, []) if inv_doc else None
        return self._doc_to_tx(doc, inv)

    def create_transaction(self, data: dict[str, Any]) -> SimpleNamespace:
        doc = dict(data)
        doc["id"] = self._next_id("transactions")
        doc["date"] = _ser_date(doc["date"])
        doc["created_at"] = _utc_now()
        self.db["transactions"].insert_one(doc)
        if doc.get("type") == "maturity":
            self.db["investments"].update_one(
                {"id": doc["investment_id"]},
                {"$set": {"status": "closed", "updated_at": _utc_now()}},
            )
        return self.get_transaction(doc["id"])

    def update_transaction(
        self, transaction_id: int, updates: dict[str, Any]
    ) -> Optional[SimpleNamespace]:
        upd = dict(updates)
        if "date" in upd:
            upd["date"] = _ser_date(upd["date"])
        res = self.db["transactions"].update_one({"id": transaction_id}, {"$set": upd})
        if res.matched_count == 0:
            return None
        return self.get_transaction(transaction_id)

    def delete_transaction(self, transaction_id: int) -> bool:
        res = self.db["transactions"].delete_one({"id": transaction_id})
        return res.deleted_count > 0

    # --- Alerts ---
    def list_alert_states(self) -> list[SimpleNamespace]:
        docs = self.db["alert_states"].find({})
        return [
            SimpleNamespace(
                id=d.get("id", 0),
                investment_id=d["investment_id"],
                alert_type=d["alert_type"],
                dismissed_at=_to_dt(d.get("dismissed_at")),
                snoozed_until=_to_date(d.get("snoozed_until")),
            )
            for d in docs
        ]

    def upsert_alert_state(
        self,
        investment_id: int,
        alert_type: str,
        dismissed_at: Optional[datetime],
        snoozed_until: Optional[date],
    ) -> None:
        self.db["alert_states"].update_one(
            {"investment_id": investment_id, "alert_type": alert_type},
            {
                "$set": {
                    "dismissed_at": dismissed_at,
                    "snoozed_until": _ser_date(snoozed_until),
                }
            },
            upsert=True,
        )

    # --- Bulk CSV & Backup/Restore ---
    def export_all_for_backup(self) -> list[SimpleNamespace]:
        docs = list(self.db["investments"].find({}).sort("id", 1))
        return self._attach_txs(docs)

    def export_all_transactions_asc(self) -> list[SimpleNamespace]:
        inv_map = {
            d["id"]: self._doc_to_inv(d, [])
            for d in self.db["investments"].find({})
        }
        docs = list(self.db["transactions"].find({}).sort([("date", 1), ("id", 1)]))
        return [self._doc_to_tx(d, inv_map.get(d["investment_id"])) for d in docs]

    def restore_all(self, entries: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> tuple[int, int]:
        self.db["transactions"].delete_many({})
        self.db["investments"].delete_many({})
        inv_count = 0
        tx_count = 0
        for inv_data, txs_data in entries:
            inv = self.create_investment(inv_data)
            inv_count += 1
            for tx_data in txs_data:
                tx_copy = dict(tx_data)
                tx_copy["investment_id"] = inv.id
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
    ) -> SimpleNamespace:
        now = _utc_now()
        doc = {
            "id": job_id,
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

    def get_import_job(self, job_id: str) -> Optional[SimpleNamespace]:
        doc = self.db["import_jobs"].find_one({"id": job_id})
        if not doc:
            return None
        item_docs = list(self.db["import_items"].find({"job_id": job_id}).sort("id", 1))
        items = [
            SimpleNamespace(
                id=d["id"],
                job_id=d["job_id"],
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

    def replace_import_items(self, job_id: str, items: list[dict[str, Any]]) -> list[SimpleNamespace]:
        self.db["import_items"].delete_many({"job_id": job_id})
        for item_data in items:
            doc = dict(item_data)
            doc["id"] = self._next_id("import_items")
            doc["job_id"] = job_id
            self.db["import_items"].insert_one(doc)
        job = self.get_import_job(job_id)
        return job.items if job else []

    def update_import_item(self, item_id: int, updates: dict[str, Any]) -> Optional[SimpleNamespace]:
        res = self.db["import_items"].update_one({"id": item_id}, {"$set": dict(updates)})
        if res.matched_count == 0:
            return None
        d = self.db["import_items"].find_one({"id": item_id})
        return SimpleNamespace(
            id=d["id"],
            job_id=d["job_id"],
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

    def undo_import_batch(self, batch_id: str) -> dict[str, int]:
        tx_res = self.db["transactions"].delete_many({"import_batch_id": batch_id})
        inv_res = self.db["investments"].delete_many({"import_batch_id": batch_id})
        return {
            "deleted_investments": int(inv_res.deleted_count),
            "deleted_transactions": int(tx_res.deleted_count),
        }


def get_store(db: Session = Depends(get_db)):
    if os.getenv("MONGODB_URI"):
        return MongoStore()
    return SQLStore(db)
