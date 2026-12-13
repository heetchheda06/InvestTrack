# InvestTrack QA Report

**Environment:** Windows / FastAPI + SQLAlchemy 2.0 + React 18 + Vite 6 + Playwright  
**Test Database:** Isolated temporary SQLite DBs per test run (production/user data untouched)

## Summary
- **Status:** Complete (All 43 automated tests passing, 0 warnings, frontend production build clean)
- **Total Bugs Found:** 3 (0 Critical, 1 High, 2 Medium, 0 Low)
- **Fixed & Verified:** 3 / 3

## Test Suite Coverage
- **Backend & API Unit/Integration Tests (`pytest`):** 42 tests across `test_alerts.py`, `test_api.py`, `test_asset_updates.py`, `test_auth.py`, `test_calculations.py`, `test_family_profiles.py`, `test_google_auth.py`, `test_qa_e2e_api.py`, `test_smart_import.py`.
- **Browser End-to-End Test (Playwright + Chromium):** `tests/test_playwright_e2e.py` — tests loading screen offline error + Retry, 3-step signup + recovery codes + PIN keypad + unlock, Investments (Stock live preview + FD auto-maturity + double-check disclaimer + Gold/Crypto removal), Family Profiles creation + reload persistence + Family Overview, Smart Import CSV upload & review, Transactions ledger, responsive layout (`360px`, `768px`, `1280px`), Settings (`Reduce effects`), zero uncaught page errors, zero 5xx responses, and zero console errors.
- **Frontend Production Build (`npm run build`):** Passed cleanly (`vite build`).
- **Clean-Install & Isolation Check:** All tests run against fresh temporary SQLite databases (`DATABASE_URL=sqlite:///<tmp_path>`, `MONGODB_URI=""`), leaving production/user databases completely untouched.

---

## Bug Log

| ID | Page / Feature | Severity | Steps to Reproduce | Expected vs Actual | Root Cause | Fix & Files Changed | Status |
|---|---|---|---|---|---|---|---|
| BUG-01 | Family Profiles / ProfilePicker | High | Create a 2nd profile, then refresh or navigate directly via URL (e.g. `/family`) | Expected: stay on remembered active profile. Actual: `ProfilePicker` ("Who's investing today?") re-appeared on every page reload. | `pickerShownForSession` was stored only in React `useState` instead of `sessionStorage`, so browser reloads reset it to `false`. | Persisted `investtrack_picker_done` in `sessionStorage` (cleared on logout/lock), while still showing picker if active profile is locked. (`frontend/src/context/ProfileContext.jsx`) | Verified |
| BUG-02 | Security / CSP Headers | Medium | Open app served by FastAPI and check browser console | Expected: 0 CSP errors. Actual: browser console reported CSP violations blocking Google Fonts stylesheet (`style-src`) and Three.js WebGL `blob:` worker (`worker-src`). | `Content-Security-Policy` in `main.py` lacked `https://fonts.googleapis.com` in `style-src`, `https://fonts.gstatic.com` in `font-src`, and `blob:` in `worker-src`. | Updated `add_security_headers` CSP in `backend/app/main.py` to allow Google Fonts, `worker-src 'self' blob:`, `https:` images (avatars), and Firebase auth endpoints. | Verified |
| BUG-03 | Responsive / Tablet & Desktop Navbar | Medium | Open any authenticated page at `768px` or `1280px` width | Expected: no horizontal overflow (`scrollWidth <= clientWidth`). Actual: `580px` overflow at `768px` and `68px` overflow at `1280px` due to navbar link + action width. | `.topbar` wrapping only applied below `640px`, and `.nav-links` / `.nav-link` padding caused total navbar width (~1348px) to exceed `1280px`. | Moved `.topbar` wrapping to `@media (max-width: 1024px)`, tightened `.nav-link` spacing/padding, and added `min-width: 0; overflow-x: auto` on `.nav-links` in `frontend/src/styles/index.css`. | Verified |
