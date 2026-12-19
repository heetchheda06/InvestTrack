import { useEffect, useState } from "react";
import {
  Activity,
  Download,
  Laptop,
  LogOut,
  Trash2,
} from "lucide-react";
import { api } from "../api/client";
import { formatApiError } from "../utils/apiError";
import { PasswordInput } from "./AuthWidgets";
import { useToast } from "./ToastContext";

export default function SecurityCenter({ mode = "all" }) {
  const { showToast } = useToast();

  // Sessions & Activity
  const [sessions, setSessions] = useState([]);
  const [activity, setActivity] = useState([]);
  const [privacy, setPrivacy] = useState(null);
  const [testEmailBusy, setTestEmailBusy] = useState(false);

  // Account deletion
  const [delOpen, setDelOpen] = useState(false);
  const [delPw, setDelPw] = useState("");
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
      {showSecurity && (
        <div className="grid-2">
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
