import { useState } from "react";
import { Lock, Shield, Users } from "lucide-react";
import { api } from "../api/client";
import { parseProfileAvatar, useProfiles } from "../context/ProfileContext";
import { formatINR } from "../utils/format";
import { formatApiError } from "../utils/apiError";

export default function ProfilePicker() {
  const {
    profiles,
    selectProfile,
    unlockAndSelectProfile,
    refreshProfiles,
  } = useProfiles();

  const [unlockTarget, setUnlockTarget] = useState(null);
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [unlocking, setUnlocking] = useState(false);

  const [resetMode, setResetMode] = useState(false);
  const [accountPw, setAccountPw] = useState("");
  const [newPin, setNewPin] = useState("");
  const [resetting, setResetting] = useState(false);

  const handleCardClick = (prof) => {
    setError("");
    if (prof.is_locked) {
      setUnlockTarget(prof);
      setPin("");
      setResetMode(false);
      return;
    }
    selectProfile(prof);
  };

  const handleUnlockSubmit = async (e) => {
    e.preventDefault();
    if (!unlockTarget) return;
    setUnlocking(true);
    setError("");
    try {
      await unlockAndSelectProfile(unlockTarget.id, pin);
      setUnlockTarget(null);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setUnlocking(false);
    }
  };

  const handleResetPin = async (e) => {
    e.preventDefault();
    if (!unlockTarget) return;
    setResetting(true);
    setError("");
    try {
      await api.resetProfilePin(unlockTarget.id, {
        account_password: accountPw,
        new_pin: newPin,
      });
      await unlockAndSelectProfile(unlockTarget.id, newPin);
      setUnlockTarget(null);
      setResetMode(false);
      await refreshProfiles();
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setResetting(false);
    }
  };

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "2rem 1.25rem",
        position: "relative",
        zIndex: 2,
      }}
    >
      <div style={{ maxWidth: 820, width: "100%", textAlign: "center" }}>
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "0.5rem",
            marginBottom: "0.75rem",
            padding: "0.35rem 0.85rem",
            borderRadius: 999,
            background: "var(--primary-soft)",
            color: "var(--primary)",
            fontWeight: 700,
            fontSize: "0.82rem",
          }}
        >
          <Users size={15} /> Family Profiles
        </div>

        <h1 className="page-title" style={{ fontSize: "2rem", marginBottom: "0.4rem" }}>
          Who&apos;s investing today?
        </h1>
        <p className="page-subtitle" style={{ marginBottom: "2rem" }}>
          Select a family member profile to view and manage their separate portfolio.
        </p>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: "1rem",
          }}
        >
          {profiles.map((prof) => {
            const av = parseProfileAvatar(prof.avatar);
            return (
              <button
                key={prof.id}
                type="button"
                className="card"
                onClick={() => handleCardClick(prof)}
                style={{
                  textAlign: "center",
                  cursor: "pointer",
                  padding: "1.5rem 1.1rem",
                  border: `1px solid ${av.color}40`,
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  gap: "0.65rem",
                }}
              >
                <div
                  style={{
                    width: 60,
                    height: 60,
                    borderRadius: "50%",
                    background: `${av.color}22`,
                    border: `2px solid ${av.color}`,
                    display: "grid",
                    placeItems: "center",
                    fontSize: "1.65rem",
                  }}
                >
                  {av.emoji}
                </div>
                <div style={{ fontWeight: 700, fontSize: "1.05rem" }}>
                  {prof.name}
                </div>
                <span className="badge badge-neutral">{prof.relationship}</span>
                {prof.is_locked ? (
                  <span className="badge badge-warn" style={{ marginTop: "0.25rem" }}>
                    <Lock size={12} /> Locked
                  </span>
                ) : (
                  <div className="tabular-nums text-muted" style={{ fontSize: "0.88rem", fontWeight: 600 }}>
                    {formatINR(prof.current_value ?? 0)}
                  </div>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {unlockTarget && (
        <div className="modal-backdrop" onClick={() => setUnlockTarget(null)}>
          <div
            className="modal-panel"
            style={{ maxWidth: 400, textAlign: "left" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-header">
              <h3 className="modal-title" style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                <Shield size={18} style={{ color: "var(--primary)" }} />
                {resetMode ? `Reset PIN for ${unlockTarget.name}` : `Unlock ${unlockTarget.name}`}
              </h3>
            </div>

            {error && <div className="alert-banner alert-error">{error}</div>}

            {!resetMode ? (
              <form onSubmit={handleUnlockSubmit}>
                <div className="form-group">
                  <label className="form-label">Profile PIN (4–6 digits)</label>
                  <input
                    className="input"
                    type="password"
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="••••"
                    value={pin}
                    onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
                    autoFocus
                    required
                  />
                </div>
                <div style={{ marginTop: "0.5rem" }}>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => {
                      setResetMode(true);
                      setError("");
                    }}
                  >
                    Forgot profile PIN?
                  </button>
                </div>
                <div className="modal-footer">
                  <button type="button" className="btn btn-secondary" onClick={() => setUnlockTarget(null)}>
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={unlocking}>
                    {unlocking ? "Unlocking..." : "Unlock"}
                  </button>
                </div>
              </form>
            ) : (
              <form onSubmit={handleResetPin}>
                <div className="form-group">
                  <label className="form-label">Owner App Password *</label>
                  <input
                    className="input"
                    type="password"
                    value={accountPw}
                    onChange={(e) => setAccountPw(e.target.value)}
                    required
                  />
                </div>
                <div className="form-group" style={{ marginTop: "0.75rem" }}>
                  <label className="form-label">New 4–6 Digit PIN *</label>
                  <input
                    className="input"
                    type="password"
                    inputMode="numeric"
                    maxLength={6}
                    value={newPin}
                    onChange={(e) => setNewPin(e.target.value.replace(/\D/g, ""))}
                    required
                  />
                </div>
                <div className="modal-footer">
                  <button type="button" className="btn btn-secondary" onClick={() => setResetMode(false)}>
                    Back
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={resetting}>
                    {resetting ? "Resetting..." : "Reset & Unlock"}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
