import { useRef, useState } from "react";
import { Download, EyeOff, KeyRound, Link2, Lock, Shield, Sparkles, Unlink, Upload, Volume2 } from "lucide-react";
import { api } from "../api/client";
import { formatApiError } from "../utils/apiError";
import { PasswordInput } from "../components/AuthWidgets";
import ExportAllModal from "../components/ExportAllModal";
import GoogleButton from "../components/GoogleButton";
import SecurityCenter from "../components/SecurityCenter";
import { useToast } from "../components/ToastContext";
import { usePrivacy } from "../context/PrivacyContext";
import { useProfiles } from "../context/ProfileContext";
import { useScene } from "../context/SceneContext";
import { isFirebaseConfigured, signInWithGoogle } from "../lib/firebase";

export default function Settings({ user, onUserUpdated }) {
  const { showToast } = useToast();
  const { settings: privacySettings, updateSettings: updatePrivacySettings } = usePrivacy();
  const { profiles, activeProfile } = useProfiles();
  const [backupScope, setBackupScope] = useState("profile");
  const [restoreTargetId, setRestoreTargetId] = useState(
    () => (activeProfile?.id ? String(activeProfile.id) : "")
  );
  const [providerBusy, setProviderBusy] = useState(false);
  const {
    reduceEffects,
    setReduceEffects,
    soundEnabled,
    setSoundEnabled,
    qualityTier,
    webglSupported,
  } = useScene();

  // Change password
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [pwSaving, setPwSaving] = useState(false);

  // Change PIN
  const [curPin, setCurPin] = useState("");
  const [newPin, setNewPin] = useState("");
  const [pinSaving, setPinSaving] = useState(false);

  // Encrypted Backup
  const [backupPw, setBackupPw] = useState("");
  const [backupLoading, setBackupLoading] = useState(false);

  // Encrypted Restore
  const [restoreFile, setRestoreFile] = useState(null);
  const [restoreBackupPw, setRestoreBackupPw] = useState("");
  const [restoreAccountPw, setRestoreAccountPw] = useState("");
  const [restoreLoading, setRestoreLoading] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const fileInputRef = useRef(null);

  const handleChangePassword = async (e) => {
    e.preventDefault();
    setPwSaving(true);
    try {
      await api.changePassword({ current_password: curPw, new_password: newPw });
      setCurPw("");
      setNewPw("");
      showToast("Password updated.");
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setPwSaving(false);
    }
  };

  const handleChangePin = async (e) => {
    e.preventDefault();
    setPinSaving(true);
    try {
      await api.changePin({ current_pin: curPin, new_pin: newPin });
      setCurPin("");
      setNewPin("");
      showToast("PIN updated.");
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setPinSaving(false);
    }
  };

  const handleEncryptedBackup = async (e) => {
    e.preventDefault();
    if (backupPw.length < 8) {
      showToast("Please choose a password with at least 8 characters.", "error");
      return;
    }
    setBackupLoading(true);
    try {
      await api.downloadEncryptedBackup(backupPw, backupScope);
      setBackupPw("");
      showToast("Protected copy downloaded.");
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setBackupLoading(false);
    }
  };

  const handleEncryptedRestore = async (e) => {
    e.preventDefault();
    if (!restoreFile) {
      showToast("Please select your saved copy file.", "error");
      return;
    }
    if (
      !window.confirm(
        "Bringing back saved data will replace all current investments and transactions. Continue?"
      )
    ) {
      return;
    }
    setRestoreLoading(true);
    try {
      const res = await api.restoreBackup(
        restoreFile,
        restoreBackupPw,
        restoreAccountPw,
        restoreTargetId || activeProfile?.id || null
      );
      setRestoreFile(null);
      setRestoreBackupPw("");
      setRestoreAccountPw("");
      if (fileInputRef.current) fileInputRef.current.value = "";
      showToast(
        `Brought back ${res.restored_investments} investments and ${res.restored_transactions} transactions.`
      );
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setRestoreLoading(false);
    }
  };

  const handleLinkGoogle = async () => {
    setProviderBusy(true);
    try {
      const idToken = await signInWithGoogle();
      if (!idToken) return;
      const res = await api.linkGoogle(idToken);
      onUserUpdated?.(res.user);
      showToast(res.message);
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setProviderBusy(false);
    }
  };

  const handleUnlinkGoogle = async () => {
    setProviderBusy(true);
    try {
      const res = await api.unlinkGoogle();
      onUserUpdated?.(res.user);
      showToast(res.message);
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setProviderBusy(false);
    }
  };

  return (
    <div className="page-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Security &amp; Settings</h1>
          <p className="page-subtitle">
            Signed in as <strong>{user?.name}</strong> ({user?.email})
          </p>
        </div>
      </div>

      {/* 3D & Audio Preferences */}
      <div className="card" style={{ marginBottom: "1.5rem" }}>
        <div className="card-title">
          <span style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <Sparkles size={16} style={{ color: "var(--highlight)" }} />
            3D Visuals &amp; Audio
          </span>
          <span className="badge badge-neutral" style={{ textTransform: "capitalize" }}>
            Quality: {webglSupported ? qualityTier : "CSS Fallback"}
          </span>
        </div>
        <div className="pref-grid">
          <label className="pref-row">
            <div>
              <div style={{ fontWeight: 600 }}>Simpler look (faster on slow devices)</div>
              <div className="text-muted" style={{ fontSize: "0.82rem" }}>
                Turns off background 3D animations to save battery and speed up older devices.
              </div>
            </div>
            <input
              type="checkbox"
              className="toggle-switch"
              checked={reduceEffects}
              onChange={(e) => {
                setReduceEffects(e.target.checked);
                showToast(e.target.checked ? "Simpler look turned on." : "Full visual effects turned on.");
              }}
            />
          </label>

          <label className="pref-row">
            <div>
              <div style={{ fontWeight: 600, display: "flex", alignItems: "center", gap: "0.4rem" }}>
                <Volume2 size={15} /> Ambient &amp; hover sounds
              </div>
              <div className="text-muted" style={{ fontSize: "0.82rem" }}>
                Subtle chimes when hovering 3D planets or adding investments (off by default).
              </div>
            </div>
            <input
              type="checkbox"
              className="toggle-switch"
              checked={soundEnabled}
              onChange={(e) => {
                setSoundEnabled(e.target.checked);
                showToast(e.target.checked ? "Sound effects enabled." : "Sound effects muted.");
              }}
            />
          </label>
        </div>
      </div>

      {/* Linked Sign-In Providers */}
      <div className="card" style={{ marginBottom: "1.5rem" }}>
        <div className="card-title">
          <span style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <Link2 size={16} style={{ color: "var(--highlight)" }} />
            Linked Sign-In Providers
          </span>
        </div>
        <div className="pref-grid">
          <div className="pref-row" style={{ cursor: "default" }}>
            <div>
              <div style={{ fontWeight: 600 }}>Email &amp; App Password</div>
              <div className="text-muted" style={{ fontSize: "0.82rem" }}>
                {user?.has_app_password
                  ? "Set up (used when signing in and saving copies)"
                  : "Not set"}
              </div>
            </div>
            <span className={`badge ${user?.has_app_password ? "badge-gain" : "badge-warn"}`}>
              {user?.has_app_password ? "Active" : "Missing"}
            </span>
          </div>

          <div className="pref-row" style={{ cursor: "default" }}>
            <div>
              <div style={{ fontWeight: 600 }}>Google Account</div>
              <div className="text-muted" style={{ fontSize: "0.82rem" }}>
                {user?.has_google ? "Linked for Step 1 sign-in & recovery" : "Not linked"}
              </div>
            </div>
            {user?.has_google ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={providerBusy || !user?.has_app_password}
                title={
                  !user?.has_app_password
                    ? "Set an app password before unlinking Google"
                    : "Unlink Google account"
                }
                onClick={handleUnlinkGoogle}
              >
                <Unlink size={14} /> Unlink
              </button>
            ) : (
              <div style={{ minWidth: 180 }}>
                <GoogleButton
                  label="Link Google"
                  loading={providerBusy}
                  disabled={!isFirebaseConfigured()}
                  onClick={handleLinkGoogle}
                />
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: "1.25rem" }}>
        <div className="card-title">
          <span>Privacy</span>
          <EyeOff size={16} className="text-muted" />
        </div>
        <div className="auth-form">
          <div className="form-group">
            <label className="form-label" htmlFor="privacy-auto-hide">
              Hide amounts automatically after
            </label>
            <select
              id="privacy-auto-hide"
              className="select"
              value={String(privacySettings.hide_amounts_auto_seconds ?? 60)}
              onChange={async (e) => {
                try {
                  await updatePrivacySettings({
                    hide_amounts_auto_seconds: Number(e.target.value),
                  });
                  showToast("Privacy setting saved.");
                } catch (err) {
                  showToast(formatApiError(err), "error");
                }
              }}
            >
              <option value="30">30 seconds</option>
              <option value="60">1 minute (default)</option>
              <option value="300">5 minutes</option>
              <option value="0">Never</option>
            </select>
          </div>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "0.75rem",
              cursor: "pointer",
            }}
          >
            <div>
              <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>
                Ask for my PIN before showing amounts
              </div>
              <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                Requires your security PIN whenever you tap the eye button to reveal numbers
              </div>
            </div>
            <input
              type="checkbox"
              checked={Boolean(privacySettings.pin_to_reveal_amounts)}
              onChange={async (e) => {
                try {
                  await updatePrivacySettings({
                    pin_to_reveal_amounts: e.target.checked,
                  });
                  showToast("Privacy setting saved.");
                } catch (err) {
                  showToast(formatApiError(err), "error");
                }
              }}
            />
          </label>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "0.75rem",
              cursor: "pointer",
            }}
          >
            <div>
              <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>
                Also hide percentages
              </div>
              <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                Hides return %, XIRR, and allocation % along with money amounts
              </div>
            </div>
            <input
              type="checkbox"
              checked={Boolean(privacySettings.also_hide_percentages)}
              onChange={async (e) => {
                try {
                  await updatePrivacySettings({
                    also_hide_percentages: e.target.checked,
                  });
                  showToast("Privacy setting saved.");
                } catch (err) {
                  showToast(formatApiError(err), "error");
                }
              }}
            />
          </label>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "0.75rem",
              cursor: "pointer",
            }}
          >
            <div>
              <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>
                Include insurance premiums in Total Invested
              </div>
              <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                Off by default. Insurance policies stay separate from investment returns unless you enter a policy value.
              </div>
            </div>
            <input
              type="checkbox"
              checked={Boolean(privacySettings.include_insurance_in_invested)}
              onChange={async (e) => {
                try {
                  await updatePrivacySettings({
                    include_insurance_in_invested: e.target.checked,
                  });
                  showToast("Portfolio setting saved.");
                } catch (err) {
                  showToast(formatApiError(err), "error");
                }
              }}
            />
          </label>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Change Password</span>
            <Lock size={16} className="text-muted" />
          </div>
          <form onSubmit={handleChangePassword} className="auth-form">
            <div className="form-group">
              <label className="form-label">Current Password</label>
              <PasswordInput value={curPw} onChange={setCurPw} />
            </div>
            <div className="form-group">
              <label className="form-label">New Password</label>
              <PasswordInput
                value={newPw}
                onChange={setNewPw}
                autoComplete="new-password"
                showStrength
              />
            </div>
            <button type="submit" className="btn btn-primary" disabled={pwSaving}>
              {pwSaving ? "Updating..." : "Update Password"}
            </button>
          </form>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Change Security PIN</span>
            <KeyRound size={16} className="text-muted" />
          </div>
          <form onSubmit={handleChangePin} className="auth-form">
            <div className="form-group">
              <label className="form-label">Current PIN (4–6 digits)</label>
              <input
                type="password"
                inputMode="numeric"
                maxLength={6}
                className="input"
                required
                value={curPin}
                onChange={(e) => setCurPin(e.target.value.replace(/\D/g, ""))}
              />
            </div>
            <div className="form-group">
              <label className="form-label">New PIN (4–6 digits)</label>
              <input
                type="password"
                inputMode="numeric"
                maxLength={6}
                className="input"
                required
                value={newPin}
                onChange={(e) => setNewPin(e.target.value.replace(/\D/g, ""))}
              />
            </div>
            <button type="submit" className="btn btn-primary" disabled={pinSaving}>
              {pinSaving ? "Updating..." : "Update PIN"}
            </button>
          </form>
        </div>
      </div>

      {/* Linked Sign-In Providers */}
      <div className="card" style={{ marginBottom: "1.5rem" }}>
        <div className="card-title">
          <span style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <Link2 size={16} style={{ color: "var(--highlight)" }} />
            Linked Sign-In Providers
          </span>
        </div>
        <div className="pref-grid">
          <div className="pref-row" style={{ cursor: "default" }}>
            <div>
              <div style={{ fontWeight: 600 }}>Email &amp; App Password</div>
              <div className="text-muted" style={{ fontSize: "0.82rem" }}>
                {user?.has_app_password
                  ? "Set up (used when signing in and saving copies)"
                  : "Not set"}
              </div>
            </div>
            <span className={`badge ${user?.has_app_password ? "badge-gain" : "badge-warn"}`}>
              {user?.has_app_password ? "Active" : "Missing"}
            </span>
          </div>

          <div className="pref-row" style={{ cursor: "default" }}>
            <div>
              <div style={{ fontWeight: 600 }}>Google Account</div>
              <div className="text-muted" style={{ fontSize: "0.82rem" }}>
                {user?.has_google ? "Linked for Step 1 sign-in & recovery" : "Not linked"}
              </div>
            </div>
            {user?.has_google ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={providerBusy || !user?.has_app_password}
                title={
                  !user?.has_app_password
                    ? "Set an app password before unlinking Google"
                    : "Unlink Google account"
                }
                onClick={handleUnlinkGoogle}
              >
                <Unlink size={14} /> Unlink
              </button>
            ) : (
              <div style={{ minWidth: 180 }}>
                <GoogleButton
                  label="Link Google"
                  loading={providerBusy}
                  disabled={!isFirebaseConfigured()}
                  onClick={handleLinkGoogle}
                />
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: "1.25rem" }}>
        <div className="card-title">
          <span>Privacy</span>
          <EyeOff size={16} className="text-muted" />
        </div>
        <div className="auth-form">
          <div className="form-group">
            <label className="form-label" htmlFor="privacy-auto-hide">
              Hide amounts automatically after
            </label>
            <select
              id="privacy-auto-hide"
              className="select"
              value={String(privacySettings.hide_amounts_auto_seconds ?? 60)}
              onChange={async (e) => {
                try {
                  await updatePrivacySettings({
                    hide_amounts_auto_seconds: Number(e.target.value),
                  });
                  showToast("Privacy setting saved.");
                } catch (err) {
                  showToast(formatApiError(err), "error");
                }
              }}
            >
              <option value="30">30 seconds</option>
              <option value="60">1 minute (default)</option>
              <option value="300">5 minutes</option>
              <option value="0">Never</option>
            </select>
          </div>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "0.75rem",
              cursor: "pointer",
            }}
          >
            <div>
              <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>
                Ask for my PIN before showing amounts
              </div>
              <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                Requires your security PIN whenever you tap the eye button to reveal numbers
              </div>
            </div>
            <input
              type="checkbox"
              checked={Boolean(privacySettings.pin_to_reveal_amounts)}
              onChange={async (e) => {
                try {
                  await updatePrivacySettings({
                    pin_to_reveal_amounts: e.target.checked,
                  });
                  showToast("Privacy setting saved.");
                } catch (err) {
                  showToast(formatApiError(err), "error");
                }
              }}
            />
          </label>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "0.75rem",
              cursor: "pointer",
            }}
          >
            <div>
              <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>
                Also hide percentages
              </div>
              <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                Hides return %, XIRR, and allocation % along with money amounts
              </div>
            </div>
            <input
              type="checkbox"
              checked={Boolean(privacySettings.also_hide_percentages)}
              onChange={async (e) => {
                try {
                  await updatePrivacySettings({
                    also_hide_percentages: e.target.checked,
                  });
                  showToast("Privacy setting saved.");
                } catch (err) {
                  showToast(formatApiError(err), "error");
                }
              }}
            />
          </label>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "0.75rem",
              cursor: "pointer",
            }}
          >
            <div>
              <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>
                Include insurance premiums in Total Invested
              </div>
              <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                Off by default. Insurance policies stay separate from investment returns unless you enter a policy value.
              </div>
            </div>
            <input
              type="checkbox"
              checked={Boolean(privacySettings.include_insurance_in_invested)}
              onChange={async (e) => {
                try {
                  await updatePrivacySettings({
                    include_insurance_in_invested: e.target.checked,
                  });
                  showToast("Portfolio setting saved.");
                } catch (err) {
                  showToast(formatApiError(err), "error");
                }
              }}
            />
          </label>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Save a copy of my data</span>
            <Shield size={16} className="text-muted" />
          </div>
          <p className="text-muted" style={{ fontSize: "0.86rem", marginBottom: "0.9rem" }}>
            Your portfolio records are protected with a password before downloading.
          </p>
          <form onSubmit={handleEncryptedBackup} className="auth-form">
            {profiles.length > 1 && (
              <div className="form-group">
                <label className="form-label">What to save</label>
                <select
                  className="select"
                  value={backupScope}
                  onChange={(e) => setBackupScope(e.target.value)}
                >
                  <option value="profile">
                    Current family member ({activeProfile?.name || "Self"})
                  </option>
                  <option value="family">Whole family (all unlocked members)</option>
                </select>
              </div>
            )}
            <div className="form-group">
              <label className="form-label">Password for this copy (min 8 chars)</label>
              <PasswordInput
                value={backupPw}
                onChange={setBackupPw}
                placeholder="Choose a strong password"
                autoComplete="new-password"
              />
            </div>
            <button type="submit" className="btn btn-primary" disabled={backupLoading}>
              <Download size={15} />{" "}
              {backupLoading ? "Preparing..." : "Download protected copy"}
            </button>
          </form>
          <div style={{ marginTop: "0.85rem", paddingTop: "0.85rem", borderTop: "1px solid var(--border)" }}>
            <button
              type="button"
              className="btn btn-secondary"
              style={{ width: "100%" }}
              onClick={() => setExportOpen(true)}
            >
              <Download size={15} /> Download all my data (Excel, CSV, PDF)
            </button>
            <div className="text-muted" style={{ fontSize: "0.78rem", marginTop: 6 }}>
              Includes every investment, transaction, and detail you&apos;ve added.
            </div>
          </div>
          <ExportAllModal open={exportOpen} onClose={() => setExportOpen(false)} />
        </div>

        <div className="card">
          <div className="card-title">
            <span>Bring back my saved data</span>
            <Upload size={16} className="text-muted" />
          </div>
          <form onSubmit={handleEncryptedRestore} className="auth-form">
            {profiles.length > 1 && (
              <div className="form-group">
                <label className="form-label">Bring back into</label>
                <select
                  className="select"
                  value={restoreTargetId || activeProfile?.id || ""}
                  onChange={(e) => setRestoreTargetId(e.target.value)}
                >
                  {profiles
                    .filter((p) => !p.is_locked)
                    .map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.relationship})
                      </option>
                    ))}
                </select>
              </div>
            )}
            <div className="form-group">
              <label className="form-label">Saved copy file (.enc)</label>
              <input
                ref={fileInputRef}
                type="file"
                accept=".enc"
                className="input"
                onChange={(e) => setRestoreFile(e.target.files?.[0] || null)}
              />
            </div>
            <div className="form-group">
              <label className="form-label">Password used for this copy</label>
              <PasswordInput
                value={restoreBackupPw}
                onChange={setRestoreBackupPw}
                placeholder="Password used when saving this copy"
              />
            </div>
            <div className="form-group">
              <label className="form-label">Confirm your InvestTrack password</label>
              <PasswordInput
                value={restoreAccountPw}
                onChange={setRestoreAccountPw}
                placeholder="Your InvestTrack password"
              />
            </div>
            <button type="submit" className="btn btn-danger" disabled={restoreLoading}>
              <Upload size={15} />{" "}
              {restoreLoading ? "Bringing back data..." : "Verify & bring back data"}
            </button>
          </form>
        </div>
      </div>

      <SecurityCenter user={user} onUserUpdated={onUserUpdated} />
    </div>
  );
}
