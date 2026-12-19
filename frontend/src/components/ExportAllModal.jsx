import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Download, HelpCircle, Lock, X } from "lucide-react";
import { api } from "../api/client";
import { useProfiles } from "../context/ProfileContext";
import { ASSET_TYPES } from "../utils/format";
import { PasswordInput } from "./AuthWidgets";
import { useToast } from "./ToastContext";

export default function ExportAllModal({ open, onClose }) {
  const navigate = useNavigate();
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
  const [accountPassword, setAccountPassword] = useState("");
  const [profilePin, setProfilePin] = useState("");
  const [loading, setLoading] = useState(false);
  const [slowNotice, setSlowNotice] = useState(false);
  const [error, setError] = useState("");
  const [userMeta, setUserMeta] = useState({ loaded: false, hasDob: true, hasUsername: true, hasSecretWord: false });
  const [showFormatHelp, setShowFormatHelp] = useState(false);

  useEffect(() => {
    if (!open) return;
    setError("");
    setAccountPassword("");
    setProfilePin("");
    setSlowNotice(false);
    setShowFormatHelp(false);
    api
      .getAuthMe()
      .then((res) => {
        const u = res?.user;
        setUserMeta({
          loaded: true,
          hasDob: Boolean(u?.has_date_of_birth),
          hasUsername: Boolean(u?.username),
          hasSecretWord: Boolean(u?.has_secret_word),
        });
      })
      .catch(() => {});
  }, [open]);

  if (!open) return null;

  const lockedCount = (profiles || []).filter((p) => p.is_locked).length;
  const missingCreds = userMeta.loaded && (!userMeta.hasDob || !userMeta.hasUsername);

  const handleDownload = async (e) => {
    e.preventDefault();
    setError("");
    if (missingCreds) return;
    if (!accountPassword) {
      setError("Please enter your password or PIN to confirm.");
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
      });
      if (res?.skippedLocked) {
        showToast(
          `Your file is ready. It opens with your username and date of birth password. Skipped locked member(s): ${res.skippedLocked}`,
          "info"
        );
      } else {
        showToast("Your file is ready. It opens with your username and date of birth password.");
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

              {missingCreds ? (
                <div
                  className="form-group full"
                  style={{
                    padding: "0.75rem 0.9rem",
                    borderRadius: "var(--radius-sm)",
                    background: "var(--warn-soft)",
                    border: "1px solid var(--warn)",
                    display: "grid",
                    gap: "0.55rem",
                    fontSize: "0.84rem",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", fontWeight: 600 }}>
                    <AlertTriangle size={15} style={{ color: "var(--warn)", flexShrink: 0 }} />
                    <span>
                      {!userMeta.hasDob
                        ? "Add your date of birth to protect your download."
                        : "Add a username in Profile to protect your download."}
                    </span>
                  </div>
                  <div>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => {
                        onClose();
                        navigate("/settings/profile");
                      }}
                    >
                      {!userMeta.hasDob
                        ? "Add your date of birth to protect your download"
                        : "Go to Profile"}
                    </button>
                  </div>
                </div>
              ) : (
                <div
                  className="form-group full"
                  style={{
                    padding: "0.75rem 0.9rem",
                    borderRadius: "var(--radius-sm)",
                    background: "var(--primary-soft)",
                    border: "1px solid var(--primary)",
                    display: "grid",
                    gap: "0.45rem",
                    fontSize: "0.82rem",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "flex-start", gap: "0.5rem" }}>
                    <Lock size={15} style={{ color: "var(--primary-soft-text, var(--primary))", flexShrink: 0, marginTop: 2 }} />
                    <span>
                      This file is locked with a password: your username followed by your date of birth (DDMMYYYY). Example: <code>heet01012000</code>.
                    </span>
                  </div>
                  {format === "csv" && (
                    <div className="text-muted">
                      Open with 7-Zip or WinRAR on Windows. The built-in Windows extractor can&apos;t open protected zips.
                    </div>
                  )}
                  {format === "xlsx" && (
                    <div className="text-muted">
                      Open it in Microsoft Excel, or in WPS Office or Numbers on a phone.
                    </div>
                  )}
                  <div>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      style={{ padding: "0 0.25rem", minHeight: 28 }}
                      onClick={() => setShowFormatHelp((v) => !v)}
                    >
                      <HelpCircle size={13} /> Forgot the format?
                    </button>
                    {showFormatHelp && (
                      <div className="text-muted" style={{ marginTop: "0.35rem", lineHeight: 1.5 }}>
                        Rule: normalized username (trimmed, lowercase, spaces removed){userMeta.hasSecretWord ? " + your secret word" : ""} + date of birth as DDMMYYYY (zero-padded). Older files keep the password that was active when you downloaded them.
                      </div>
                    )}
                  </div>
                </div>
              )}

              <div className="form-group full">
                <label className="form-label">Confirm your InvestTrack password or PIN *</label>
                <PasswordInput
                  value={accountPassword}
                  onChange={setAccountPassword}
                  placeholder="Enter your password or PIN to download"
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
            <button type="submit" className="btn btn-primary" disabled={loading || missingCreds}>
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
