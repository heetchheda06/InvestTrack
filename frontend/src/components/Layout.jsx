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
  Moon,
  PieChart,
  Settings as SettingsIcon,
  Sparkles,
  Sun,
  TrendingUp,
  User,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { useScene } from "../context/SceneContext";
import AlertsPanel from "./AlertsPanel";

export default function Layout({ children, user, onLock, onLogout }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { theme, toggleTheme } = useScene();
  const [alerts, setAlerts] = useState([]);
  const [bellOpen, setBellOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const profileRef = useRef(null);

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
  }, [location.pathname, loadAlerts]);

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
            to="/settings"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
          >
            <SettingsIcon size={16} />
            Settings
          </NavLink>
        </nav>

        <div className="topbar-actions">
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => navigate("/settings")}
            title="Encrypted Backup & Restore"
            aria-label="Encrypted Backup & Restore"
          >
            <HardDriveDownload size={16} />
          </button>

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
                  <Lock size={15} /> Lock app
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
                  <LogOut size={15} /> Log out
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <main className="main-content">{children}</main>

      {bellOpen && (
        <div className="modal-backdrop" onClick={() => setBellOpen(false)}>
          <div
            className="modal"
            style={{ maxWidth: 680 }}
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
      )}
    </div>
  );
}
