import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, Download, Lock, X } from "lucide-react";
import { api } from "../api/client";
import { useProfiles } from "../context/ProfileContext";
import { ASSET_TYPES } from "../utils/format";
import { PasswordInput } from "./AuthWidgets";
import { useToast } from "./ToastContext";

export default function ExportAllModal({ open, onClose }) {
  const { showToast } = useToast();
  const { profiles, activeProfile } = useProfiles();

  const [format, setFormat] = useState("xlsx");
  const [scope, setScope] = useState("profile");
  const [category, setCategory] = useState("all");
  const [includeInvestments, setIncludeInvestments] = useState(true);
  const [includeTransactions, setIncludeTransactions] = useState(true);
  const [includeAlerts, setIncludeAlerts] = useState(true);
  const [includeSummary, setIncludeSummary] = useState(true);
  const [includeClosed, setIncludeClosed] = useState(true);
  const [maskNumbers, setMaskNumbers] = useState(true);
  const [protectWithPassword, setProtectWithPassword] = useState(false);
  const [filePassword, setFilePassword] = useState("");
  const [accountPassword, setAccountPassword] = useState("");
  const [profilePin, setProfilePin] = useState("");
  const [loading, setLoading] = useState(false);
  const [slowNotice, setSlowNotice] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setError("");
    setAccountPassword("");
    setProfilePin("");
    setFilePassword("");
    setProtectWithPassword(false);
    setSlowNotice(false);
  }, [open]);

  if (!open) return null;

  const lockedCount = (profiles || []).filter((p) => p.is_locked).length;
  const canPasswordProtect = format === "xlsx" || format === "csv";

  const handleDownload = async (e) => {
    e.preventDefault();
    setError("");
    if (!accountPassword) {
      setError("Please enter your password to confirm.");
      return;
    }
    if (canPasswordProtect && protectWithPassword && filePassword.trim().length < 4) {
      setError("Please choose a file password with at least 4 characters.");
      return;
    }

    setLoading(true);
    setSlowNotice(false);
    const slowTimer = setTimeout(() => setSlowNotice(true), 2000);
    try {
      const res = await api.downloadAllInvestments({
        format,
        scope,
        category,
        include_investments: includeInvestments,
        include_transactions: includeTransactions,
        include_alerts: includeAlerts,
        include_summary: includeSummary,
        include_closed: includeClosed,
        mask_numbers: maskNumbers,
        account_password: accountPassword,
        profile_pin: profilePin || null,
        file_password:
          canPasswordProtect && protectWithPassword ? filePassword.trim() : null,
      });
      if (res?.skippedLocked) {
        showToast(
          `Downloaded ${res.filename}. Skipped locked member(s): ${res.skippedLocked}`,
          "info"
        );
      } else {
        showToast(`Downloaded ${res.filename}`);
      }
      onClose();
    } catch (err) {
      setError(err?.message || "We couldn't prepare your file. Please try again.");
    } finally {
      clearTimeout(slowTimer);
      setLoading(false);
      setSlowNotice(false);
    }
  };

  return createPortal(
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h3 className="modal-title">Download all my data</h3>
            <p className="text-muted" style={{ fontSize: "0.8rem", marginTop: 2 }}>
              Includes every investment, transaction, and detail you&apos;ve added.
            </p>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleDownload} className="modal-form">
          <div className="modal-body">
            {error && (
              <div className="alert-banner alert-error" role="alert">
                {error}
              </div>
            )}

            <div className="form-grid">
              <div className="form-group full">
                <label className="form-label">File format</label>
                <div className="segmented-control" role="radiogroup" aria-label="Export format">
                  {[
                    { value: "xlsx", label: "Excel (.xlsx, recommended)" },
                    { value: "csv", label: "CSV (.zip)" },
                    { value: "pdf", label: "PDF summary" },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      className={`segmented-btn ${format === opt.value ? "active" : ""}`}
                      onClick={() => setFormat(opt.value)}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {profiles.length > 1 && (
                <div className="form-group">
                  <label className="form-label" htmlFor="export-scope">Who</label>
                  <select
                    id="export-scope"
                    className="select"
                    value={scope}
                    onChange={(e) => setScope(e.target.value)}
                  >
                    <option value="profile">
                      Active family member ({activeProfile?.name || "Self"})
                    </option>
                    <option value="family">Everyone in my family</option>
                  </select>
                  {scope === "family" && lockedCount > 0 && (
                    <span className="text-muted" style={{ fontSize: "0.76rem", marginTop: 4 }}>
                      {lockedCount} locked family member(s) will be skipped unless unlocked first.
                    </span>
                  )}
                </div>
              )}

              <div className="form-group">
                <label className="form-label" htmlFor="export-category">What</label>
                <select
                  id="export-category"
                  className="select"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                >
                  <option value="all">All investments</option>
                  {ASSET_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="export-status">Status</label>
                <select
                  id="export-status"
                  className="select"
                  value={includeClosed ? "all" : "active"}
                  onChange={(e) => setIncludeClosed(e.target.value === "all")}
                >
                  <option value="all">Include closed, sold, and matured</option>
                  <option value="active">Active only</option>
                </select>
              </div>

              <div className="form-group full">
                <label className="form-label">Include</label>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "1rem", fontSize: "0.88rem" }}>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={includeInvestments}
                      onChange={(e) => setIncludeInvestments(e.target.checked)}
                    />
                    Investments
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={includeTransactions}
                      onChange={(e) => setIncludeTransactions(e.target.checked)}
                    />
                    Transactions
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={includeAlerts}
                      onChange={(e) => setIncludeAlerts(e.target.checked)}
                    />
                    Alerts &amp; reminders
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={includeSummary}
                      onChange={(e) => setIncludeSummary(e.target.checked)}
                    />
                    Summary
                  </label>
                </div>
              </div>

              <div className="form-group full">
                <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: "0.88rem" }}>
                  <input
                    type="checkbox"
                    checked={maskNumbers}
                    onChange={(e) => setMaskNumbers(e.target.checked)}
                  />
                  Mask policy, folio, and FD numbers (e.g. XXXX3739)
                </label>
              </div>

              {canPasswordProtect && (
                <div className="form-group full">
                  <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: "0.88rem" }}>
                    <input
                      type="checkbox"
                      checked={protectWithPassword}
                      onChange={(e) => setProtectWithPassword(e.target.checked)}
                    />
                    <Lock size={14} /> Protect with a password
                  </label>
                  {protectWithPassword && (
                    <div style={{ marginTop: "0.5rem" }}>
                      <PasswordInput
                        value={filePassword}
                        onChange={setFilePassword}
                        placeholder="Choose a password for this file (not stored)"
                        autoComplete="new-password"
                      />
                    </div>
                  )}
                </div>
              )}

              {(!canPasswordProtect || !protectWithPassword) && (
                <div
                  className="form-group full"
                  style={{
                    padding: "0.65rem 0.85rem",
                    borderRadius: "var(--radius-sm)",
                    background: "rgba(245, 158, 11, 0.12)",
                    border: "1px solid rgba(245, 158, 11, 0.35)",
                    display: "flex",
                    alignItems: "center",
                    gap: "0.5rem",
                    fontSize: "0.82rem",
                  }}
                >
                  <AlertTriangle size={15} style={{ color: "var(--warn)", flexShrink: 0 }} />
                  <span>This file isn&apos;t protected. Keep it somewhere safe.</span>
                </div>
              )}

              <div className="form-group full">
                <label className="form-label">Confirm your InvestTrack password *</label>
                <PasswordInput
                  value={accountPassword}
                  onChange={setAccountPassword}
                  placeholder="Enter your password to download"
                  autoComplete="current-password"
                />
              </div>

              {activeProfile?.is_locked && scope === "profile" && (
                <div className="form-group full">
                  <label className="form-label">Family member PIN *</label>
                  <input
                    className="input"
                    type="password"
                    inputMode="numeric"
                    maxLength={6}
                    value={profilePin}
                    onChange={(e) => setProfilePin(e.target.value.replace(/\D/g, "").slice(0, 6))}
                    placeholder="Enter member PIN"
                  />
                </div>
              )}
            </div>
          </div>

          <div className="modal-footer">
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={loading}>
              <Download size={15} />{" "}
              {loading ? (slowNotice ? "Preparing your file..." : "Downloading...") : "Download"}
            </button>
          </div>
        </form>
      </div>
    </div>,
    document.body
  );
}
