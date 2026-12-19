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

export default function SecurityCenter({ user, onUserUpdated, mode = "all" }) {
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
      showToast("Extra security code turned on!", "success");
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
      showToast("Extra security code turned off.", "success");
      loadSecurityData();
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setTotpBusy(false);
    }
  };

  const handleRevokeSession = async (device) => {
    const label = device.label || device.device_info || "this device";
    const msg = device.is_current
      ? `Sign out of ${label} (this device)? You will need to sign in again.`
      : `Sign out of ${label}?`;
    if (!window.confirm(msg)) return;
    try {
      await api.revokeSession(device.id);
      showToast("Device signed out.", "success");
      if (device.is_current) {
        window.dispatchEvent(new Event("investtrack:session-expired"));
      } else {
        loadSecurityData();
      }
    } catch (err) {
      showToast(formatApiError(err), "error");
    }
  };

  const handleRevokeAll = async (keepCurrent) => {
    const msg = keepCurrent
      ? "Sign out all other devices? This device will stay signed in."
      : "Sign out everywhere, including this device? You will need to sign in again.";
    if (!window.confirm(msg)) return;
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

  const showSecurity = mode === "all" || mode === "security";
  const showAbout = mode === "all" || mode === "about";
  const showDanger = mode === "all" || mode === "profile_danger";

  return (
    <div style={{ display: "grid", gap: "1.25rem", marginTop: mode === "all" ? "1.25rem" : 0 }}>
      {showSecurity && !user?.totp_enabled && (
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
              <div style={{ fontWeight: 600 }}>Protect your portfolio with an extra security code</div>
              <div className="text-muted" style={{ fontSize: "0.84rem" }}>
                Use Google Authenticator, Authy, or Microsoft Authenticator for an extra layer of safety when signing in.
              </div>
            </div>
          </div>
          {!setupData && (
            <button type="button" className="btn btn-primary btn-sm" onClick={handleStart2fa} disabled={totpBusy}>
              Turn on
            </button>
          )}
        </div>
      )}

      {showSecurity && (
        <div className="grid-2">
          {/* Two-Factor Authentication */}
        <div className="card">
          <div className="card-title">
            <span>Extra security code from your phone app</span>
            <ShieldCheck size={16} className="text-muted" />
          </div>
          {user?.totp_enabled ? (
            <form onSubmit={handleDisable2fa} className="auth-form">
              <div className="badge badge-gain" style={{ alignSelf: "flex-start" }}>
                Turned on
              </div>
              <p className="text-muted" style={{ fontSize: "0.84rem" }}>
                Your account asks for a 6-digit phone app code after your password.
              </p>
              <div className="form-group">
                <label className="form-label">Confirm Password to Turn Off</label>
                <PasswordInput value={disablePw} onChange={setDisablePw} placeholder="Account password" />
              </div>
              <div className="form-group">
                <label className="form-label">Current 6-digit code or backup code</label>
                <input
                  className="input"
                  value={disableCode}
                  onChange={(e) => setDisableCode(e.target.value)}
                  placeholder="123456"
                  required
                />
              </div>
              <button type="submit" className="btn btn-danger btn-sm" disabled={totpBusy}>
                {totpBusy ? "Turning off..." : "Turn off"}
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
                  alt="Phone app setup QR code"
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
                      showToast("Setup key copied.", "success");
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
                  Verify &amp; Turn On
                </button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSetupData(null)}>
                  Cancel
                </button>
              </div>
            </form>
          ) : (
            <div>
              <p className="text-muted" style={{ fontSize: "0.86rem", marginBottom: "0.9rem" }}>
                Protect your account with a 6-digit code from your phone app and 8 one-time backup codes.
              </p>
              <button type="button" className="btn btn-primary btn-sm" onClick={handleStart2fa} disabled={totpBusy}>
                Set up phone app
              </button>
            </div>
          )}

          {backupCodes.length > 0 && (
            <div style={{ marginTop: "1rem", padding: "0.85rem", borderRadius: 12, background: "rgba(16,185,129,0.08)" }}>
              <div style={{ fontWeight: 600, fontSize: "0.88rem", marginBottom: "0.4rem" }}>
                Save these 8 one-time backup codes now:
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

        {/* Where you're signed in */}
        <div className="card">
          <div className="card-title">
            <span>Where you&apos;re signed in</span>
            <Laptop size={16} className="text-muted" />
          </div>
          <div style={{ display: "grid", gap: "0.65rem", marginBottom: "0.9rem" }}>
            {sessions.length === 0 ? (
              <p className="text-muted" style={{ fontSize: "0.85rem" }}>No active devices found.</p>
            ) : (
              sessions.map((s) => (
                <div
                  key={s.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.75rem",
                    padding: "0.65rem 0.8rem",
                    borderRadius: 10,
                    background: "var(--surface-2, rgba(255,255,255,0.04))",
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600, fontSize: "0.86rem", display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                      <span>{s.label || s.device_info}</span>
                      {s.is_current && <span className="badge badge-gain">This device</span>}
                    </div>
                    <div className="text-muted" style={{ fontSize: "0.78rem", marginTop: "0.15rem" }}>
                      Last login: {s.last_login_ist || "—"}
                      {s.approx_location ? ` · ${s.approx_location}` : ""}
                    </div>
                    {s.first_seen_ist && (
                      <div className="text-muted" style={{ fontSize: "0.72rem", marginTop: "0.1rem", opacity: 0.8 }}>
                        First seen: {s.first_seen_ist}
                      </div>
                    )}
                  </div>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => handleRevokeSession(s)}
                    title="Sign out this device"
                    style={{ flexShrink: 0, display: "inline-flex", alignItems: "center", gap: "0.35rem" }}
                  >
                    <LogOut size={14} />
                    <span>Sign out</span>
                  </button>
                </div>
              ))
            )}
          </div>
          {sessions.length <= 1 && (
            <p className="text-muted" style={{ fontSize: "0.8rem", marginBottom: "0.75rem" }}>
              This is the only device signed in.
            </p>
          )}
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
            {sessions.filter((s) => !s.is_current).length > 0 && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleRevokeAll(true)}>
                Sign out other devices
              </button>
            )}
            <button type="button" className="btn btn-danger btn-sm" onClick={() => handleRevokeAll(false)}>
              Sign out everywhere
            </button>
          </div>
          <p className="text-muted" style={{ fontSize: "0.76rem", margin: 0 }}>
            A different browser, private window, or cleared cookies will show up as a new device.
          </p>
        </div>
      </div>
      )}

      {(showSecurity || showAbout || showDanger) && (
      <div className={showSecurity && (showAbout || showDanger) ? "grid-2" : undefined}>
        {/* Recent account activity */}
        {showSecurity && (
        <div className="card">
          <div className="card-title">
            <span>Recent account activity</span>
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
              <p className="text-muted" style={{ fontSize: "0.85rem" }}>No recent activity yet.</p>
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
                      {ev.device_info || "App"} {ev.details ? `· ${ev.details}` : ""}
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
        )}

        {/* Privacy & Account Lifecycle */}
        {(showAbout || showDanger) && (
        <div
          className="card"
          style={showDanger && !showAbout ? { borderColor: "rgba(251, 113, 133, 0.35)" } : undefined}
        >
          <div className="card-title">
            <span>{showAbout ? "Privacy & Your Data" : "Danger Zone"}</span>
            <Trash2 size={16} className={showDanger && !showAbout ? "text-loss" : "text-muted"} />
          </div>
          {showAbout && privacy && (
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
            {showAbout && (
              <a href={api.exportAllDataUrl()} className="btn btn-secondary btn-sm">
                <Download size={14} /> Download all my data
              </a>
            )}
            {showDanger && (
              <button type="button" className="btn btn-danger btn-sm" onClick={() => setDelOpen((v) => !v)}>
                <Trash2 size={14} /> Delete My Account
              </button>
            )}
          </div>
          {showDanger && delOpen && (
            <form onSubmit={handleDeleteAccount} className="auth-form" style={{ marginTop: "0.5rem" }}>
              <p className="text-muted" style={{ fontSize: "0.82rem" }}>
                Your account and all records will be permanently removed after a 7-day grace period.
              </p>
              <div className="form-group">
                <label className="form-label">Confirm Password</label>
                <PasswordInput value={delPw} onChange={setDelPw} placeholder="Your account password" />
              </div>
              {user?.totp_enabled && (
                <div className="form-group">
                  <label className="form-label">Extra Security Code</label>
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
        )}
      </div>
      )}
    </div>
  );
}
