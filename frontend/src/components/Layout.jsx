import { useCallback, useEffect, useRef, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  ArrowLeftRight,
  Bell,
  ChevronDown,
  HardDriveDownload,
  LayoutDashboard,
  Lock,
  LogOut,
  Menu,
  Moon,
  PieChart,
  Plus,
  Settings as SettingsIcon,
  Sparkles,
  Sun,
  TrendingUp,
  User,
  Users,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { parseProfileAvatar, useProfiles } from "../context/ProfileContext";
import { useScene } from "../context/SceneContext";
import { Amount, PrivacyEyeButton } from "./Amount";
import AlertsPanel from "./AlertsPanel";

export default function Layout({ children, user, onLock, onLogout }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { theme, toggleTheme } = useScene();
  const {
    profiles,
    activeProfile,
    nonDefaultCount,
    maxFamilyProfiles,
    selectProfile,
    unlockAndSelectProfile,
  } = useProfiles();
  const [alerts, setAlerts] = useState([]);
  const [bellOpen, setBellOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [unlockModalProf, setUnlockModalProf] = useState(null);
  const [unlockPin, setUnlockPin] = useState("");
  const [unlockErr, setUnlockErr] = useState("");
  const [familyPromptDismissed, setFamilyPromptDismissed] = useState(
    () => localStorage.getItem("investtrack_family_prompt_dismissed") === "1"
  );
  const profileRef = useRef(null);
  const switcherRef = useRef(null);

  const loadAlerts = useCallback(async () => {
    try {
      const res = await api.getAlerts();
      setAlerts(res.alerts || []);
    } catch {
      // ignore navbar badge fetch errors
    }
  }, []);

  useEffect(() => {
    loadAlerts();
    setProfileOpen(false);
    setMoreOpen(false);
  }, [location.pathname, loadAlerts]);

  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return undefined;
    const onResize = () => {
      const isKb = window.innerWidth < 640 && vv.height < window.innerHeight * 0.75;
      document.body.classList.toggle("keyboard-open", isKb);
    };
    vv.addEventListener("resize", onResize);
    return () => {
      vv.removeEventListener("resize", onResize);
      document.body.classList.remove("keyboard-open");
    };
  }, []);

  useEffect(() => {
    const handler = () => loadAlerts();
    window.addEventListener("investtrack:alerts-updated", handler);
    return () => window.removeEventListener("investtrack:alerts-updated", handler);
  }, [loadAlerts]);

  useEffect(() => {
    const onDocClick = (e) => {
      if (profileRef.current && !profileRef.current.contains(e.target)) {
        setProfileOpen(false);
      }
      if (switcherRef.current && !switcherRef.current.contains(e.target)) {
        setSwitcherOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  const hasCritical = alerts.some((a) => a.severity === "critical");
  const hasWarn = alerts.some(
    (a) => a.severity === "high" || a.severity === "medium"
  );

  const initials = (user?.name || "U")
    .split(" ")
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  return (
    <div className="app-shell">
      <header className="topbar">
        <NavLink to="/" className="brand">
          <span className="brand-icon">
            <TrendingUp size={18} />
          </span>
          <span>InvestTrack</span>
        </NavLink>

        <nav className="nav-links" aria-label="Main navigation">
          <NavLink
            to="/"
            end
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
          >
            <LayoutDashboard size={16} />
            Dashboard
          </NavLink>
          <NavLink
            to="/investments"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
          >
            <PieChart size={16} />
            Investments
          </NavLink>
          <NavLink
            to="/transactions"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
          >
            <ArrowLeftRight size={16} />
            Transactions
          </NavLink>
          <NavLink
            to="/smart-import"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
          >
            <Sparkles size={16} />
            Smart Import
          </NavLink>
          <NavLink
            to="/family"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
          >
            <Users size={16} />
            Family
          </NavLink>
          <NavLink
            to="/settings"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
          >
            <SettingsIcon size={16} />
            Settings
          </NavLink>
        </nav>

        <div className="topbar-actions">
          {/* Active Family Profile Switcher */}
          {activeProfile && (
            <div className="profile-menu-wrap" ref={switcherRef}>
              <button
                type="button"
                className="profile-trigger"
                onClick={() => setSwitcherOpen((o) => !o)}
                aria-expanded={switcherOpen}
                aria-haspopup="menu"
                title="Switch family profile"
              >
                <span
                  style={{
                    width: 24,
                    height: 24,
                    borderRadius: "50%",
                    background: `${parseProfileAvatar(activeProfile.avatar).color}25`,
                    border: `1.5px solid ${parseProfileAvatar(activeProfile.avatar).color}`,
                    display: "grid",
                    placeItems: "center",
                    fontSize: "0.85rem",
                  }}
                >
                  {parseProfileAvatar(activeProfile.avatar).emoji}
                </span>
                <span className="profile-name">{activeProfile.name}</span>
                <ChevronDown size={14} />
              </button>

              {switcherOpen && (
                <div className="profile-dropdown" role="menu" style={{ minWidth: 240 }}>
                  <div className="profile-dropdown-header">
                    <div style={{ fontWeight: 700, fontSize: "0.84rem" }}>Family Profiles</div>
                    <div className="text-muted" style={{ fontSize: "0.75rem" }}>
                      {nonDefaultCount} of {maxFamilyProfiles} members used
                    </div>
                  </div>
                  {profiles.map((p) => {
                    const av = parseProfileAvatar(p.avatar);
                    const isCur = p.id === activeProfile.id;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        role="menuitem"
                        className="profile-dropdown-item"
                        style={{
                          justifyContent: "space-between",
                          background: isCur ? "var(--primary-soft)" : undefined,
                        }}
                        onClick={() => {
                          setSwitcherOpen(false);
                          if (p.is_locked) {
                            setUnlockModalProf(p);
                            setUnlockPin("");
                            setUnlockErr("");
                          } else {
                            selectProfile(p);
                          }
                        }}
                      >
                        <span style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                          <span>{av.emoji}</span>
                          <span>{p.name}</span>
                        </span>
                        <span className="text-muted" style={{ fontSize: "0.75rem" }}>
                          {p.is_locked ? <Lock size={12} /> : <Amount value={p.current_value ?? 0} compact />}
                        </span>
                      </button>
                    );
                  })}
                  <div style={{ borderTop: "1px solid var(--border)", margin: "0.25rem 0" }} />
                  <button
                    type="button"
                    role="menuitem"
                    className="profile-dropdown-item"
                    onClick={() => {
                      setSwitcherOpen(false);
                      navigate("/family");
                    }}
                  >
                    <Users size={15} /> Family Overview
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="profile-dropdown-item"
                    onClick={() => {
                      setSwitcherOpen(false);
                      navigate("/profiles");
                    }}
                  >
                    <User size={15} /> Manage Profiles
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="profile-dropdown-item"
                    disabled={nonDefaultCount >= maxFamilyProfiles}
                    title={
                      nonDefaultCount >= maxFamilyProfiles
                        ? `Limit of ${maxFamilyProfiles} family profiles reached`
                        : "Add a family member"
                    }
                    onClick={() => {
                      setSwitcherOpen(false);
                      navigate("/profiles");
                    }}
                  >
                    <Plus size={15} /> Add member
                  </button>
                </div>
              )}
            </div>
          )}

          <button
            className="btn btn-ghost btn-sm"
            onClick={() => navigate("/settings")}
            title="Save or bring back your data"
            aria-label="Save or bring back your data"
          >
            <HardDriveDownload size={16} />
          </button>

          <PrivacyEyeButton />

          <button
            className={`btn btn-ghost bell-btn ${
              hasCritical
                ? "bell-orb-critical"
                : hasWarn
                ? "bell-orb-warn"
                : ""
            }`}
            onClick={() => {
              loadAlerts();
              setBellOpen(true);
            }}
            aria-label={`Alerts (${alerts.length})`}
            title="View alerts & notifications"
          >
            <Bell size={18} />
            {alerts.length > 0 && (
              <span className="bell-badge">{alerts.length}</span>
            )}
          </button>

          <button
            className="btn btn-ghost"
            onClick={toggleTheme}
            aria-label="Toggle light/dark mode"
            title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          >
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
          </button>

          <div className="profile-menu-wrap" ref={profileRef}>
            <button
              type="button"
              className="profile-trigger"
              onClick={() => setProfileOpen((o) => !o)}
              aria-expanded={profileOpen}
              aria-haspopup="menu"
            >
              {user?.avatar_url ? (
                <img
                  src={user.avatar_url}
                  alt={user.name || "Profile"}
                  className="profile-avatar"
                  referrerPolicy="no-referrer"
                />
              ) : (
                <span className="profile-avatar profile-avatar-fallback">
                  {initials}
                </span>
              )}
              <span className="profile-name">{user?.name || "Account"}</span>
              <ChevronDown size={14} />
            </button>

            {profileOpen && (
              <div className="profile-dropdown" role="menu">
                <div className="profile-dropdown-header">
                  <div style={{ fontWeight: 700, fontSize: "0.9rem" }}>{user?.name}</div>
                  <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                    {user?.email}
                  </div>
                </div>
                <button
                  type="button"
                  role="menuitem"
                  className="profile-dropdown-item"
                  onClick={() => {
                    setProfileOpen(false);
                    navigate("/settings");
                  }}
                >
                  <User size={15} /> Profile &amp; Security
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="profile-dropdown-item"
                  onClick={() => {
                    setProfileOpen(false);
                    navigate("/settings");
                  }}
                >
                  <SettingsIcon size={15} /> Settings
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="profile-dropdown-item"
                  onClick={() => {
                    setProfileOpen(false);
                    onLock();
                  }}
                >
                  <Lock size={15} /> Lock for now
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="profile-dropdown-item text-loss"
                  onClick={() => {
                    setProfileOpen(false);
                    onLogout();
                  }}
                >
                  <LogOut size={15} /> Sign out
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <main className="main-content">
        {activeProfile && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: "0.75rem",
              marginBottom: "1rem",
            }}
          >
            <span
              className="badge"
              style={{
                background: `${parseProfileAvatar(activeProfile.avatar).color}1f`,
                color: parseProfileAvatar(activeProfile.avatar).color,
                border: `1px solid ${parseProfileAvatar(activeProfile.avatar).color}44`,
                padding: "0.35rem 0.75rem",
                fontSize: "0.82rem",
              }}
            >
              <span>{parseProfileAvatar(activeProfile.avatar).emoji}</span>
              <span>
                Active Profile: <strong>{activeProfile.name}</strong> ({activeProfile.relationship})
              </span>
            </span>

            {profiles.length === 1 && !familyPromptDismissed && (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "0.6rem",
                  fontSize: "0.82rem",
                  color: "var(--text-muted)",
                }}
              >
                <span>Add your family members to track everyone&apos;s investments in one place.</span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => navigate("/profiles")}
                >
                  Add Members →
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  aria-label="Dismiss prompt"
                  onClick={() => {
                    localStorage.setItem("investtrack_family_prompt_dismissed", "1");
                    setFamilyPromptDismissed(true);
                  }}
                >
                  <X size={14} />
                </button>
              </div>
            )}
          </div>
        )}
        {children}
      </main>

      {unlockModalProf && (
        <div className="modal-backdrop" onClick={() => setUnlockModalProf(null)}>
          <div className="modal" style={{ maxWidth: 400 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">Unlock {unlockModalProf.name}</h3>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setUnlockModalProf(null)}
                aria-label="Close"
              >
                <X size={18} />
              </button>
            </div>
            <form
              className="modal-form"
              onSubmit={async (e) => {
                e.preventDefault();
                setUnlockErr("");
                try {
                  await unlockAndSelectProfile(unlockModalProf.id, unlockPin);
                  setUnlockModalProf(null);
                } catch (err) {
                  setUnlockErr(err.message);
                }
              }}
            >
              <div className="modal-body">
                {unlockErr && <div className="alert-banner alert-error">{unlockErr}</div>}
                <div className="form-group">
                  <label className="form-label">Profile PIN</label>
                  <input
                    className="input"
                    type="password"
                    inputMode="numeric"
                    maxLength={6}
                    value={unlockPin}
                    onChange={(e) => setUnlockPin(e.target.value.replace(/\D/g, ""))}
                    autoFocus
                    required
                  />
                </div>
              </div>
              <div className="modal-footer">
                <button type="button" className="btn btn-secondary" onClick={() => setUnlockModalProf(null)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Unlock
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {bellOpen && (
        <div className="modal-backdrop" onClick={() => setBellOpen(false)}>
          <div
            className="modal"
            style={{ maxWidth: 640 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-header">
              <h3
                className="modal-title"
                style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}
              >
                <Bell size={18} />
                Alerts &amp; Notifications ({alerts.length})
              </h3>
              <button
                className="btn btn-ghost btn-sm"
                onClick={() => setBellOpen(false)}
                aria-label="Close"
              >
                <X size={18} />
              </button>
            </div>
            <div className="modal-body">
              <AlertsPanel
                alerts={alerts}
                compact
                onRefresh={() => {
                  loadAlerts();
                  window.dispatchEvent(new Event("investtrack:alerts-updated"));
                }}
              />
            </div>
          </div>
        </div>
      )}

      {moreOpen && (
        <div className="modal-backdrop" onClick={() => setMoreOpen(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">More</h3>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setMoreOpen(false)}
                aria-label="Close"
              >
                <X size={18} />
              </button>
            </div>
            <div className="modal-body" style={{ display: "grid", gap: "0.35rem" }}>
              <button
                type="button"
                className="profile-dropdown-item"
                style={{ minHeight: 44 }}
                onClick={() => {
                  setMoreOpen(false);
                  navigate("/family");
                }}
              >
                <Users size={17} /> Family Overview
              </button>
              <button
                type="button"
                className="profile-dropdown-item"
                style={{ minHeight: 44 }}
                onClick={() => {
                  setMoreOpen(false);
                  navigate("/profiles");
                }}
              >
                <User size={17} /> Manage Profiles
              </button>
              <button
                type="button"
                className="profile-dropdown-item"
                style={{ minHeight: 44 }}
                onClick={() => {
                  setMoreOpen(false);
                  navigate("/settings");
                }}
              >
                <SettingsIcon size={17} /> Settings &amp; Saved Data
              </button>
              <button
                type="button"
                className="profile-dropdown-item"
                style={{ minHeight: 44 }}
                onClick={() => {
                  toggleTheme();
                  setMoreOpen(false);
                }}
              >
                {theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}
                {theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode"}
              </button>
              <div style={{ borderTop: "1px solid var(--border)", margin: "0.25rem 0" }} />
              <button
                type="button"
                className="profile-dropdown-item"
                style={{ minHeight: 44 }}
                onClick={() => {
                  setMoreOpen(false);
                  onLock?.();
                }}
              >
                <Lock size={17} /> Lock for now
              </button>
              <button
                type="button"
                className="profile-dropdown-item text-loss"
                style={{ minHeight: 44 }}
                onClick={() => {
                  setMoreOpen(false);
                  onLogout?.();
                }}
              >
                <LogOut size={17} /> Log out
              </button>
            </div>
          </div>
        </div>
      )}

      <nav className="mobile-bottom-nav" aria-label="Mobile navigation">
        <NavLink
          to="/"
          end
          className={({ isActive }) => `mobile-tab-item ${isActive ? "active" : ""}`}
        >
          <LayoutDashboard size={18} />
          <span>Home</span>
        </NavLink>
        <NavLink
          to="/investments"
          className={({ isActive }) => `mobile-tab-item ${isActive ? "active" : ""}`}
        >
          <PieChart size={18} />
          <span>Assets</span>
        </NavLink>
        <NavLink
          to="/transactions"
          className={({ isActive }) => `mobile-tab-item ${isActive ? "active" : ""}`}
        >
          <ArrowLeftRight size={18} />
          <span>Ledger</span>
        </NavLink>
        <NavLink
          to="/smart-import"
          className={({ isActive }) => `mobile-tab-item ${isActive ? "active" : ""}`}
        >
          <Sparkles size={18} />
          <span>Import</span>
        </NavLink>
        <button
          type="button"
          className={`mobile-tab-item ${moreOpen ? "active" : ""}`}
          onClick={() => setMoreOpen((o) => !o)}
        >
          <Menu size={18} />
          <span>More</span>
        </button>
      </nav>
    </div>
  );
}
