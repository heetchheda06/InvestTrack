import { useState } from "react";
import { Download, Edit2, KeyRound, Lock, Plus, Trash2, Users, X } from "lucide-react";
import { api } from "../api/client";
import { Amount } from "../components/Amount";
import { useToast } from "../components/ToastContext";
import { parseProfileAvatar, useProfiles } from "../context/ProfileContext";
import { formatApiError } from "../utils/apiError";

const RELATIONSHIPS = [
  "Self",
  "Spouse",
  "Father",
  "Mother",
  "Son",
  "Daughter",
  "Brother",
  "Sister",
  "Other",
];

const AVATAR_COLORS = [
  "#10b981",
  "#14b8a6",
  "#0ea5e9",
  "#f97316",
  "#f59e0b",
  "#047857",
];

const AVATAR_EMOJIS = ["👤", "👩", "👨", "👴", "👵", "👧", "👦", "🙂", "💼"];

export default function Profiles() {
  const { showToast } = useToast();
  const {
    profiles,
    activeProfile,
    nonDefaultCount,
    maxFamilyProfiles,
    refreshProfiles,
    selectProfile,
    unlockAndSelectProfile,
  } = useProfiles();

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState({
    name: "",
    relationship: "Spouse",
    color: "#10b981",
    emoji: "👩",
    dob: "",
    notes: "",
    pin: "",
    remove_pin: false,
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [confirmName, setConfirmName] = useState("");
  const [deleting, setDeleting] = useState(false);

  const [pinTarget, setPinTarget] = useState(null);
  const [unlockPin, setUnlockPin] = useState("");
  const [resetMode, setResetMode] = useState(false);
  const [accountPw, setAccountPw] = useState("");
  const [newPin, setNewPin] = useState("");

  const atLimit = nonDefaultCount >= maxFamilyProfiles;

  const openAdd = () => {
    if (atLimit) return;
    setEditing(null);
    setError("");
    setForm({
      name: "",
      relationship: "Spouse",
      color: "#10b981",
      emoji: "🙂",
      dob: "",
      notes: "",
      pin: "",
      remove_pin: false,
    });
    setDrawerOpen(true);
  };

  const openEdit = (prof) => {
    const av = parseProfileAvatar(prof.avatar);
    setEditing(prof);
    setError("");
    setForm({
      name: prof.name,
      relationship: prof.relationship,
      color: av.color,
      emoji: av.emoji,
      dob: prof.dob || "",
      notes: prof.notes || "",
      pin: "",
      remove_pin: false,
    });
    setDrawerOpen(true);
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setError("");
    if (!form.name.trim()) {
      setError("Profile name is required.");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        name: form.name.trim(),
        relationship: form.relationship,
        avatar: JSON.stringify({ color: form.color, emoji: form.emoji }),
        dob: form.dob || null,
        notes: form.notes.trim() || null,
      };
      if (form.pin) payload.pin = form.pin;
      if (editing && form.remove_pin) payload.remove_pin = true;

      if (editing) {
        await api.updateProfile(editing.id, payload);
        showToast("Profile updated.");
      } else {
        await api.createProfile(payload);
        showToast("Family profile created.");
      }
      setDrawerOpen(false);
      await refreshProfiles();
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (e) => {
    e.preventDefault();
    if (!deleteTarget) return;
    setDeleting(true);
    setError("");
    try {
      await api.deleteProfile(deleteTarget.id, confirmName);
      showToast(`Deleted profile "${deleteTarget.name}".`);
      setDeleteTarget(null);
      setConfirmName("");
      const updated = await refreshProfiles();
      if (activeProfile?.id === deleteTarget.id && updated[0]) {
        selectProfile(updated[0]);
      }
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setDeleting(false);
    }
  };

  const handleUnlockOrReset = async (e) => {
    e.preventDefault();
    if (!pinTarget) return;
    setError("");
    try {
      if (resetMode) {
        await api.resetProfilePin(pinTarget.id, {
          account_password: accountPw,
          new_pin: newPin,
        });
        await unlockAndSelectProfile(pinTarget.id, newPin);
        showToast("Profile PIN reset & unlocked.");
      } else {
        await unlockAndSelectProfile(pinTarget.id, unlockPin);
        showToast(`Switched to ${pinTarget.name}.`);
      }
      setPinTarget(null);
    } catch (err) {
      setError(formatApiError(err));
    }
  };

  return (
    <div className="page-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title" style={{ display: "flex", alignItems: "center", gap: "0.55rem" }}>
            <Users size={24} style={{ color: "var(--primary)" }} />
            Manage Family Profiles
          </h1>
          <p className="page-subtitle">
            Your Self profile + up to {maxFamilyProfiles} family member profiles ({nonDefaultCount} of {maxFamilyProfiles} used). Each profile has separate investments, transactions, alerts, and imports.
          </p>
        </div>
        <button
          className="btn btn-primary"
          disabled={atLimit}
          title={atLimit ? `You've reached the limit of ${maxFamilyProfiles} family profiles.` : "Add family member"}
          onClick={openAdd}
        >
          <Plus size={16} /> Add Family Member
        </button>
      </div>

      {error && <div className="alert-banner alert-error">{error}</div>}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
          gap: "1rem",
        }}
      >
        {profiles.map((prof) => {
          const av = parseProfileAvatar(prof.avatar);
          const isActive = activeProfile?.id === prof.id;
          return (
            <div
              key={prof.id}
              className="card"
              style={{
                borderTop: `4px solid ${av.color}`,
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
                gap: "0.85rem",
              }}
            >
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
                    <div
                      style={{
                        width: 46,
                        height: 46,
                        borderRadius: "50%",
                        background: `${av.color}22`,
                        border: `2px solid ${av.color}`,
                        display: "grid",
                        placeItems: "center",
                        fontSize: "1.35rem",
                      }}
                    >
                      {av.emoji}
                    </div>
                    <div>
                      <div style={{ fontWeight: 700, fontSize: "1.02rem" }}>{prof.name}</div>
                      <div style={{ display: "flex", gap: "0.35rem", marginTop: "0.2rem", flexWrap: "wrap" }}>
                        <span className="badge badge-neutral">{prof.relationship}</span>
                        {isActive && <span className="badge badge-gain">Active</span>}
                        {prof.has_pin && (
                          <span className={`badge ${prof.is_locked ? "badge-warn" : "badge-neutral"}`}>
                            <Lock size={11} /> {prof.is_locked ? "Locked" : "PIN"}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                </div>

                <div style={{ marginTop: "1rem" }}>
                  <div className="text-muted" style={{ fontSize: "0.75rem", textTransform: "uppercase" }}>
                    Portfolio Value
                  </div>
                  <div className="tabular-nums" style={{ fontSize: "1.3rem", fontWeight: 800 }}>
                    {prof.is_locked ? "Locked" : <Amount value={prof.current_value ?? 0} />}
                  </div>
                </div>
              </div>

              <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", paddingTop: "0.6rem", borderTop: "1px solid var(--border)" }}>
                {prof.is_locked ? (
                  <button
                    className="btn btn-primary btn-sm"
                    onClick={() => {
                      setPinTarget(prof);
                      setUnlockPin("");
                      setResetMode(false);
                      setError("");
                    }}
                  >
                    <KeyRound size={14} /> Unlock
                  </button>
                ) : (
                  !isActive && (
                    <button
                      className="btn btn-secondary btn-sm"
                      onClick={() => selectProfile(prof)}
                    >
                      Switch
                    </button>
                  )
                )}
                <button className="btn btn-ghost btn-sm" onClick={() => openEdit(prof)}>
                  <Edit2 size={14} /> Edit
                </button>
                {!prof.is_default && (
                  <button
                    className="btn btn-ghost btn-sm text-loss"
                    onClick={() => {
                      setDeleteTarget(prof);
                      setConfirmName("");
                      setError("");
                    }}
                  >
                    <Trash2 size={14} /> Delete
                  </button>
                )}
              </div>
            </div>
          );
        })}

        {/* Add Family Member Card */}
        <button
          type="button"
          className="card"
          disabled={atLimit}
          onClick={openAdd}
          style={{
            border: "2px dashed var(--border)",
            background: "transparent",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: "0.5rem",
            minHeight: 190,
            cursor: atLimit ? "not-allowed" : "pointer",
            opacity: atLimit ? 0.55 : 1,
          }}
        >
          <Plus size={26} style={{ color: "var(--primary)" }} />
          <div style={{ fontWeight: 700 }}>Add family member</div>
          <div className="text-muted" style={{ fontSize: "0.84rem" }}>
            {nonDefaultCount} of {maxFamilyProfiles} used
          </div>
        </button>
      </div>

      {/* Add/Edit Drawer */}
      {drawerOpen && (
        <div className="drawer-backdrop" onClick={() => setDrawerOpen(false)}>
          <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">{editing ? "Edit Profile" : "Add Family Member"}</h3>
              <button className="btn btn-ghost btn-sm" onClick={() => setDrawerOpen(false)}>
                <X size={18} />
              </button>
            </div>
            <form onSubmit={handleSave} className="modal-form">
              <div className="modal-body">
                <div className="form-grid">
                <div className="form-group">
                  <label className="form-label">Name *</label>
                  <input
                    className="input"
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    placeholder="e.g. Priya"
                    required
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Relationship *</label>
                  <select
                    className="select"
                    value={form.relationship}
                    disabled={editing?.is_default}
                    onChange={(e) => setForm({ ...form, relationship: e.target.value })}
                  >
                    {RELATIONSHIPS.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="form-group full">
                  <label className="form-label">Avatar Colour &amp; Emoji</label>
                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.5rem" }}>
                    {AVATAR_COLORS.map((c) => (
                      <button
                        key={c}
                        type="button"
                        onClick={() => setForm({ ...form, color: c })}
                        style={{
                          width: 28,
                          height: 28,
                          borderRadius: "50%",
                          background: c,
                          border: form.color === c ? "3px solid var(--text)" : "none",
                          cursor: "pointer",
                        }}
                      />
                    ))}
                  </div>
                  <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                    {AVATAR_EMOJIS.map((em) => (
                      <button
                        key={em}
                        type="button"
                        className={`btn btn-sm ${form.emoji === em ? "btn-primary" : "btn-secondary"}`}
                        onClick={() => setForm({ ...form, emoji: em })}
                      >
                        {em}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="form-group">
                  <label className="form-label">Date of Birth (optional)</label>
                  <input
                    className="input"
                    type="date"
                    value={form.dob}
                    onChange={(e) => setForm({ ...form, dob: e.target.value })}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">
                    {editing ? "New Profile PIN (optional, 4–6 digits)" : "Profile PIN Lock (optional, 4–6 digits)"}
                  </label>
                  <input
                    className="input"
                    type="password"
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="Leave blank for no PIN"
                    value={form.pin}
                    onChange={(e) => setForm({ ...form, pin: e.target.value.replace(/\D/g, "") })}
                  />
                </div>
                {editing?.has_pin && (
                  <div className="form-group full">
                    <label style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem", fontSize: "0.86rem" }}>
                      <input
                        type="checkbox"
                        checked={form.remove_pin}
                        onChange={(e) => setForm({ ...form, remove_pin: e.target.checked })}
                      />
                      Remove PIN lock from this profile
                    </label>
                  </div>
                )}
                <div className="form-group full">
                  <label className="form-label">Notes (optional)</label>
                  <textarea
                    className="textarea"
                    rows={2}
                    value={form.notes}
                    onChange={(e) => setForm({ ...form, notes: e.target.value })}
                  />
                </div>
                </div>
              </div>
              <div className="modal-footer">
                <button type="button" className="btn btn-secondary" onClick={() => setDrawerOpen(false)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={saving}>
                  {saving ? "Saving..." : "Save Profile"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deleteTarget && (
        <div className="modal-backdrop" onClick={() => setDeleteTarget(null)}>
          <div className="modal" style={{ maxWidth: 460 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title text-loss">Delete Profile &amp; All Data</h3>
            </div>
            <div className="modal-body">
            <p style={{ fontSize: "0.9rem", marginBottom: "0.75rem" }}>
              This will permanently delete <strong>{deleteTarget.name}</strong> and all of their investments, transactions, and alerts. You can export their CSV first.
            </p>
            <div style={{ marginBottom: "0.9rem" }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => api.downloadTransactionsCsv(deleteTarget.id)}
              >
                <Download size={14} /> Export {deleteTarget.name}&apos;s CSV first
              </button>
            </div>
            <form onSubmit={handleDelete}>
              <div className="form-group">
                <label className="form-label">
                  Type <strong>{deleteTarget.name}</strong> to confirm *
                </label>
                <input
                  className="input"
                  value={confirmName}
                  onChange={(e) => setConfirmName(e.target.value)}
                  placeholder={deleteTarget.name}
                  required
                />
              </div>
              <div className="modal-footer">
                <button type="button" className="btn btn-secondary" onClick={() => setDeleteTarget(null)}>
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn-danger"
                  disabled={deleting || confirmName.trim().toLowerCase() !== deleteTarget.name.trim().toLowerCase()}
                >
                  {deleting ? "Deleting..." : "Delete Permanently"}
                </button>
              </div>
            </form>
            </div>
          </div>
        </div>
      )}

      {/* Unlock / Reset PIN Modal */}
      {pinTarget && (
        <div className="modal-backdrop" onClick={() => setPinTarget(null)}>
          <div className="modal-panel" style={{ maxWidth: 400 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">
                {resetMode ? `Reset PIN: ${pinTarget.name}` : `Unlock ${pinTarget.name}`}
              </h3>
            </div>
            <form onSubmit={handleUnlockOrReset}>
              {!resetMode ? (
                <>
                  <div className="form-group">
                    <label className="form-label">Profile PIN</label>
                    <input
                      className="input"
                      type="password"
                      inputMode="numeric"
                      maxLength={6}
                      value={unlockPin}
                      onChange={(e) => setUnlockPin(e.target.value.replace(/\D/g, ""))}
                      required
                      autoFocus
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    style={{ marginTop: "0.4rem" }}
                    onClick={() => setResetMode(true)}
                  >
                    Forgot profile PIN?
                  </button>
                </>
              ) : (
                <>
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
                  <div className="form-group" style={{ marginTop: "0.65rem" }}>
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
                </>
              )}
              <div className="modal-footer">
                <button type="button" className="btn btn-secondary" onClick={() => setPinTarget(null)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  {resetMode ? "Reset & Unlock" : "Unlock"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
