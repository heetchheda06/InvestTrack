import { useCallback, useEffect, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  ArrowLeftRight,
  Bell,
  HardDriveDownload,
  LayoutDashboard,
  Lock,
  LogOut,
  Moon,
  PieChart,
  Settings as SettingsIcon,
  Sun,
  TrendingUp,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { useScene } from "../context/SceneContext";
import AlertsPanel from "./AlertsPanel";

export default function Layout({ children, onLock, onLogout }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { theme, toggleTheme } = useScene();
  const [alerts, setAlerts] = useState([]);
  const [bellOpen, setBellOpen] = useState(false);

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
  }, [location.pathname, loadAlerts]);

  useEffect(() => {
    const handler = () => loadAlerts();
    window.addEventListener("investtrack:alerts-updated", handler);
    return () => window.removeEventListener("investtrack:alerts-updated", handler);
  }, [loadAlerts]);

  const hasCritical = alerts.some((a) => a.severity === "critical");
  const hasWarn = alerts.some(
    (a) => a.severity === "high" || a.severity === "medium"
  );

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
            className="btn btn-secondary btn-sm"
            onClick={onLock}
            title="Lock app (require PIN)"
          >
            <Lock size={14} />
            Lock
          </button>
          <button
            className="btn btn-secondary btn-sm"
            onClick={onLogout}
            title="Log out"
          >
            <LogOut size={14} />
            Log out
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
