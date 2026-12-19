import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ArrowLeft,
  Bell,
  ChevronRight,
  Database,
  Download,
  Eye,
  HelpCircle,
  KeyRound,
  Lock,
  Palette,
  Search,
  Shield,
  Upload,
  User,
  Users,
} from "lucide-react";
import { api } from "../api/client";
import { PasswordInput } from "../components/AuthWidgets";
import ExportAllModal from "../components/ExportAllModal";
import SecurityCenter from "../components/SecurityCenter";
import { useToast } from "../components/ToastContext";
import { usePrivacy } from "../context/PrivacyContext";
import { parseProfileAvatar, useProfiles } from "../context/ProfileContext";
import { useScene } from "../context/SceneContext";
import { signInWithGoogle } from "../lib/firebase";
import { formatApiError } from "../utils/apiError";
import { formatDate } from "../utils/format";

const SETTINGS_TABS = [
  {
    id: "profile",
    label: "Profile",
    description: "Name, email, and sign-in methods",
    icon: User,
    keywords: "profile name email username google link delete account",
  },
  {
    id: "family",
    label: "Family members",
    description: "Add, lock, and manage member profiles",
    icon: Users,
    keywords: "family members profiles pin lock",
  },
  {
    id: "security",
    label: "Security",
    description: "Password, PIN, extra security code, and devices",
    icon: Shield,
    keywords: "security password pin 2fa authenticator backup codes devices logout activity",
  },
  {
    id: "privacy",
    label: "Privacy",
    description: "Hide amounts, PIN to reveal, and portfolio totals",
    icon: Eye,
    keywords: "privacy hide amounts eye pin percentages insurance",
  },
  {
    id: "notifications",
    label: "Notifications",
    description: "Reminder schedule, email alerts, and categories",
    icon: Bell,
    keywords: "notifications reminders email alerts days repeat",
  },
  {
    id: "appearance",
    label: "Appearance",
    description: "Theme, simpler look, and text size",
    icon: Palette,
    keywords: "appearance theme dark light simpler look reduce motion text size",
  },
  {
    id: "data",
    label: "Data",
    description: "Download investments, protected backup, and restore",
    icon: Database,
    keywords: "data export excel csv pdf backup restore",
  },
  {
    id: "about",
    label: "About & help",
    description: "App version, tips, and how your data is handled",
    icon: HelpCircle,
    keywords: "about help version privacy data ai",
  },
];

const VALID_TABS = new Set(SETTINGS_TABS.map((t) => t.id));

export default function Settings({ user, onUserUpdated }) {
  const { tab } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const { settings: privacySettings, updateSettings: updatePrivacySettings } = usePrivacy();
  const { profiles, nonDefaultCount, maxExtra } = useProfiles();
  const { theme, toggleTheme, reduceEffects, toggleReduceEffects } = useScene();

  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth < 640 : false
  );
  useEffect(() => {
    const onResize = () => setIsMobile(window.innerWidth < 640);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const activeTab = VALID_TABS.has(tab) ? tab : isMobile ? "" : "profile";
  const [searchQuery, setSearchQuery] = useState("");

  // Sign-in methods & Profile
  const [providerBusy, setProviderBusy] = useState(false);
  const [editingProfile, setEditingProfile] = useState(false);
  const [profName, setProfName] = useState(user?.name || "");
  const [profUsername, setProfUsername] = useState(user?.username || "");
  const [profEmail, setProfEmail] = useState("");
  const [emailRevealed, setEmailRevealed] = useState(false);
  const [profDob, setProfDob] = useState(user?.date_of_birth || "");
  const [useSecretWord, setUseSecretWord] = useState(false);
  const [profSecretWord, setProfSecretWord] = useState("");
  const [profClearSecret, setProfClearSecret] = useState(false);
  const [profConfirmSecret, setProfConfirmSecret] = useState("");
  const [logoutOthers, setLogoutOthers] = useState(false);
  const [usernameStatus, setUsernameStatus] = useState(null);
  const [pendingOtp, setPendingOtp] = useState("");
  const [pendingBusy, setPendingBusy] = useState(false);
  const [profSaving, setProfSaving] = useState(false);

  useEffect(() => {
    setProfName(user?.name || "");
    setProfUsername(user?.username || "");
    setProfDob(user?.date_of_birth || "");
  }, [user]);

  useEffect(() => {
    if (!editingProfile) return;
    const u = profUsername.trim().toLowerCase();
    if (!u || u === (user?.username || "").toLowerCase()) {
      setUsernameStatus(null);
      return;
    }
    const timer = setTimeout(() => {
      api
        .checkUsernameAvailability(u)
        .then((res) => setUsernameStatus(res))
        .catch(() => setUsernameStatus(null));
    }, 250);
    return () => clearTimeout(timer);
  }, [profUsername, editingProfile, user?.username]);

  // Change password
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [pwSaving, setPwSaving] = useState(false);

  // Change PIN
  const [curPin, setCurPin] = useState("");
  const [newPin, setNewPin] = useState("");
  const [pinSaving, setPinSaving] = useState(false);

  // Reminder settings
  const [remSettings, setRemSettings] = useState({
    reminder_start_days: 10,
    reminder_repeat_days: 2,
    reminder_lic_enabled: true,
    reminder_fd_enabled: true,
    reminder_other_enabled: true,
    reminder_sip_enabled: true,
    reminder_email_enabled: false,
    reminder_email_time: "09:00",
  });
  const [remSaving, setRemSaving] = useState(false);

  useEffect(() => {
    api
      .getReminderSettings()
      .then((res) => {
        if (res) setRemSettings((prev) => ({ ...prev, ...res }));
      })
      .catch(() => {});
  }, []);

  // Text size preference
  const [textSize, setTextSize] = useState(() => localStorage.getItem("investtrack_text_size") || "normal");
  useEffect(() => {
    document.documentElement.style.fontSize = textSize === "large" ? "17px" : "";
    localStorage.setItem("investtrack_text_size", textSize);
  }, [textSize]);

  // Data: Backup & Restore
  const [backupScope, setBackupScope] = useState("profile");
  const [backupPw, setBackupPw] = useState("");
  const [backupLoading, setBackupLoading] = useState(false);
  const [restoreFile, setRestoreFile] = useState(null);
  const [restoreBackupPw, setRestoreBackupPw] = useState("");
  const [restoreConfirmPw, setRestoreConfirmPw] = useState("");
  const [restoreLoading, setRestoreLoading] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);

  const filteredTabs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return SETTINGS_TABS;
    return SETTINGS_TABS.filter(
      (t) =>
        t.label.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q) ||
        t.keywords.includes(q)
    );
  }, [searchQuery]);

  const selectTab = (id) => {
    navigate(id ? `/settings/${id}` : "/settings");
  };

  const downloadPwWarning =
    profUsername.trim().toLowerCase() !== (user?.username || "").toLowerCase() ||
    (profDob || "") !== (user?.date_of_birth || "") ||
    (useSecretWord && profSecretWord.trim() !== "") ||
    profClearSecret;

  const emailChangedInForm = emailRevealed && profEmail.trim() !== "";

  const handleRevealEmail = async () => {
    if (!profConfirmSecret) {
      showToast("Enter your password or PIN below first to view or edit your email.", "error");
      return;
    }
    try {
      const payload = /^\d{4,6}$/.test(profConfirmSecret)
        ? { current_pin: profConfirmSecret }
        : { current_password: profConfirmSecret };
      const res = await api.revealProfileEmail(payload);
      setProfEmail(res.email || "");
      setEmailRevealed(true);
      setLogoutOthers(true);
    } catch (err) {
      showToast(formatApiError(err), "error");
    }
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    if (!profConfirmSecret) {
      showToast("Please confirm with your password or PIN before saving.", "error");
      return;
    }
    if (usernameStatus && usernameStatus.available === false) {
      showToast(usernameStatus.message || "Please choose another username.", "error");
      return;
    }
    setProfSaving(true);
    try {
      const payload = {
        name: profName.trim() || undefined,
        username: profUsername.trim() || undefined,
        email: emailRevealed && profEmail.trim() ? profEmail.trim() : undefined,
        date_of_birth: profDob || null,
        secret_word: useSecretWord && profSecretWord.trim() ? profSecretWord.trim() : null,
        clear_secret_word: profClearSecret,
        logout_other_devices: logoutOthers,
      };
      if (/^\d{4,6}$/.test(profConfirmSecret)) {
        payload.current_pin = profConfirmSecret;
      } else {
        payload.current_password = profConfirmSecret;
      }
      const res = await api.updateUserProfile(payload);
      if (res.status === "no_changes") {
        showToast("No changes to save", "info");
      } else {
        onUserUpdated?.(res.user);
        showToast(res.message || "Saved");
        setEditingProfile(false);
        setEmailRevealed(false);
        setProfEmail("");
        setProfSecretWord("");
        setUseSecretWord(false);
        setProfClearSecret(false);
        setProfConfirmSecret("");
        setLogoutOthers(false);
      }
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setProfSaving(false);
    }
  };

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

  const handleSaveReminders = async (e) => {
    e.preventDefault();
    setRemSaving(true);
    try {
      const saved = await api.updateReminderSettings(remSettings);
      setRemSettings(saved);
      showToast("Reminder settings saved.");
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setRemSaving(false);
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

  const handleRestore = async (e) => {
    e.preventDefault();
    if (!restoreFile) {
      showToast("Please choose a saved file to restore.", "error");
      return;
    }
    if (!restoreConfirmPw) {
      showToast("Please enter your InvestTrack password to confirm.", "error");
      return;
    }
    setRestoreLoading(true);
    try {
      const res = await api.restoreBackup(restoreFile, restoreBackupPw, restoreConfirmPw);
      setRestoreFile(null);
      setRestoreBackupPw("");
      setRestoreConfirmPw("");
      showToast(`Restored ${res.investments_restored} investments.`);
    } catch (err) {
      showToast(formatApiError(err), "error");
    } finally {
      setRestoreLoading(false);
    }
  };

  const currentTabMeta = SETTINGS_TABS.find((t) => t.id === activeTab);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Settings</h1>
          <p className="page-subtitle">
            Manage your account, family, privacy, reminders, and data
          </p>
        </div>
        {!isMobile && (
          <div style={{ position: "relative", minWidth: 240 }}>
            <Search
              size={15}
              className="text-muted"
              style={{ position: "absolute", left: 12, top: "50%", transform: "translateY(-50%)", pointerEvents: "none" }}
            />
            <input
              type="search"
              className="input"
              placeholder="Search settings..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{ paddingLeft: "2.15rem", minHeight: 44 }}
              aria-label="Search settings"
            />
          </div>
        )}
      </div>

      <div className="settings-shell">
        {/* Left menu (desktop/tablet) or Section List (phone root) */}
        {(!isMobile || !activeTab) && (
          <nav className="settings-nav" aria-label="Settings sections">
            {filteredTabs.map((item) => {
              const Icon = item.icon;
              const isActive = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => selectTab(item.id)}
                  className={`settings-nav-item ${isActive ? "active" : ""}`}
                  aria-current={isActive ? "page" : undefined}
                >
                  <span className="settings-nav-icon">
                    <Icon size={17} />
                  </span>
                  <span className="settings-nav-text">
                    <span className="settings-nav-label">{item.label}</span>
                    {isMobile && (
                      <span className="settings-nav-desc">{item.description}</span>
                    )}
                  </span>
                  {isMobile && <ChevronRight size={16} className="text-muted" />}
                </button>
              );
            })}
          </nav>
        )}

        {/* Right content panel */}
        {(!isMobile || Boolean(activeTab)) && (
          <div className="settings-content">
            {isMobile && currentTabMeta && (
              <button
                type="button"
                className="btn btn-ghost btn-sm settings-mobile-back"
                onClick={() => selectTab("")}
              >
                <ArrowLeft size={16} /> Back to Settings
              </button>
            )}

            {/* 1. PROFILE */}
            {activeTab === "profile" && (
              <div style={{ display: "grid", gap: "1.25rem" }}>
                <div className="card">
                  <div className="card-title">
                    <span>Your Account</span>
                    {!editingProfile ? (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => {
                          setProfName(user?.name || "");
                          setProfUsername(user?.username || "");
                          setProfDob(user?.date_of_birth || "");
                          setEmailRevealed(false);
                          setProfEmail("");
                          setProfConfirmSecret("");
                          setEditingProfile(true);
                        }}
                      >
                        Edit
                      </button>
                    ) : (
                      <User size={16} className="text-muted" />
                    )}
                  </div>

                  {user?.pending_email && (
                    <div
                      style={{
                        padding: "0.75rem 0.9rem",
                        borderRadius: "var(--radius-sm)",
                        background: "var(--primary-soft)",
                        border: "1px solid var(--primary)",
                        marginBottom: "1rem",
                        display: "grid",
                        gap: "0.55rem",
                      }}
                    >
                      <div style={{ fontSize: "0.84rem", fontWeight: 600 }}>
                        Waiting for confirmation of {user.pending_email}
                      </div>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", alignItems: "center" }}>
                        <input
                          type="text"
                          inputMode="numeric"
                          maxLength={6}
                          className="input"
                          style={{ width: 130, minHeight: 38 }}
                          placeholder="6-digit code"
                          value={pendingOtp}
                          onChange={(e) => setPendingOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                        />
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={pendingBusy || pendingOtp.length !== 6}
                          onClick={async () => {
                            setPendingBusy(true);
                            try {
                              const res = await api.verifyPendingEmail({ code: pendingOtp, logout_other_devices: true });
                              onUserUpdated?.(res.user);
                              setPendingOtp("");
                              showToast("Email updated.");
                            } catch (err) {
                              showToast(formatApiError(err), "error");
                            } finally {
                              setPendingBusy(false);
                            }
                          }}
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={pendingBusy}
                          onClick={async () => {
                            setPendingBusy(true);
                            try {
                              await api.resendPendingEmailCode();
                              showToast("Verification code resent.");
                            } catch (err) {
                              showToast(formatApiError(err), "error");
                            } finally {
                              setPendingBusy(false);
                            }
                          }}
                        >
                          Resend
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          disabled={pendingBusy}
                          onClick={async () => {
                            setPendingBusy(true);
                            try {
                              const res = await api.cancelPendingEmailChange();
                              onUserUpdated?.(res.user);
                              setPendingOtp("");
                              showToast("Email change cancelled.");
                            } catch (err) {
                              showToast(formatApiError(err), "error");
                            } finally {
                              setPendingBusy(false);
                            }
                          }}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  )}

                  {!editingProfile ? (
                    <div style={{ display: "grid", gap: "0.85rem" }}>
                      <div className="form-grid">
                        <div>
                          <div className="kpi-label">Name</div>
                          <div style={{ fontWeight: 600, marginTop: 4 }}>{user?.name || "—"}</div>
                        </div>
                        <div>
                          <div className="kpi-label">Username</div>
                          <div style={{ fontWeight: 600, marginTop: 4 }}>{user?.username || "—"}</div>
                        </div>
                        <div>
                          <div className="kpi-label">Email</div>
                          <div style={{ fontWeight: 600, marginTop: 4 }}>{user?.email || "—"}</div>
                        </div>
                        <div>
                          <div className="kpi-label">Date of birth</div>
                          <div style={{ fontWeight: 600, marginTop: 4 }}>
                            {user?.date_of_birth ? formatDate(user.date_of_birth) : "Not set"}
                          </div>
                        </div>
                      </div>
                      {user?.profile_last_changed_at && (
                        <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                          Last changed on {formatDate(user.profile_last_changed_at.slice(0, 10))}
                        </div>
                      )}
                    </div>
                  ) : (
                    <form
                      onSubmit={handleSaveProfile}
                      onKeyDown={(e) => {
                        if (e.key === "Escape") {
                          setEditingProfile(false);
                          setEmailRevealed(false);
                          setProfConfirmSecret("");
                        }
                      }}
                      className="auth-form"
                    >
                      <div className="form-grid">
                        <div className="form-group">
                          <label className="form-label" htmlFor="prof-name">Name</label>
                          <input
                            id="prof-name"
                            className="input"
                            minLength={2}
                            maxLength={60}
                            value={profName}
                            onChange={(e) => setProfName(e.target.value)}
                            required
                          />
                        </div>
                        <div className="form-group">
                          <label className="form-label" htmlFor="prof-username">Username</label>
                          <input
                            id="prof-username"
                            className="input"
                            minLength={4}
                            maxLength={30}
                            value={profUsername}
                            onChange={(e) => setProfUsername(e.target.value)}
                            required
                          />
                          {usernameStatus && (
                            <span
                              style={{
                                fontSize: "0.76rem",
                                color: usernameStatus.available ? "var(--gain)" : "var(--loss)",
                              }}
                            >
                              {usernameStatus.message}
                            </span>
                          )}
                        </div>
                        <div className="form-group">
                          <label className="form-label" htmlFor="prof-email">Email</label>
                          {emailRevealed ? (
                            <input
                              id="prof-email"
                              type="email"
                              className="input"
                              value={profEmail}
                              onChange={(e) => setProfEmail(e.target.value)}
                            />
                          ) : (
                            <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                              <input
                                id="prof-email"
                                className="input"
                                value={user?.email || ""}
                                disabled
                              />
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                style={{ flexShrink: 0 }}
                                onClick={handleRevealEmail}
                              >
                                Reveal / Change
                              </button>
                            </div>
                          )}
                          {user?.has_google && (
                            <span className="text-muted" style={{ fontSize: "0.75rem" }}>
                              Linked to Google. Changing your contact email updates alerts and codes without breaking Google sign-in.
                            </span>
                          )}
                          {emailChangedInForm && (
                            <span className="text-muted" style={{ fontSize: "0.75rem" }}>
                              We&apos;ll send a code to your new email to confirm it.
                            </span>
                          )}
                        </div>
                        <div className="form-group">
                          <label className="form-label" htmlFor="prof-dob">Date of birth</label>
                          <input
                            id="prof-dob"
                            type="date"
                            className="input"
                            min="1900-01-01"
                            max={new Date().toISOString().slice(0, 10)}
                            value={profDob}
                            onChange={(e) => setProfDob(e.target.value)}
                          />
                          <span className="text-muted" style={{ fontSize: "0.76rem" }}>
                            Used to protect the files you download. Only you can see it.
                          </span>
                        </div>
                      </div>

                      <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.85rem", marginTop: "0.35rem", display: "grid", gap: "0.65rem" }}>
                        <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: "0.88rem", fontWeight: 500 }}>
                          <input
                            type="checkbox"
                            checked={useSecretWord}
                            onChange={(e) => {
                              setUseSecretWord(e.target.checked);
                              if (e.target.checked) setProfClearSecret(false);
                            }}
                          />
                          {user?.has_secret_word ? "Change secret word for downloads" : "Add a secret word for downloads (optional)"}
                        </label>
                        {user?.has_secret_word && !useSecretWord && (
                          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem" }}>
                            <span className="text-muted" style={{ fontSize: "0.8rem" }}>
                              A secret word is currently set (never shown again).
                            </span>
                            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.8rem", cursor: "pointer" }}>
                              <input
                                type="checkbox"
                                checked={profClearSecret}
                                onChange={(e) => setProfClearSecret(e.target.checked)}
                              />
                              Remove secret word
                            </label>
                          </div>
                        )}
                        {useSecretWord && (
                          <div className="form-group">
                            <label className="form-label">New secret word</label>
                            <PasswordInput
                              value={profSecretWord}
                              onChange={setProfSecretWord}
                              placeholder="Added between username and date of birth"
                              autoComplete="new-password"
                            />
                          </div>
                        )}
                      </div>

                      {downloadPwWarning && (
                        <div style={{ padding: "0.7rem 0.85rem", borderRadius: "var(--radius-sm)", background: "var(--warn-soft)", border: "1px solid var(--warn)", fontSize: "0.82rem" }}>
                          This changes the password of files you download from now on. Older files keep their old password.
                        </div>
                      )}

                      <div className="form-group">
                        <label className="form-label">Confirm with your password or PIN *</label>
                        <PasswordInput
                          value={profConfirmSecret}
                          onChange={setProfConfirmSecret}
                          placeholder="Enter password or 4–6 digit PIN"
                          autoComplete="current-password"
                        />
                      </div>

                      {(emailChangedInForm || profUsername.trim().toLowerCase() !== (user?.username || "").toLowerCase()) && (
                        <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: "0.86rem" }}>
                          <input
                            type="checkbox"
                            checked={logoutOthers}
                            onChange={(e) => setLogoutOthers(e.target.checked)}
                          />
                          Log out other devices
                        </label>
                      )}

                      <div style={{ display: "flex", gap: "0.6rem", flexWrap: "wrap" }}>
                        <button type="submit" className="btn btn-primary" disabled={profSaving}>
                          {profSaving ? "Saving..." : "Save changes"}
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => {
                            setEditingProfile(false);
                            setEmailRevealed(false);
                            setProfConfirmSecret("");
                          }}
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  )}
                </div>

                <div className="card">
                  <div className="card-title">
                    <span>Sign-in Methods</span>
                    <Shield size={16} className="text-muted" />
                  </div>
                  <p className="text-muted" style={{ fontSize: "0.85rem", marginBottom: "0.9rem" }}>
                    Signed in as <strong>{user?.email}</strong>.
                  </p>
                  <div style={{ display: "grid", gap: "0.75rem" }}>
                    <div className="list-item">
                      <div>
                        <div style={{ fontWeight: 600 }}>Email &amp; App Password</div>
                        <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                          {user?.has_app_password
                            ? "App password is set for step 3 verification."
                            : "Not set yet."}
                        </div>
                      </div>
                      <span className={`badge ${user?.has_app_password ? "badge-gain" : "badge-warn"}`}>
                        {user?.has_app_password ? "Active" : "Missing"}
                      </span>
                    </div>

                    <div className="list-item">
                      <div>
                        <div style={{ fontWeight: 600 }}>Google Sign-In</div>
                        <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                          {user?.has_google
                            ? "Connected to your Google account."
                            : "Link Google for faster sign-in."}
                        </div>
                      </div>
                      {user?.has_google ? (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={providerBusy || !user?.has_app_password}
                          onClick={async () => {
                            setProviderBusy(true);
                            try {
                              await api.unlinkGoogle();
                              const me = await api.getAuthMe();
                              onUserUpdated?.(me.user);
                              showToast("Google account unlinked.");
                            } catch (err) {
                              showToast(formatApiError(err), "error");
                            } finally {
                              setProviderBusy(false);
                            }
                          }}
                        >
                          Unlink
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={providerBusy}
                          onClick={async () => {
                            setProviderBusy(true);
                            try {
                              const gRes = await signInWithGoogle();
                              if (gRes.redirecting) return;
                              await api.linkGoogle(gRes.idToken);
                              const me = await api.getAuthMe();
                              onUserUpdated?.(me.user);
                              showToast("Google account connected!");
                            } catch (err) {
                              showToast(formatApiError(err), "error");
                            } finally {
                              setProviderBusy(false);
                            }
                          }}
                        >
                          Link Google
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                <SecurityCenter user={user} onUserUpdated={onUserUpdated} mode="profile_danger" />
              </div>
            )}

            {/* 2. FAMILY MEMBERS */}
            {activeTab === "family" && (
              <div className="card">
                <div className="card-title">
                  <span>Family Members ({nonDefaultCount} of {maxExtra} added)</span>
                  <Users size={16} className="text-muted" />
                </div>
                <p className="text-muted" style={{ fontSize: "0.86rem", marginBottom: "1rem" }}>
                  Each family member has their own separate investments, reminders, and optional PIN lock.
                </p>
                <div style={{ display: "grid", gap: "0.65rem", marginBottom: "1rem" }}>
                  {profiles.map((p) => {
                    const av = parseProfileAvatar(p.avatar);
                    return (
                      <div key={p.id} className="list-item">
                        <div style={{ display: "flex", alignItems: "center", gap: "0.7rem" }}>
                          <span
                            className="profile-avatar profile-avatar-fallback"
                            style={{ background: av.color, width: 32, height: 32 }}
                          >
                            {av.emoji}
                          </span>
                          <div>
                            <div style={{ fontWeight: 600 }}>{p.name}</div>
                            <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                              {p.relationship} {p.is_default ? "· Default" : ""}
                            </div>
                          </div>
                        </div>
                        {p.has_pin && (
                          <span className="badge badge-neutral">
                            <Lock size={12} /> PIN locked
                          </span>
                        )}
                      </div>
                    );
                  })}
                </div>
                <Link to="/profiles" className="btn btn-primary">
                  Manage family members
                </Link>
              </div>
            )}

            {/* 3. SECURITY */}
            {activeTab === "security" && (
              <div style={{ display: "grid", gap: "1.25rem" }}>
                <div className="grid-2">
                  <div className="card">
                    <div className="card-title">
                      <span>Change Password</span>
                      <KeyRound size={16} className="text-muted" />
                    </div>
                    <form onSubmit={handleChangePassword} className="auth-form">
                      <div className="form-group">
                        <label className="form-label">Current Password</label>
                        <PasswordInput
                          value={curPw}
                          onChange={setCurPw}
                          placeholder="Current password"
                          autoComplete="current-password"
                        />
                      </div>
                      <div className="form-group">
                        <label className="form-label">New Password</label>
                        <PasswordInput
                          value={newPw}
                          onChange={setNewPw}
                          placeholder="Min 10 chars, upper, lower, number, symbol"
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
                      <span>Change PIN</span>
                      <Shield size={16} className="text-muted" />
                    </div>
                    <form onSubmit={handleChangePin} className="auth-form">
                      <div className="form-group">
                        <label className="form-label">Current PIN</label>
                        <PasswordInput
                          value={curPin}
                          onChange={(v) => setCurPin(v.replace(/\D/g, "").slice(0, 6))}
                          placeholder="Current 4–6 digit PIN"
                          inputMode="numeric"
                          maxLength={6}
                        />
                      </div>
                      <div className="form-group">
                        <label className="form-label">New PIN</label>
                        <PasswordInput
                          value={newPin}
                          onChange={(v) => setNewPin(v.replace(/\D/g, "").slice(0, 6))}
                          placeholder="New 4–6 digit PIN"
                          inputMode="numeric"
                          maxLength={6}
                        />
                      </div>
                      <button type="submit" className="btn btn-primary" disabled={pinSaving}>
                        {pinSaving ? "Updating..." : "Update PIN"}
                      </button>
                    </form>
                  </div>
                </div>

                <SecurityCenter user={user} onUserUpdated={onUserUpdated} mode="security" />
              </div>
            )}

            {/* 4. PRIVACY */}
            {activeTab === "privacy" && (
              <div className="card">
                <div className="card-title">
                  <span>Hide Amounts &amp; Portfolio Totals</span>
                  <Eye size={16} className="text-muted" />
                </div>
                <p className="text-muted" style={{ fontSize: "0.85rem", marginBottom: "1rem" }}>
                  Money amounts stay hidden behind •••••• by default. Use the eye button in the summary card at the top of each page.
                </p>
                <div style={{ display: "grid", gap: "1rem" }}>
                  <div className="form-group">
                    <label className="form-label" htmlFor="privacy-auto-hide">
                      Auto-hide amounts after showing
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
                          showToast("Saved.");
                        } catch (err) {
                          showToast(formatApiError(err), "error");
                        }
                      }}
                    >
                      <option value="30">30 seconds</option>
                      <option value="60">1 minute (recommended)</option>
                      <option value="300">5 minutes</option>
                      <option value="0">Never (until I hide or close)</option>
                    </select>
                  </div>

                  <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem", cursor: "pointer" }}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>Ask for my PIN before showing amounts</div>
                      <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                        Requires your security PIN whenever you tap the eye button
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      checked={Boolean(privacySettings.pin_to_reveal_amounts)}
                      onChange={async (e) => {
                        try {
                          await updatePrivacySettings({ pin_to_reveal_amounts: e.target.checked });
                          showToast("Saved.");
                        } catch (err) {
                          showToast(formatApiError(err), "error");
                        }
                      }}
                    />
                  </label>

                  <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem", cursor: "pointer" }}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>Also hide percentages</div>
                      <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                        Hides return %, XIRR, and allocation % along with money amounts
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      checked={Boolean(privacySettings.also_hide_percentages)}
                      onChange={async (e) => {
                        try {
                          await updatePrivacySettings({ also_hide_percentages: e.target.checked });
                          showToast("Saved.");
                        } catch (err) {
                          showToast(formatApiError(err), "error");
                        }
                      }}
                    />
                  </label>

                  <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem", cursor: "pointer" }}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>Include insurance premiums in Total Invested</div>
                      <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                        Off by default so protection policies stay separate from investment returns
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      checked={Boolean(privacySettings.include_insurance_in_invested)}
                      onChange={async (e) => {
                        try {
                          await updatePrivacySettings({ include_insurance_in_invested: e.target.checked });
                          showToast("Saved.");
                        } catch (err) {
                          showToast(formatApiError(err), "error");
                        }
                      }}
                    />
                  </label>
                </div>
              </div>
            )}

            {/* 5. NOTIFICATIONS */}
            {activeTab === "notifications" && (
              <div className="card">
                <div className="card-title">
                  <span>Reminder Schedule &amp; Email Alerts</span>
                  <Bell size={16} className="text-muted" />
                </div>
                <p className="text-muted" style={{ fontSize: "0.85rem", marginBottom: "1rem" }}>
                  Choose when reminders appear before a due date or maturity, and how often they repeat if you tap &quot;Remind me later&quot;.
                </p>
                <form onSubmit={handleSaveReminders} className="auth-form">
                  <div className="form-grid">
                    <div className="form-group">
                      <label className="form-label" htmlFor="rem-start-days">Start reminding me</label>
                      <select
                        id="rem-start-days"
                        className="select"
                        value={remSettings.reminder_start_days}
                        onChange={(e) => setRemSettings((s) => ({ ...s, reminder_start_days: Number(e.target.value) }))}
                      >
                        {[3, 5, 7, 10, 15, 30].map((d) => (
                          <option key={d} value={d}>{d} days before{d === 10 ? " (default)" : ""}</option>
                        ))}
                      </select>
                    </div>
                    <div className="form-group">
                      <label className="form-label" htmlFor="rem-repeat-days">Repeat every</label>
                      <select
                        id="rem-repeat-days"
                        className="select"
                        value={remSettings.reminder_repeat_days}
                        onChange={(e) => setRemSettings((s) => ({ ...s, reminder_repeat_days: Number(e.target.value) }))}
                      >
                        {[1, 2, 3, 5].map((d) => (
                          <option key={d} value={d}>{d} {d === 1 ? "day" : "days"}{d === 2 ? " (default)" : ""}</option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div style={{ display: "grid", gap: "0.75rem", marginTop: "0.5rem" }}>
                    {[
                      ["reminder_lic_enabled", "Insurance & LIC premiums"],
                      ["reminder_fd_enabled", "Fixed deposit maturities"],
                      ["reminder_other_enabled", "Other maturity or expiry dates"],
                      ["reminder_sip_enabled", "Mutual fund SIP end dates"],
                    ].map(([key, label]) => (
                      <label key={key} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", cursor: "pointer" }}>
                        <span style={{ fontSize: "0.9rem", fontWeight: 500 }}>{label}</span>
                        <input
                          type="checkbox"
                          checked={Boolean(remSettings[key])}
                          onChange={(e) => setRemSettings((s) => ({ ...s, [key]: e.target.checked }))}
                        />
                      </label>
                    ))}
                  </div>

                  <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.9rem", marginTop: "0.5rem", display: "grid", gap: "0.75rem" }}>
                    <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", cursor: "pointer" }}>
                      <div>
                        <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>Email reminders</div>
                        <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                          Sends one combined plain-text reminder email per day (never includes amounts)
                        </div>
                      </div>
                      <input
                        type="checkbox"
                        checked={Boolean(remSettings.reminder_email_enabled)}
                        onChange={(e) => setRemSettings((s) => ({ ...s, reminder_email_enabled: e.target.checked }))}
                      />
                    </label>
                    {remSettings.reminder_email_enabled && (
                      <div className="form-group" style={{ maxWidth: 220 }}>
                        <label className="form-label" htmlFor="rem-time">Preferred time (IST)</label>
                        <input
                          id="rem-time"
                          type="time"
                          className="input"
                          value={remSettings.reminder_email_time || "09:00"}
                          onChange={(e) => setRemSettings((s) => ({ ...s, reminder_email_time: e.target.value }))}
                        />
                      </div>
                    )}
                  </div>

                  <div>
                    <button type="submit" className="btn btn-primary" disabled={remSaving}>
                      {remSaving ? "Saving..." : "Save changes"}
                    </button>
                  </div>
                </form>
              </div>
            )}

            {/* 6. APPEARANCE */}
            {activeTab === "appearance" && (
              <div className="card">
                <div className="card-title">
                  <span>Theme &amp; Display</span>
                  <Palette size={16} className="text-muted" />
                </div>
                <div style={{ display: "grid", gap: "1rem" }}>
                  <div className="list-item">
                    <div>
                      <div style={{ fontWeight: 600 }}>Colour Theme</div>
                      <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                        Currently using {theme === "dark" ? "Dark (Forest)" : "Light (Mint)"} mode
                      </div>
                    </div>
                    <button type="button" className="btn btn-secondary" onClick={toggleTheme}>
                      Switch to {theme === "dark" ? "Light" : "Dark"} mode
                    </button>
                  </div>

                  <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem", cursor: "pointer" }}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>Simpler look</div>
                      <div className="text-muted" style={{ fontSize: "0.8rem" }}>
                        Turns off background particles and motion effects for faster performance
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      checked={Boolean(reduceEffects)}
                      onChange={toggleReduceEffects}
                    />
                  </label>

                  <div className="form-group" style={{ maxWidth: 240 }}>
                    <label className="form-label" htmlFor="app-text-size">Text Size</label>
                    <select
                      id="app-text-size"
                      className="select"
                      value={textSize}
                      onChange={(e) => {
                        setTextSize(e.target.value);
                        showToast("Text size updated.");
                      }}
                    >
                      <option value="normal">Normal (default)</option>
                      <option value="large">Large</option>
                    </select>
                  </div>
                </div>
              </div>
            )}

            {/* 7. DATA */}
            {activeTab === "data" && (
              <div style={{ display: "grid", gap: "1.25rem" }}>
                <div className="card">
                  <div className="card-title">
                    <span>Download All My Investments</span>
                    <Download size={16} className="text-muted" />
                  </div>
                  <p className="text-muted" style={{ fontSize: "0.86rem", marginBottom: "0.9rem" }}>
                    Export every investment, transaction, and reminder in Excel (.xlsx), CSV, or PDF.
                  </p>
                  <button type="button" className="btn btn-primary" onClick={() => setExportOpen(true)}>
                    <Download size={15} /> Download all my data
                  </button>
                  <ExportAllModal open={exportOpen} onClose={() => setExportOpen(false)} />
                </div>

                <div className="grid-2">
                  <div className="card">
                    <div className="card-title">
                      <span>Save a Protected Copy</span>
                      <Shield size={16} className="text-muted" />
                    </div>
                    <form onSubmit={handleEncryptedBackup} className="auth-form">
                      <div className="form-group">
                        <label className="form-label">What to include</label>
                        <select
                          className="select"
                          value={backupScope}
                          onChange={(e) => setBackupScope(e.target.value)}
                        >
                          <option value="profile">Active family member only</option>
                          <option value="all">All unlocked family members</option>
                        </select>
                      </div>
                      <div className="form-group">
                        <label className="form-label">Password for this copy (min 8 chars)</label>
                        <PasswordInput
                          value={backupPw}
                          onChange={setBackupPw}
                          placeholder="Choose a strong password"
                          autoComplete="new-password"
                        />
                      </div>
                      <button type="submit" className="btn btn-secondary" disabled={backupLoading}>
                        <Download size={15} /> {backupLoading ? "Preparing..." : "Download protected copy"}
                      </button>
                    </form>
                  </div>

                  <div className="card">
                    <div className="card-title">
                      <span>Bring Back a Saved Copy</span>
                      <Upload size={16} className="text-muted" />
                    </div>
                    <form onSubmit={handleRestore} className="auth-form">
                      <div className="form-group">
                        <label className="form-label">Saved File (.json or .enc)</label>
                        <input
                          type="file"
                          accept=".json,.enc"
                          className="input"
                          onChange={(e) => setRestoreFile(e.target.files?.[0] || null)}
                        />
                      </div>
                      <div className="form-group">
                        <label className="form-label">Password used for this copy</label>
                        <PasswordInput
                          value={restoreBackupPw}
                          onChange={setRestoreBackupPw}
                          placeholder="Password used when saving"
                        />
                      </div>
                      <div className="form-group">
                        <label className="form-label">Confirm your InvestTrack password</label>
                        <PasswordInput
                          value={restoreConfirmPw}
                          onChange={setRestoreConfirmPw}
                          placeholder="Your InvestTrack password"
                          autoComplete="current-password"
                        />
                      </div>
                      <button type="submit" className="btn btn-secondary" disabled={restoreLoading}>
                        <Upload size={15} /> {restoreLoading ? "Restoring..." : "Bring back data"}
                      </button>
                    </form>
                  </div>
                </div>
              </div>
            )}

            {/* 8. ABOUT & HELP */}
            {activeTab === "about" && (
              <div style={{ display: "grid", gap: "1.25rem" }}>
                <div className="card">
                  <div className="card-title">
                    <span>About InvestTrack</span>
                    <HelpCircle size={16} className="text-muted" />
                  </div>
                  <p style={{ fontWeight: 600, marginBottom: "0.35rem" }}>InvestTrack v1.0</p>
                  <p className="text-muted" style={{ fontSize: "0.86rem", marginBottom: "0.75rem" }}>
                    One calm place for every rupee you invest — stocks, mutual funds, fixed deposits, and insurance policies.
                  </p>
                  <ul className="text-muted" style={{ fontSize: "0.84rem", paddingLeft: "1.1rem", display: "grid", gap: "0.35rem" }}>
                    <li>Use the Show/Hide amounts eye button in the summary card at the top of each page anytime to show or hide all money amounts.</li>
                    <li>Use Smart Import to upload broker statements, FD receipts, or LIC premium charts.</li>
                    <li>Insurance policies automatically calculate premiums paid so far from your schedule.</li>
                  </ul>
                </div>

                <SecurityCenter user={user} onUserUpdated={onUserUpdated} mode="about" />
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
