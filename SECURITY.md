# InvestTrack Security Architecture (`SECURITY.md`)

InvestTrack is hardened using **only free-tier tools and services**:
- **Hosting / Compute:** Render Free Plan (512 MB RAM, Python `3.13.5`) + Firebase Hosting Free Tier
- **Database:** MongoDB Atlas M0 (Free)
- **Authentication:** Custom 3-step sequential flow + optional TOTP 2FA (`pyotp`) + Firebase Auth (Google Sign-In, free)
- **Bot Protection:** Cloudflare Turnstile (free), honeypot fields, minimum submit-time checks, and MongoDB TTL rate limiting
- **Alerts:** Free SMTP (Brevo free tier or Gmail App Password)
- **Supply Chain & Scanning:** `gitleaks`, Dependabot, `pip-audit`, `npm audit`, `ruff`, and OWASP ZAP Baseline

---

## 1. Threat Model & Implemented Controls

| Threat | Implemented Control |
|---|---|
| Credential stuffing & brute force | 3-step login (Sign-in/Google -> PIN -> Password -> optional TOTP), Argon2id hashing (`memory_cost=19456` tuned for 512 MB), progressive delays, 5-attempt / 15-min lockouts persisted in MongoDB. |
| Automated bots on auth forms | Cloudflare Turnstile server-side verification (`TURNSTILE_SECRET_KEY`), fail-closed when enabled, hidden honeypot (`website`), minimum submit time (`form_started_at`). |
| Session hijacking & token replay | Short-lived access JWT (15 min) + rotating refresh token (7 days) in `HttpOnly`, `Secure`, `SameSite` cookies. Refresh token reuse revokes the entire session family and sends a security alert. |
| CSRF | Double-submit CSRF cookie + `X-CSRF-Token` header verified via constant-time `secrets.compare_digest` on all state-changing requests. |
| IDOR (cross-profile / cross-user) | Every query filters by authenticated `user.id` and validated `profile_id` (`X-Profile-Id`), returning `404` on mismatch. |
| NoSQL operator injection | Pydantic v2 validation + global JSON middleware rejecting keys starting with `$` or containing `.`. |
| XSS & clickjacking | React auto-escaping (no `dangerouslySetInnerHTML`), strict `Content-Security-Policy` (`object-src 'none'`, `frame-ancestors 'none'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cross-Origin-Opener-Policy: same-origin-allow-popups`. |
| Sensitive data exposure at rest | AES-256-GCM field-level encryption (`ENCRYPTION_KEY`, `enc:v1:...` prefix for rotation) on `policy_number`, `fd_number`, `folio_number`, `notes`, and `totp_secret_enc`. |
| Malicious file uploads & prompt injection | Magic-byte validation (`filetype`), blocked macro/executable extensions (`.xlsm`, `.docm`, `.exe`, `.js`, `.html`, `.zip`), ZIP bomb & `vbaProject.bin` checks, random temp filenames deleted immediately after import, PAN/Aadhaar/account masking before LLM calls. |
| Secret leaks & vulnerable deps | `.gitignore`, `.pre-commit-config.yaml` (`gitleaks`), GitHub Actions (`gitleaks`, `pip-audit`, `npm audit --audit-level=high`, `ruff`, `pytest`), Dependabot. |

---

## 2. Environment Variables

### Backend (Render)
- `INVESTTRACK_ENV=production` (disables `/docs`, `/redoc`, `/openapi.json`)
- `REQUIRE_MONGODB=true`
- `MONGODB_URI` — Least-privilege Atlas M0 URI (`readWrite` on `investtrack` DB only, TLS enabled)
- `MONGODB_DB_NAME=investtrack`
- `INVESTTRACK_SECRET_KEY` — 48+ char random secret for JWT signing
- `ENCRYPTION_KEY` — 64-char hex (32-byte) AES-256-GCM key for sensitive field encryption
- `ENCRYPTION_KEY_VERSION=v1` (and `ENCRYPTION_LEGACY_KEYS_JSON` during key rotation)
- `INVESTTRACK_COOKIE_SECURE=true`
- `INVESTTRACK_ALLOWED_ORIGINS` — Exact Firebase Hosting origin(s), e.g. `https://investtrack-3a015.web.app`
- `INVESTTRACK_ALLOWED_HOSTS` — Exact backend host(s), e.g. `investtrack-api.onrender.com`
- `TURNSTILE_SITE_KEY` & `TURNSTILE_SECRET_KEY` — Cloudflare Turnstile keys
- `FIREBASE_PROJECT_ID` & `FIREBASE_SERVICE_ACCOUNT_JSON` — Firebase Admin verification
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` — Free SMTP alerts & OTPs
- `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` — Smart Import extraction

### Frontend (`.env` / Vite build)
- `VITE_API_BASE_URL` — Backend `/api` URL
- `VITE_TURNSTILE_SITE_KEY` — Cloudflare Turnstile public site key
- `VITE_FIREBASE_*` — Firebase Web SDK config

---

## 3. Free-Tier Setup Guides

### A. MongoDB Atlas M0 (Least Privilege)
1. In Atlas -> **Database Access**, create a dedicated user with **Built-in Role: `readWrite` on database `investtrack` only** (never `atlasAdmin` or `readWriteAnyDatabase`).
2. Generate a strong 32+ char random password and ensure TLS is enforced (default on `mongodb+srv://`).
3. **Network Access:** Render's free tier does not provide static outbound IPs, so `0.0.0.0/0` is required on free plans. Mitigate by enabling **Atlas Alerts** (unusual connections, failed logins) and rotating the DB password periodically.

### B. Cloudflare Turnstile (Free)
1. Go to Cloudflare Dashboard -> **Turnstile** -> **Add Widget** (Free).
2. Add hostnames: `investtrack-3a015.web.app`, `localhost`.
3. Choose **Managed** mode and copy the Site Key and Secret Key into Render/Frontend env vars.
4. *(Optional future step)*: If you later buy a custom domain, you can place Cloudflare's free proxy in front of it for WAF/DDoS protection.

### C. Free SMTP Alerts (Brevo / Gmail)
- **Brevo Free Tier:** 300 emails/day free; use `smtp-relay.brevo.com`, port `587`, and your SMTP key.
- **Gmail App Password:** Enable 2FA on Google, generate an App Password, and use `smtp.gmail.com:587`.

---

## 4. Key Rotation & Incident Response Checklist

### Key Rotation
```bash
# 1. Generate new keys
python scripts/rotate_keys.py --generate

# 2. Re-encrypt MongoDB fields under v2 while keeping v1 in ENCRYPTION_LEGACY_KEYS_JSON
ENCRYPTION_LEGACY_KEYS_JSON='{"v1":"<OLD_KEY>"}' \
ENCRYPTION_KEY='<NEW_KEY>' \
ENCRYPTION_KEY_VERSION='v2' \
MONGODB_URI='mongodb+srv://...' \
python scripts/rotate_keys.py --reencrypt-mongo
```

### Incident Response Checklist
1. **Revoke all sessions:** Click **Log out everywhere** in Settings -> Logged-in Devices (or clear `user_sessions` in MongoDB).
2. **Rotate secrets:** Rotate `INVESTTRACK_SECRET_KEY`, `ENCRYPTION_KEY` (via `rotate_keys.py`), MongoDB Atlas password, SMTP password, and AI API keys.
3. **Inspect audit logs:** Review Settings -> Security Activity (or `audit_logs` collection in MongoDB, retained 180 days).
4. **Reset credentials:** Change account password, security PIN, and regenerate 2FA + recovery codes.

---

## 5. Verification & Known Trade-offs
- **OWASP ZAP Baseline:** Run locally against staging with Docker:
  ```bash
  docker run --rm -t ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://host.docker.internal:8000
  ```
- **WebAuthn Passkeys:** Deferred to Future Ideas because InvestTrack enforces a strict sequential 3-step login flow (Step 1 -> PIN -> Password -> optional TOTP).
- **Atlas `0.0.0.0/0`:** Required on Render Free Plan due to dynamic outbound IPs; mitigated via least-privilege DB user, TLS, and field-level AES-256-GCM encryption.
