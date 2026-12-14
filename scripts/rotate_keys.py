"""
Helper script to generate new InvestTrack cryptographic keys and re-encrypt
existing MongoDB or SQLite fields during key rotation.

Usage:
  1. Generate fresh keys:
     python scripts/rotate_keys.py --generate

  2. Rotate field encryption key in MongoDB (re-encrypts enc:v1:... -> enc:v2:...):
     ENCRYPTION_LEGACY_KEYS_JSON='{"v1":"<old_key>"}' \
     ENCRYPTION_KEY='<new_key>' \
     ENCRYPTION_KEY_VERSION='v2' \
     MONGODB_URI='mongodb+srv://...' \
     python scripts/rotate_keys.py --reencrypt-mongo
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


def generate_keys() -> None:
    print("# Paste these into Render / .env (never commit to git):")
    print(f"INVESTTRACK_SECRET_KEY={secrets.token_urlsafe(48)}")
    print(f"ENCRYPTION_KEY={secrets.token_hex(32)}")
    print("ENCRYPTION_KEY_VERSION=v2")


def reencrypt_mongo() -> None:
    from app.crypto import decrypt_field, encrypt_field
    from app.store import MongoStore

    store = MongoStore()
    db = store.db
    updated = 0

    for col_name, fields in (
        ("investments", ("policy_number", "folio_number", "fd_number", "notes")),
        ("transactions", ("notes",)),
        ("profiles", ("notes",)),
        ("users", ("totp_secret_enc", "totp_pending_secret_enc")),
    ):
        for doc in db[col_name].find({}):
            patch = {}
            for f in fields:
                val = doc.get(f)
                if val:
                    plain = decrypt_field(val)
                    if plain != "[encrypted]":
                        patch[f] = encrypt_field(plain)
            if patch:
                db[col_name].update_one({"_id": doc["_id"]}, {"$set": patch})
                updated += 1
    print(f"Re-encrypted {updated} documents under key version {os.getenv('ENCRYPTION_KEY_VERSION', 'v1')}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--reencrypt-mongo", action="store_true")
    args = parser.parse_args()
    if args.generate:
        generate_keys()
    elif args.reencrypt_mongo:
        reencrypt_mongo()
    else:
        parser.print_help()
