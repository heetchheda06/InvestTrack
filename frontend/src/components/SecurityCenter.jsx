import { useEffect, useState } from "react";
import {
  Activity,
  Copy,
  Download,
  Laptop,
  LogOut,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { api } from "../api/client";
import { formatApiError } from "../utils/apiError";
import { PasswordInput } from "./AuthWidgets";
import { useToast } from "./ToastContext";

export default function SecurityCenter({ user, onUserUpdated }) {
  const { showToast } = useToast();

  // 2FA state
  const [setupData, setSetupData] = useState(null);
  const [totpVerifyCode, setTotpVerifyCode] = useState("");
  const [backupCodes, setBackupCodes] = useState([]);
  const [disablePw, setDisablePw] = useState("");
  const [disableCode, setDisableCode] = useState("");
  const [totpBusy, setTotpBusy] = useState(false);

  // Sessions & Activity
  const [sessions, setSessions] = useState([]);
  const [activity, setActivity] = useState([]);
  const [privacy, setPrivacy] = useState(null);
  const [testEmailBusy, setTestEmailBusy] = useState(false);

  // Account deletion
  const [delOpen, setDelOpen] = useState(false);
  const [delPw, setDelPw] = useState("");
  const [delTotp, setDelTotp] = useState("");
  const [delBusy, setDelBusy] = useState(false);

  const loadSecurityData = async () => {
    try {
      const [sessList, actList, privInfo] = await Promise.all([
        api.getSessions().catch(() => []),
        api.getSecurityActivity().catch(() => []),
        api.getPrivacyInfo().catch(() => null),
      ]);
      setSessions(Array.isArray(sessList) ? sessList : []);
      setActivity(Array.isArray(actList) ? actList : []);
      setPrivacy(privInfo);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadSecurityData();
  }, []);

  const handleStart2fa = async () => {
    setTotpBusy(true);
    try {
      const res = await api.setup2fa();
      setSetupData(res);
      setBackupCodes([]);
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setTotpBusy(false);
    }
  };

  const handleEnable2fa = async (e) => {
    e.preventDefault();
    setTotpBusy(true);
    try {
      const res = await api.enable2fa({ code: totpVerifyCode });
      setBackupCodes(res.backup_codes || []);
      setSetupData(null);
      setTotpVerifyCode("");
      onUserUpdated?.(res.user);
      showToast("Two-factor authentication enabled!", "success");
      loadSecurityData();
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setTotpBusy(false);
    }
  };

  const handleDisable2fa = async (e) => {
    e.preventDefault();
    setTotpBusy(true);
    try {
      const res = await api.disable2fa({ password: disablePw, code: disableCode });
      setDisablePw("");
      setDisableCode("");
      onUserUpdated?.(res.user);
      showToast("Two-factor authentication disabled.", "success");
      loadSecurityData();
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setTotpBusy(false);
    }
  };

  const handleRevokeSession = async (sid) => {
    try {
      await api.revokeSession(sid);
      showToast("Device signed out.", "success");
      loadSecurityData();
    } catch (err) {
      showToast(formatApiError(err), "error");
    }
  };

  const handleRevokeAll = async (keepCurrent) => {
    try {
      await api.revokeAllSessions(keepCurrent);
      showToast(keepCurrent ? "Signed out all other devices." : "Signed out everywhere.", "success");
      if (!keepCurrent) {
        window.dispatchEvent(new Event("investtrack:session-expired"));
      } else {
        loadSecurityData();
      }
    } catch (err) {
      showToast(formatApiError(err), "error");
    }
  };

  const handleSendTestEmail = async () => {
    setTestEmailBusy(true);
    try {
      const res = await api.sendTestEmail();
      showToast(res.message, res.sent ? "success" : "info");
      loadSecurityData();
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setTestEmailBusy(false);
    }
  };

  const handleDeleteAccount = async (e) => {
    e.preventDefault();
    setDelBusy(true);
    try {
      const res = await api.scheduleAccountDeletion({
        password: delPw,
        totp_code: user?.totp_enabled ? delTotp : undefined,
      });
      showToast(res.message, "success");
      window.dispatchEvent(new Event("investtrack:session-expired"));
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setDelBusy(false);
    }
  };

  return (
    <div style={{ display: "grid", gap: "1.25rem", marginTop: "1.25rem" }}>
      {!user?.totp_enabled && (
        <div
          className="card"
          style={{
            borderLeft: "4px solid var(--amber, #f59e0b)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "1rem",
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
            <ShieldAlert size={20} style={{ color: "var(--amber, #f59e0b)", flexShrink: 0 }} />
            <div>
              <div style={{ fontWeight: 600 }}>Protect your portfolio with 2FA</div>
              <div className="text-muted" style={{ fontSize: "0.84rem" }}>
                Add an authenticator app (Google Authenticator, Authy, Microsoft Authenticator) for extra sign-in protection.
              </div>
            </div>
          </div>
          {!setupData && (
            <button type="button" className="btn btn-primary btn-sm" onClick={handleStart2fa} disabled={totpBusy}>
              Enable 2FA
            </button>
          )}
        </div>
      )}

      <div className="grid-2">
        {/* Two-Factor Authentication */}
        <div className="card">
          <div className="card-title">
            <span>Two-Factor Authentication (TOTP)</span>
            <ShieldCheck size={16} className="text-muted" />
          </div>
          {user?.totp_enabled ? (
            <form onSubmit={handleDisable2fa} className="auth-form">
              <div className="badge badge-gain" style={{ alignSelf: "flex-start" }}>
                2FA Enabled
              </div>
              <p className="text-muted" style={{ fontSize: "0.84rem" }}>
                Your account requires an authenticator code after Step 3 password verification.
              </p>
              <div className="form-group">
                <label className="form-label">Confirm Password to Disable</label>
                <PasswordInput value={disablePw} onChange={setDisablePw} placeholder="Account password" />
              </div>
              <div className="form-group">
                <label className="form-label">Current 6-digit 2FA or Backup Code</label>
                <input
                  className="input"
                  value={disableCode}
                  onChange={(e) => setDisableCode(e.target.value)}
                  placeholder="123456"
                  required
                />
              </div>
              <button type="submit" className="btn btn-danger btn-sm" disabled={totpBusy}>
                {totpBusy ? "Disabling..." : "Disable 2FA"}
              </button>
            </form>
          ) : setupData ? (
            <form onSubmit={handleEnable2fa} className="auth-form">
              <p className="text-muted" style={{ fontSize: "0.84rem" }}>
                Scan this QR code in Google Authenticator, Authy, or Microsoft Authenticator:
              </p>
              <div style={{ display: "flex", justifyContent: "center", padding: "0.5rem 0" }}>
                <img
                  src={setupData.qr_code_data_url}
                  alt="TOTP QR Code"
                  style={{ width: 168, height: 168, borderRadius: 12, background: "#fff", padding: 6 }}
                />
              </div>
              <div className="form-group">
                <label className="form-label">Manual Setup Key</label>
                <div style={{ display: "flex", gap: "0.5rem" }}>
                  <input className="input" readOnly value={setupData.secret} />
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => {
                      navigator.clipboard?.writeText(setupData.secret);
                      showToast("Secret key copied.", "success");
                    }}
                  >
                    <Copy size={14} />
                  </button>
                </div>
              </div>
              <div className="form-group">
                <label className="form-label">Enter 6-digit Code to Verify</label>
                <input
                  className="input"
                  value={totpVerifyCode}
                  onChange={(e) => setTotpVerifyCode(e.target.value)}
                  placeholder="123456"
                  required
                />
              </div>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <button type="submit" className="btn btn-primary btn-sm" disabled={totpBusy}>
                  Verify &amp; Enable 2FA
                </button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSetupData(null)}>
                  Cancel
                </button>
              </div>
            </form>
          ) : (
            <div>
              <p className="text-muted" style={{ fontSize: "0.86rem", marginBottom: "0.9rem" }}>
                Protect your account with time-based one-time passwords (TOTP) and 8 one-time backup codes.
              </p>
              <button type="button" className="btn btn-primary btn-sm" onClick={handleStart2fa} disabled={totpBusy}>
                Set Up Authenticator App
              </button>
            </div>
          )}

          {backupCodes.length > 0 && (
            <div style={{ marginTop: "1rem", padding: "0.85rem", borderRadius: 12, background: "rgba(16,185,129,0.08)" }}>
              <div style={{ fontWeight: 600, fontSize: "0.88rem", marginBottom: "0.4rem" }}>
                Save these 8 one-time 2FA backup codes now:
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.35rem", fontFamily: "monospace", fontSize: "0.84rem" }}>
                {backupCodes.map((c) => (
                  <span key={c}>{c}</span>
                ))}
              </div>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                style={{ marginTop: "0.6rem" }}
                onClick={() => {
                  navigator.clipboard?.writeText(backupCodes.join("\n"));
                  showToast("Backup codes copied.", "success");
                }}
              >
                <Copy size={14} /> Copy Backup Codes
              </button>
            </div>
          )}
        </div>

        {/* Logged-in Devices */}
        <div className="card">
          <div className="card-title">
            <span>Logged-in Devices</span>
            <Laptop size={16} className="text-muted" />
          </div>
          <div style={{ display: "grid", gap: "0.65rem", marginBottom: "0.9rem" }}>
            {sessions.length === 0 ? (
              <p className="text-muted" style={{ fontSize: "0.85rem" }}>No active sessions found.</p>
            ) : (
              sessions.map((s) => (
                <div
                  key={s.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.75rem",
                    padding: "0.6rem 0.75rem",
                    borderRadius: 10,
                    background: "var(--surface-2, rgba(255,255,255,0.04))",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600, fontSize: "0.86rem", display: "flex", alignItems: "center", gap: "0.4rem" }}>
                      {s.device_info}
                      {s.is_current && <span className="badge badge-gain">Current</span>}
                    </div>
                    <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                      IP: {s.ip_masked || "masked"} · Active:{" "}
                      {s.last_active_at ? new Date(s.last_active_at).toLocaleString() : "—"}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => handleRevokeSession(s.id)}
                    title="Log out this device"
                  >
                    <LogOut size={14} />
                  </button>
                </div>
              ))
            )}
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleRevokeAll(true)}>
              Log out other devices
            </button>
            <button type="button" className="btn btn-danger btn-sm" onClick={() => handleRevokeAll(false)}>
              Log out everywhere
            </button>
          </div>
        </div>
      </div>

      <div className="grid-2">
        {/* Security Activity */}
        <div className="card">
          <div className="card-title">
            <span>Security Activity</span>
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={handleSendTestEmail}
                disabled={testEmailBusy}
              >
                {testEmailBusy ? "Sending..." : "Send test email"}
              </button>
              <Activity size={16} className="text-muted" />
            </div>
          </div>
          <div style={{ maxHeight: 260, overflowY: "auto", display: "grid", gap: "0.5rem" }}>
            {activity.length === 0 ? (
              <p className="text-muted" style={{ fontSize: "0.85rem" }}>No security events recorded yet.</p>
            ) : (
              activity.slice(0, 20).map((ev) => (
                <div
                  key={ev.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    gap: "0.5rem",
                    paddingBottom: "0.45rem",
                    borderBottom: "1px solid var(--border-subtle, rgba(255,255,255,0.06))",
                    fontSize: "0.82rem",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>{ev.action.replace(/_/g, " ")}</div>
                    <div className="text-muted" style={{ fontSize: "0.76rem" }}>
                      {ev.device_info || "Server"} {ev.details ? `· ${ev.details}` : ""}
                    </div>
                  </div>
                  <div style={{ textAlign: "right", flexShrink: 0 }}>
                    <span className={`badge ${ev.result === "success" ? "badge-gain" : "badge-loss"}`}>
                      {ev.result || "success"}
                    </span>
                    <div className="text-muted" style={{ fontSize: "0.72rem", marginTop: 2 }}>
                      {ev.created_at ? new Date(ev.created_at).toLocaleDateString() : ""}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Privacy & Account Lifecycle */}
        <div className="card">
          <div className="card-title">
            <span>Privacy &amp; Your Data</span>
            <Trash2 size={16} className="text-muted" />
          </div>
          {privacy && (
            <ul className="text-muted" style={{ fontSize: "0.82rem", paddingLeft: "1.1rem", marginBottom: "0.9rem" }}>
              {privacy.stored_data?.map((line, i) => (
                <li key={`s-${i}`} style={{ marginBottom: 4 }}>{line}</li>
              ))}
              {privacy.ai_processing?.map((line, i) => (
                <li key={`a-${i}`} style={{ marginBottom: 4 }}>{line}</li>
              ))}
            </ul>
          )}
          <div style={{ display: "flex", gap: "0.6rem", flexWrap: "wrap", marginBottom: "0.9rem" }}>
            <a href={api.exportAllDataUrl()} className="btn btn-secondary btn-sm">
              <Download size={14} /> Export All My Data (JSON)
            </a>
            <button type="button" className="btn btn-danger btn-sm" onClick={() => setDelOpen((v) => !v)}>
              <Trash2 size={14} /> Delete My Account
            </button>
          </div>
          {delOpen && (
            <form onSubmit={handleDeleteAccount} className="auth-form" style={{ marginTop: "0.5rem" }}>
              <p className="text-muted" style={{ fontSize: "0.82rem" }}>
                Your account and all data will be scheduled for permanent deletion after a 7-day grace period.
              </p>
              <div className="form-group">
                <label className="form-label">Confirm Password</label>
                <PasswordInput value={delPw} onChange={setDelPw} placeholder="Your account password" />
              </div>
              {user?.totp_enabled && (
                <div className="form-group">
                  <label className="form-label">2FA Code</label>
                  <input
                    className="input"
                    value={delTotp}
                    onChange={(e) => setDelTotp(e.target.value)}
                    placeholder="6-digit code"
                    required
                  />
                </div>
              )}
              <button type="submit" className="btn btn-danger btn-sm" disabled={delBusy}>
                {delBusy ? "Scheduling..." : "Confirm Account Deletion"}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
