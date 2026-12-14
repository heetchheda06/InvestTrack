# InvestTrack

A complete, single-user personal investment portfolio tracker built for Indian investors. All amounts are stored locally in SQLite and displayed in INR (`₹`) using Indian number formatting (e.g., `₹1,25,000`).

## Features

- **5 Asset Classes:** Stocks & ETFs, Mutual Funds (amount-based with Active/Stopped/No-SIP status), Fixed Deposits (automatic maturity & daily accrued estimate with quarterly/monthly/half-yearly/yearly/simple compounding), LIC / Insurance Policies, and Other (PPF, NPS, bonds, real estate; any legacy Gold/Crypto holdings are automatically migrated to Other).
- **Accurate Calculations:** Pure-Python calculation engine (`backend/app/calculations.py`) supporting average-cost basis, realised/unrealised/total P&L, return %, XIRR (hidden as `—` if holding period < 30 days), and 90-day FD/LIC maturity & LIC premium due alerts.
- **Dashboard:** Portfolio summary cards, asset allocation donut chart, monthly invested bar chart, top gainers & losers, and upcoming maturity/premium alerts.
- **Investments & Detail Views:** Filter, search, sort, dynamic asset-specific forms, quick inline price/value updates, and full transaction history.
- **Transactions & CSV:** Cross-portfolio transaction ledger with date/type/asset filters, CSV export, and CSV import (`name, asset_type, date, type, quantity, price, amount, fees, notes, sip_status, sip_amount, principal, rate, tenure, compounding, maturity_amount`; auto-creates missing investments).
- **Local Data Safety:** All data stays in `backend/investtrack.db` with one-click JSON backup and restore.
- **Light & Dark Mode:** Responsive UI that works on desktop and mobile.

---

## Tech Stack

- **Backend:** Python, FastAPI, SQLAlchemy 2.0, SQLite, Pydantic v2
- **Frontend:** React, Vite, React Router, Recharts, Custom CSS

---

## Setup & Run Instructions

### 1. Backend Setup

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python seed.py
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python seed.py
```

### 2. Frontend Setup

In a new terminal from the project root:

```bash
cd frontend
npm install
npm run build
```

### 3. Run the App (One Command)

Once the frontend is built (`frontend/dist`), the FastAPI backend serves both the API and the React app:

**Windows:**
```powershell
cd backend
.\.venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**macOS / Linux:**
```bash
cd backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

### Development Mode (Hot Reload)

Run the backend on port `8000` and Vite dev server on port `5173` (proxying `/api` to `8000`):

```bash
# Terminal 1 (backend)
uvicorn app.main:app --reload --port 8000

# Terminal 2 (frontend)
cd frontend
npm run dev
```

Open **http://localhost:5173**.

---

## Running Tests

**Windows / macOS / Linux (inside `backend/` with venv active):**
```bash
pytest -v
```

---

## API Overview

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Health check |
| `GET` | `/api/portfolio/summary` | Portfolio KPIs, allocation, gainers/losers, monthly chart, alerts |
| `GET` | `/api/investments` | List investments (supports `asset_type`, `search`, `sort_by`, `sort_dir`) |
| `POST` | `/api/investments` | Create investment |
| `GET` | `/api/investments/{id}` | Get investment detail + metrics + transactions |
| `PUT` | `/api/investments/{id}` | Update investment |
| `PATCH` | `/api/investments/{id}/value` | Quick update `current_price` or `current_value` |
| `DELETE` | `/api/investments/{id}` | Delete investment & its transactions |
| `GET` | `/api/transactions` | List transactions (supports `start_date`, `end_date`, `type`, `investment_id`, `search`) |
| `POST` | `/api/transactions` | Create transaction (`amount = quantity * price` if both provided) |
| `PUT` | `/api/transactions/{id}` | Update transaction |
| `DELETE` | `/api/transactions/{id}` | Delete transaction |
| `GET` | `/api/alerts` | List active maturity, premium, and stale-price alerts |
| `POST` | `/api/alerts/{id}/{type}/dismiss` | Dismiss an alert |
| `POST` | `/api/alerts/{id}/{type}/snooze` | Snooze an alert for N days (default 7) |
| `GET` | `/api/data/transactions/csv` | Export all transactions as CSV |
| `POST` | `/api/data/transactions/csv` | Import transactions from CSV (auto-creates missing investments) |
| `POST` | `/api/data/backup` | Download AES-256-GCM encrypted `.enc` backup |
| `POST` | `/api/data/restore` | Re-authenticate and restore from encrypted `.enc` backup |
| `GET/POST` | `/api/auth/*` | 3-step authentication, OTP/recovery reset, lock, logout, change password/PIN |

---

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `INVESTTRACK_SECRET_KEY` | Auto-generated in `backend/.secret_key` | Signing secret for JWT step & session tokens |
| `INVESTTRACK_ALLOWED_ORIGINS` | `localhost:5173`, `localhost:8000` | Comma-separated CORS allowed origins |
| `DATABASE_URL` | `sqlite:///backend/investtrack.db` | SQLAlchemy database URL |
| `SMTP_HOST` | *(unset — dev mode)* | SMTP server host for sending 6-digit OTP emails |
| `SMTP_PORT` | `587` | SMTP server port (STARTTLS) |
| `SMTP_USER` | `""` | SMTP username |
| `SMTP_PASSWORD` | `""` | SMTP password |
| `SMTP_FROM` | `SMTP_USER` | Sender email address for OTP emails |

When `SMTP_HOST` is not set, 6-digit OTP codes are printed to the backend server console (`[DEV OTP] ...`).

---

## Security Notes

- **3-Step Authentication:** First-time setup creates the account and generates 8 one-time recovery codes. Every login requires Step 1 (email/username + password), Step 2 (4–6 digit PIN), and Step 3 (password confirmation) with short-lived server-validated step tokens.
- **Hashing:** Passwords, PINs, OTPs, and recovery codes are hashed with Argon2 (unique salt per secret). Plaintext secrets are never stored or logged.
- **Rate Limiting & Lockout:** 5 failed attempts at any step locks that step for 15 minutes (`HTTP 429` with `Retry-After`).
- **Sessions & CSRF:** Final session JWTs (30-minute expiry + 30-minute inactivity auto-logout) are stored in `HttpOnly`, `SameSite=Lax` cookies, paired with `X-CSRF-Token` verification on mutating `/api/*` requests and strict security headers (`CSP`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`).
- **Encrypted Backups:** Backups are encrypted with AES-256-GCM (PBKDF2-HMAC-SHA256 key derivation), and restoring requires re-entering your account password.

---

## 3D Architecture & Performance

- **Layered Canvas (`ThreeBackground.jsx`):** A fixed, `pointer-events: none` WebGL canvas renders behind the frosted-glass HTML UI (`z-index: 0` vs `z-index: 2`), lazy-loaded via `React.lazy`. It hosts `AmbientField.jsx` (instanced drifting particles + low-poly rings) and `VaultScene.jsx` (3-step login vault dial & door).
- **Interactive Dashboard Hero (`PortfolioHero3D.jsx`):** A dedicated lazy-loaded 3D stage with a central glass portfolio core and 7 orbiting asset-type planets sized by allocation. Supports drag-to-rotate with inertia, hover tooltips, and click-to-filter.
- **Disabling Effects:** Toggle **Reduce effects** in **Settings** (persisted in `localStorage`) or enable OS-level `prefers-reduced-motion` to switch to a static CSS gradient background with zero WebGL rendering, tilt, or confetti.
- **Performance Tips:**
  - Auto-detected quality tiers (`high`, `medium`, `low`) cap DPR at `2`, reduce instanced particle counts on lower-core/mobile devices, and disable `<EffectComposer>` postprocessing on mobile/low-end hardware.
  - Frame loops automatically pause (`frameloop="never"`) when the browser tab is hidden (`visibilitychange`) or when `PortfolioHero3D` scrolls out of view (`IntersectionObserver`).
  - Devices without WebGL automatically fall back to the CSS gradient theme and interactive 2D asset pills.

---

## Firebase Google Sign-In Setup

1. **Create / Open Firebase Project:** Go to [Firebase Console](https://console.firebase.google.com/), open your project (`investtrack-3a015`), then navigate to **Authentication → Sign-in method → Google**, enable it, and set your support email.
2. **Add Web App & Copy Config:** Go to **Project settings → General → Your apps → Web**, copy the config values into `frontend/.env` (use [frontend/.env.example](file:///c:/Users/Heet/OneDrive/Documents/Projects/Portfolio%20tracker/frontend/.env.example) as a template — never commit `.env`).
3. **Authorized Domains:** In **Authentication → Settings → Authorized domains**, ensure `localhost`, `127.0.0.1`, `investtrack-3a015.web.app`, and `investtrack-3a015.firebaseapp.com` are listed. Restrict your Web API key in Google Cloud Console to your domains.
4. **Backend Service Account:** In **Project settings → Service accounts → Generate new private key**, download the JSON key.
   - **Local:** set `FIREBASE_SERVICE_ACCOUNT_PATH=/path/to/firebase-service-account.json` (and `FIREBASE_PROJECT_ID=investtrack-3a015`).
   - **Render:** paste the JSON contents into `FIREBASE_SERVICE_ACCOUNT_JSON` (and set `FIREBASE_PROJECT_ID=investtrack-3a015`).

### Frontend Environment Variables (`frontend/.env`)
- `VITE_API_BASE_URL` — Backend `/api` URL (e.g. `https://investtrack-67xu.onrender.com/api`)
- `VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID`, `VITE_FIREBASE_STORAGE_BUCKET`, `VITE_FIREBASE_MESSAGING_SENDER_ID`, `VITE_FIREBASE_APP_ID`

### Backend Environment Variables (Google Auth)
- `FIREBASE_PROJECT_ID` — Firebase project ID (used to verify token `aud` claim)
- `FIREBASE_SERVICE_ACCOUNT_PATH` or `FIREBASE_SERVICE_ACCOUNT_JSON` — Service account credentials for `firebase-admin`

### Troubleshooting
- **`auth/popup-blocked`:** The app automatically falls back to `signInWithRedirect` when popups are blocked or on mobile screens.
- **`auth/unauthorized-domain`:** Add the current hostname to **Firebase Console → Authentication → Settings → Authorized domains**.
- **`401 Invalid or expired Google sign-in token`:** Ensure `FIREBASE_PROJECT_ID` matches the frontend `VITE_FIREBASE_PROJECT_ID` and your server clock is synced.

### Manual Test Checklist
- [ ] **New Google User:** Click *Continue with Google* → save 8 recovery codes → Step 2: set 4–6 digit PIN → Step 3: create app password → lands on Dashboard with Google avatar in navbar.
- [ ] **Returning Google User:** Click *Continue with Google* → Step 2: enter PIN → Step 3: enter app password → Dashboard.
- [ ] **Popup Blocked / Mobile:** Block popups in browser settings → click *Continue with Google* → redirects to Google and completes Step 1 on return.
- [ ] **Offline:** Disconnect network → click *Continue with Google* → shows friendly network error message without crashing.
- [ ] **Logout & Link/Unlink:** Click *Log out* in navbar profile menu → clears backend session cookie and Firebase state; test *Link/Unlink Google* in Settings.

---

## Future Ideas

- **Live Price Fetching:** Auto-refresh stock/ETF prices (NSE/BSE via Yahoo Finance), mutual fund NAVs (AMFI), and crypto prices on a schedule or button click.
- **Goal Tracking:** Link investments to financial goals (e.g., Retirement, Home Down Payment, Emergency Fund) with target amounts and progress bars.
- **Tax & Capital Gains Report:** Automated STCG/LTCG calculation for Indian equity and debt instruments by financial year (FY).
- **PDF Export:** Generate clean monthly or annual portfolio statement PDFs for personal records or CA review.

---

## Testing & Verification

### Automated Test Commands
```bash
# 1. Build frontend production bundle
cd frontend
npm install
npm run build

# 2. Run all backend + Playwright E2E tests (isolated temporary SQLite DBs)
cd ../backend
.\.venv\Scripts\python.exe -m pytest tests/ -v
```

### 5-Minute Manual Smoke-Test Checklist
1. **Startup & Loading:** Open the app; confirm the animated wealth loader centres cleanly and transitions to Sign Up / Sign In.
2. **3-Step Auth:** Complete Step 1 (Create account or Sign In / Continue with Google), save recovery codes, Step 2 (4–6 digit PIN), and Step 3 (password confirm).
3. **Dashboard:** Confirm KPI cards (Invested, Current Value, P&L, XIRR), Active SIP card, Alerts panel, and 3D hero/charts load with no console errors.
4. **Investments — Stocks & ETFs:** Add a stock (Quantity, Avg Buy Price, Current Price); verify live preview matches saved values and creates an opening Buy transaction.
5. **Investments — Mutual Funds:** Add a Mutual Fund with Active SIP; verify gain/loss math, SIP badge, and Pause/Resume SIP action.
6. **Investments — Fixed Deposits:** Add an FD (e.g. ₹2,00,000 @ 7% for 1 year, quarterly); verify auto-calculated Maturity Amount + amber double-check disclaimer.
7. **Tabs & Filters:** Switch across the 5 asset tabs (`All`, `Stocks & ETFs`, `Mutual Funds`, `Fixed Deposits`, `LIC / Insurance`, `Other`) and verify Gold/Crypto are absent.
8. **Transactions:** Filter by type/investment, edit or add a transaction, and test CSV Export.
9. **Family Profiles:** Add a member under **Family → Manage Profiles**, switch profiles in the navbar, reload the page (stays on active profile), and check **Family Overview** totals.
10. **Smart Import:** Upload a sample CSV/Excel/PDF/image, review extracted items in category tabs, and commit or undo.
11. **Backup & Settings:** Export an encrypted backup, toggle **Reduce effects** and **Light/Dark** theme, then test **Lock app** and **Log out**.

---

## Deploying on Render (Free Plan + MongoDB Atlas)

The repository includes [render.yaml](render.yaml) configured for Render's 512 MB free tier (`gunicorn` with 1 `UvicornWorker`, `healthCheckPath: /api/health`, and tuned Argon2 memory).

### Required & Optional Environment Variables
- `REQUIRE_MONGODB=true` — Fail fast at startup if `MONGODB_URI` is missing or unreachable.
- `MONGODB_URI` — MongoDB Atlas connection string (`mongodb+srv://...`, never committed).
- `MONGODB_DB_NAME=investtrack` — Target MongoDB database name.
- `INVESTTRACK_SECRET_KEY` — Strong random secret (`>= 16` chars) so JWT sessions survive Render restarts.
- `INVESTTRACK_COOKIE_SECURE=true` — Required for HTTPS cross-origin cookies (Firebase Hosting → Render).
- `INVESTTRACK_ALLOWED_ORIGINS` — Comma-separated frontend origins (e.g. `https://investtrack-3a015.web.app,https://investtrack-3a015.firebaseapp.com`).
- `FIREBASE_PROJECT_ID` & `FIREBASE_SERVICE_ACCOUNT_JSON` (or `FIREBASE_SERVICE_ACCOUNT_PATH`) — Firebase Admin SDK for Google Sign-In.
- `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` — AI extraction key for Smart Import.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` — Optional SMTP for OTP emails.

### Keep-Alive Setup (UptimeRobot / cron-job.org)
Render's free plan spins down after ~15 minutes of inactivity. To prevent cold starts:
1. Create a free monitor on **UptimeRobot** or **cron-job.org**.
2. Set the HTTP(S) target URL to `https://<your-render-service>.onrender.com/api/health`.
3. Set the check interval to **every 10 minutes**. (`/api/health` requires no auth and performs no DB writes.)
4. Use `GET /api/health/db` to verify live MongoDB Atlas connectivity (`ping`).

### One-Time SQLite → MongoDB Migration
If migrating from a local `investtrack.db` file:
```bash
cd backend
MONGODB_URI="mongodb+srv://..." python scripts/migrate_sqlite_to_mongo.py
```


---

## Cloudflare Turnstile & Brevo SMTP Setup

### Cloudflare Turnstile (Free Bot Protection)
1. In the **Cloudflare Dashboard → Turnstile**, create a widget in **Managed** mode (pre-clearance **Off**).
2. Add allowed hostnames: `investtrack-3a015.web.app` and `localhost`.
3. Set `VITE_TURNSTILE_SITE_KEY` in `frontend/.env` (public site key) and `TURNSTILE_SECRET_KEY` in **Render Environment** (or `backend/.env` locally — never commit `.env`).
4. **Important (Build-Time Variable):** `VITE_TURNSTILE_SITE_KEY` is embedded by Vite at **build time**. Whenever you add or change `VITE_TURNSTILE_SITE_KEY` in `frontend/.env`, you **must rebuild and redeploy** the frontend (`cd frontend && npm run build && firebase deploy --only hosting`).
5. **Allowed Hostnames:** `investtrack-3a015.web.app` and `localhost` (plus `investtrack-3a015.firebaseapp.com` and `127.0.0.1`).
6. **Checking Logs:** On verification failure, the backend logs `Turnstile siteverify failed: error-codes=[...] [request_id=... route=...]` in Render **Logs** (never the secret or token). Common codes: `missing-input-response`, `invalid-input-secret`, `invalid-input-response`, `timeout-or-duplicate`.
7. For local development and automated tests without hitting live Turnstile, Cloudflare's dummy test keys (`1x00000000000000000000AA` / `1x0000000000000000000000000000000AA`) work with the same env variables (`ENV=development` skips Turnstile when `TURNSTILE_SECRET_KEY` is unset).

### Brevo SMTP Email Alerts (Free Tier)
1. In **Brevo → SMTP & API → SMTP**, generate an SMTP key and verify your sender email address (`SMTP_FROM`).
2. Configure in **Render Environment** (or `backend/.env`):
   - `SMTP_HOST=smtp-relay.brevo.com`
   - `SMTP_PORT=587`
   - `SMTP_USER=<your-brevo-smtp-login>`
   - `SMTP_PASSWORD=<your-brevo-smtp-key>`
   - `SMTP_FROM=<verified-sender-email>`
3. **Troubleshooting:** Leave Brevo's **"Block unauthorized IP addresses"** setting **OFF**, because Render's free plan does not provide fixed outbound IP addresses.
4. Use **Settings → Security Activity → Send test email** to verify delivery.

### Rotating Secrets
- **Turnstile secret:** Rotate in Cloudflare Turnstile widget settings, then update `TURNSTILE_SECRET_KEY` in Render Environment (and local `backend/.env`).
- **Brevo SMTP key:** Generate a new SMTP key in Brevo, update `SMTP_PASSWORD` in Render Environment, then revoke the old key in Brevo.
- **App JWT & Encryption keys:** Run `python scripts/rotate_keys.py --generate` and follow [SECURITY.md](SECURITY.md) to re-encrypt fields and update Render Environment.
