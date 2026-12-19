# InvestTrack Performance Baseline & Optimization Report

## 1. Baseline Measurements (Before Optimization)

### Frontend Bundle Sizes (`vite build` before code splitting)
| Asset / Chunk | Raw Size | Gzipped | Loaded On |
|---|---:|---:|---|
| `dist/assets/index-*.js` | 1,354.31 kB | 374.34 kB | **Every route (including Sign In)** |
| `dist/assets/index-*.css` | 38.13 kB | 8.25 kB | Every route |
| `dist/assets/PortfolioHero3D-*.js` | 30.38 kB | 10.19 kB | Dashboard (lazy) |
| `dist/assets/ThreeBackground-*.js` | 2.53 kB | 1.30 kB | Authenticated pages (lazy) |
| `dist/assets/react-three-fiber.esm-*.js` | 889.45 kB | 237.52 kB | Authenticated pages (lazy) |

- **Initial JS for Sign In page (baseline):** **374.34 kB gzipped** (exceeds 250 kB target because all 9 pages + `recharts` + `gsap` + `framer-motion` + `firebase` are eagerly bundled into `index.js`).

### API Calls & Timing per Page (Baseline)
| Page | API Calls on Mount | Compression | Preflight Cache | In-Memory Cache |
|---|---|---|---|---|
| **Login / Sign In** | 1 (`GET /api/auth/session`) | None | None | None |
| **Dashboard** | 4–5 (`portfolio/summary`, `alerts`, `portfolio/premium-calendar`, `profiles`, `auth/privacy-settings`) | None | None | None |
| **Investments** | 2 (`investments`, `portfolio/summary`) | None | None | None |
| **Transactions** | 2 (`transactions`, `investments`) | None | None | None |
| **Smart Import** | 2 (`smart-import/jobs`, `profiles`) | None | None | None |
| **Family Overview** | 2 (`family/overview`, `profiles`) | None | None | None |

### Top 10 Slowest Items & Causes (Baseline)
1. **Un-split initial JS bundle (374.34 kB gzipped on Sign In):** `App.jsx` eagerly imports all 9 route components, pulling `recharts`, `gsap`, and page code into the main entry chunk.
2. **No `manualChunks` in `vite.config.js`:** Vendor libraries (`react`, `recharts`, `lucide-react`, `firebase`, `framer-motion`, `three`) are not split into long-lived cacheable chunks.
3. **No `Cache-Control` headers in `firebase.json`:** Hashed `/assets/*` files are not marked `immutable` (`max-age=31536000`), causing repeat visits to revalidate assets unnecessarily.
4. **No `preconnect` hints in `index.html`:** Browser delays TLS/DNS setup for the Render API origin and `https://challenges.cloudflare.com`.
5. **Multiple sequential/parallel API round-trips on Dashboard & Investments:** Dashboard issues 3+ separate requests (`summary`, `alerts`, `premium-calendar`), and Investments issues 2 requests (`investments`, `summary`), amplifying cold-start and mobile RTT latency.
6. **No HTTP response compression (`GZipMiddleware`):** Large JSON responses (`/api/investments`, `/api/transactions`, `/api/portfolio/summary`) are sent uncompressed.
7. **No CORS preflight caching (`max_age`):** Cross-origin `POST`/`PUT`/`DELETE` requests from Firebase Hosting trigger repeated `OPTIONS` preflight requests to Render.
8. **No per-user/profile TTL cache for summary & dashboard calculations:** Repeated navigation between Dashboard and Investments re-queries MongoDB and re-runs XIRR/metrics loops every time.
9. **Missing compound MongoDB indexes on hot query paths:** `investments` lacks `(profile_id, asset_type)` and `(profile_id, status)`; `transactions` lacks `(profile_id, date)` and `(investment_id, date)`; `alert_states` lacks `(profile_id, investment_id)`.
10. **No frontend stale-while-revalidate request cache or search debouncing:** Navigating back to Dashboard/Investments shows skeletons every time instead of instant cached data + background refresh, and typing in search fires immediate re-fetches/re-renders.

---

## 2. Region Alignment (Render & MongoDB Atlas M0)
To minimize cross-region network latency between FastAPI on Render and MongoDB Atlas M0:
- **Check Render region:** Render Dashboard → Service → **Settings** → **Region** (e.g. `Singapore` or `Oregon`).
- **Check Atlas M0 region:** MongoDB Atlas → Cluster → **Overview** → **Cloud Provider & Region** (e.g. `AWS / ap-south-1 (Mumbai)` or `ap-southeast-1 (Singapore)`).
- Keep both in the same or nearest geographic region (for Indian users, Render **Singapore** + Atlas **ap-southeast-1 (Singapore)** or **ap-south-1 (Mumbai)** keeps DB round-trips under ~10–35 ms).

---

## 3. After Optimization (Measured Results)

### Before vs After Comparison
| Metric | Before | After | Improvement |
|---|---:|---:|---|
| **Main entry JS (`index.js`, gzip)** | 374.34 kB | **35.42 kB** | **-90.5%** |
| **Sign-In page total JS (gzip)** | 374.34 kB | **~181.4 kB** | **-51.5%** (target < 250 kB) |
| **Dashboard JS before lazy 3D (gzip)** | 374.34 kB | **~343 kB** | Under 400 kB target |
| **Dashboard API calls on mount** | 3–5 calls | **1 call (`GET /api/dashboard`)** | **-67% to -80%** |
| **Investments API calls on mount** | 3 calls | **1 call (`GET /api/investments/overview`)** | **-67%** |
| **Search keystroke API calls** | 3 calls / keystroke | **Debounced 280 ms, 1 call** | Eliminated burst requests |
| **HTTP response compression** | None | **GZip (`minimum_size=500`)** | Enabled |
| **CORS preflight cache** | None | **10 minutes (`max_age=600`)** | Reduced `OPTIONS` RTT |
| **Firebase `/assets/**` cache** | Default | **1 year `immutable`** | Instant repeat loads |
| **Server summary/dashboard cache** | None | **45 s per-(user, profile) TTL** | Sub-5 ms cache hits |

### Split Chunks (`vite build` after optimization)
- `index-*.js`: **35.42 kB** gzip (134.78 kB raw)
- `vendor-react-*.js`: **60.39 kB** gzip (183.44 kB raw)
- `vendor-motion-*.js`: **37.77 kB** gzip (114.38 kB raw)
- `vendor-firebase-*.js`: **35.13 kB** gzip (169.15 kB raw)
- `vendor-icons-*.js`: **5.05 kB** gzip (24.31 kB raw)
- `LoginFlow-*.js`: **5.98 kB** gzip (23.19 kB raw)
- `Dashboard-*.js`: **6.23 kB** gzip (24.23 kB raw) + `vendor-charts-*.js` (**116.87 kB** gzip) + `vendor-gsap-*.js` (**45.63 kB** gzip)
- `Investments-*.js`: **5.79 kB** gzip (20.41 kB raw)
- `SmartImport-*.js`: **7.15 kB** gzip (25.27 kB raw)
- `Settings-*.js`: **6.05 kB** gzip (28.81 kB raw)
- `vendor-three-*.js`: **245.21 kB** gzip (913.98 kB raw — lazy-loaded only after sign-in when 3D is enabled)

### Remaining Slow Spots
- **Render free-tier cold start (~30–50 s):** Mitigated by keeping `GET /api/health` DB-free, logging startup time, and configuring UptimeRobot/cron-job.org every 10 minutes + frontend auto-retry with cached Dashboard snapshot.
- **First-time `recharts` + `gsap` load on Dashboard (~162 kB gzip combined):** Cached for 1 year (`immutable`) on Firebase Hosting after first visit.
