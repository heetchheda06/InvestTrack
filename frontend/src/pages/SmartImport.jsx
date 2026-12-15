import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../utils/apiError";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Eye,
  FileSpreadsheet,
  Lock,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { Amount } from "../components/Amount";
import { AssetTypeBadge } from "../components/AssetBadge";
import { useToast } from "../components/ToastContext";
import { useProfiles } from "../context/ProfileContext";
import { ASSET_TYPES, ASSET_TYPE_MAP } from "../utils/format";

const ACCEPTED_EXTS = ".xlsx,.xls,.csv,.pdf,.docx,.doc,.txt,.png,.jpg,.jpeg,.webp,.heic,.heif";
const MAX_FILES = 10;
const MAX_SIZE_BYTES = 20 * 1024 * 1024;

const COLUMN_MAPPING_OPTIONS = [
  { value: "ignore", label: "Ignore" },
  { value: "Policy No", label: "Policy number" },
  { value: "Name", label: "Name" },
  { value: "Sum Assured", label: "Sum assured" },
  { value: "Premium", label: "Premium" },
  { value: "Frequency", label: "Frequency" },
  { value: "Start Date", label: "Start date" },
  { value: "Maturity Date", label: "Maturity date" },
  { value: "Insurer", label: "Insurer" },
  { value: "Jan", label: "January" },
  { value: "Feb", label: "February" },
  { value: "Mar", label: "March" },
  { value: "Apr", label: "April" },
  { value: "May", label: "May" },
  { value: "Jun", label: "June" },
  { value: "Jul", label: "July" },
  { value: "Aug", label: "August" },
  { value: "Sep", label: "September" },
  { value: "Oct", label: "October" },
  { value: "Nov", label: "November" },
  { value: "Dec", label: "December" },
];

const PROGRESS_STEPS = [
  { key: "uploading", label: "Uploading" },
  { key: "reading", label: "Looking at your file" },
  { key: "extracting", label: "Figuring out what it is" },
  { key: "categorising", label: "Reading the details" },
  { key: "ready", label: "Ready to check" },
];

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function ConfidenceBadge({ score }) {
  const cls =
    score >= 0.85 ? "badge-gain" : score >= 0.6 ? "badge-warn" : "badge-loss";
  const label = score >= 0.85 ? "Looks right" : "Please double-check this";
  return <span className={`badge ${cls}`}>{label}</span>;
}

export default function SmartImport() {
  const { showToast } = useToast();
  const { profiles, activeProfile } = useProfiles();
  const inputRef = useRef(null);
  const [targetProfileId, setTargetProfileId] = useState(
    () => (activeProfile?.id ? String(activeProfile.id) : "")
  );

  const [files, setFiles] = useState([]);
  const [dragOver, setDragOver] = useState(false);
  const [aiConsent, setAiConsent] = useState(
    () => localStorage.getItem("investtrack_ai_consent") === "1"
  );
  const [error, setError] = useState("");
  const [job, setJob] = useState(null);
  const [scanning, setScanning] = useState(false);
  const [pdfPassword, setPdfPassword] = useState("");
  const [unlocking, setUnlocking] = useState(false);

  const [activeTab, setActiveTab] = useState("needs_attention");
  const [selectedIds, setSelectedIds] = useState(new Set());
  const [sourceModal, setSourceModal] = useState(null);
  const [committing, setCommitting] = useState(false);
  const [commitResult, setCommitResult] = useState(null);
  const [undoing, setUndoing] = useState(false);
  const [docTypes, setDocTypes] = useState([]);
  const [reclassifyingFile, setReclassifyingFile] = useState("");
  const [colMappings, setColMappings] = useState({});
  const [remappingFile, setRemappingFile] = useState("");

  const handleRemapColumns = async (fileName, layoutSignature) => {
    if (!job) return;
    setRemappingFile(fileName);
    setError("");
    try {
      const mapping = colMappings[fileName] || {};
      const updated = await api.remapSmartImportColumns(job.id, fileName, layoutSignature, mapping);
      setJob(updated);
      const readyIds = new Set(
        (updated.items || []).filter((i) => !i.needs_attention).map((i) => i.id)
      );
      setSelectedIds(
        readyIds.size > 0 ? readyIds : new Set((updated.items || []).map((i) => i.id))
      );
      showToast("Columns mapped and file re-read.");
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setRemappingFile("");
    }
  };

  useEffect(() => {
    api.getSmartImportDocTypes()
      .then((res) => setDocTypes(Array.isArray(res) ? res : (res?.document_types || [])))
      .catch(() => {});
  }, []);

  const handleReclassify = async (fileName, newDocType) => {
    if (!job || !newDocType) return;
    setReclassifyingFile(fileName);
    setError("");
    try {
      const updated = await api.reclassifySmartImportFile(job.id, fileName, newDocType);
      setJob(updated);
      const readyIds = new Set(
        (updated.items || []).filter((i) => !i.needs_attention).map((i) => i.id)
      );
      setSelectedIds(
        readyIds.size > 0 ? readyIds : new Set((updated.items || []).map((i) => i.id))
      );
    } catch (err) {
      setError(getFriendlyError(err));
    } finally {
      setReclassifyingFile("");
    }
  };

  const handleAddFiles = (incomingList) => {
    setError("");
    const incoming = Array.from(incomingList || []);
    const next = [...files];
    for (const f of incoming) {
      if (next.length >= MAX_FILES) {
        setError(`Maximum ${MAX_FILES} files allowed per batch.`);
        break;
      }
      if (f.size > MAX_SIZE_BYTES) {
        setError(`"${f.name}" exceeds the 20 MB limit.`);
        continue;
      }
      if (!next.some((existing) => existing.name === f.name && existing.size === f.size)) {
        next.push(f);
      }
    }
    setFiles(next);
  };

  const removeFile = (idx) => {
    setFiles((prev) => prev.filter((_, i) => i !== idx));
  };

  // Poll active job status
  useEffect(() => {
    if (!job || ["ready", "needs_password", "imported", "failed", "undone"].includes(job.status)) {
      return;
    }
    const timer = setInterval(async () => {
      try {
        const updated = await api.getSmartImportJob(job.id);
        setJob(updated);
        if (updated.status === "ready") {
          setScanning(false);
          const readyIds = new Set(
            (updated.items || []).filter((i) => !i.needs_attention).map((i) => i.id)
          );
          setSelectedIds(
            readyIds.size > 0
              ? readyIds
              : new Set((updated.items || []).map((i) => i.id))
          );
          const hasAttention = (updated.items || []).some((i) => i.needs_attention);
          setActiveTab(hasAttention ? "needs_attention" : ASSET_TYPES[0].value);
        } else if (updated.status === "needs_password" || updated.status === "failed") {
          setScanning(false);
        }
      } catch (err) {
        setError(formatApiError(err));
        setScanning(false);
      }
    }, 800);
    return () => clearInterval(timer);
  }, [job]);

  const handleScan = async () => {
    if (!files.length) {
      setError("Please add at least one file.");
      return;
    }
    if (!aiConsent) {
      setError("Please confirm AI processing consent before scanning.");
      return;
    }
    localStorage.setItem("investtrack_ai_consent", "1");
    setError("");
    setCommitResult(null);
    setScanning(true);
    try {
      const res = await api.uploadSmartImport(files, "", targetProfileId || activeProfile?.id);
      const initialJob = await api.getSmartImportJob(res.job_id);
      setJob(initialJob);
    } catch (err) {
      setError(formatApiError(err));
      setScanning(false);
    }
  };

  const handleUnlockPdf = async (e) => {
    e.preventDefault();
    if (!job || !pdfPassword) return;
    setUnlocking(true);
    setError("");
    try {
      await api.unlockSmartImportJob(job.id, pdfPassword);
      setPdfPassword("");
      setScanning(true);
      const updated = await api.getSmartImportJob(job.id);
      setJob(updated);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setUnlocking(false);
    }
  };

  const handleItemPatch = async (itemId, patch) => {
    try {
      await api.updateSmartImportItem(itemId, patch);
      setJob((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          items: prev.items.map((it) => {
            if (it.id !== itemId) return it;
            return {
              ...it,
              category: patch.category ?? it.category,
              action: patch.action ?? it.action,
              extracted: patch.extracted ?? it.extracted,
            };
          }),
        };
      });
    } catch (err) {
      setError(formatApiError(err));
    }
  };

  const handleSelectHighConfidence = () => {
    if (!job?.items) return;
    setSelectedIds(
      new Set(job.items.filter((i) => i.confidence >= 0.85).map((i) => i.id))
    );
  };

  const handleCommit = async () => {
    if (!job) return;
    const ids = Array.from(selectedIds);
    if (ids.length === 0) {
      setError("Select at least one item to import.");
      return;
    }
    setCommitting(true);
    setError("");
    try {
      const res = await api.commitSmartImportJob(job.id, ids);
      setCommitResult(res);
      showToast(`Imported ${res.created_investments + res.updated_investments} investments!`);
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
    } catch (err) {
      setError(
        err?.status >= 500 || !err?.message
          ? "We couldn't save these items. Nothing was imported. Please try again."
          : formatApiError(err)
      );
    } finally {
      setCommitting(false);
    }
  };

  const handleUndo = async () => {
    if (!commitResult?.batch_id) return;
    setUndoing(true);
    try {
      const res = await api.undoSmartImportBatch(commitResult.batch_id);
      showToast(
        `Import undone: removed ${res.deleted_investments} investment(s) and ${res.deleted_transactions} transaction(s).`
      );
      setCommitResult(null);
      setJob(null);
      setFiles([]);
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setUndoing(false);
    }
  };

  const tabCounts = useMemo(() => {
    const items = job?.items || [];
    const counts = {
      needs_attention: items.filter((i) => i.needs_attention).length,
    };
    for (const t of ASSET_TYPES) {
      counts[t.value] = items.filter((i) => i.category === t.value).length;
    }
    return counts;
  }, [job]);

  const visibleItems = useMemo(() => {
    const items = job?.items || [];
    if (activeTab === "needs_attention") {
      return items.filter((i) => i.needs_attention);
    }
    return items.filter((i) => i.category === activeTab);
  }, [job, activeTab]);

  const currentStepIdx = job
    ? PROGRESS_STEPS.findIndex((s) => s.key === job.status)
    : -1;

  return (
    <div className="page-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title" style={{ display: "flex", alignItems: "center", gap: "0.55rem" }}>
            <Sparkles size={24} style={{ color: "var(--highlight)" }} />
            Smart Import
          </h1>
          <p className="page-subtitle">
            We read your statements and sort them for you — review before saving
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => api.downloadSmartImportTemplate()}
        >
          <Download size={16} /> Download Template (.xlsx)
        </button>
      </div>

      {error && <div className="alert-banner alert-error">{error}</div>}

      {/* Success / Undo Banner */}
      {commitResult && (
        <div className="card glow-panel" style={{ marginBottom: "1.5rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "1rem", flexWrap: "wrap" }}>
            <div>
              <h3 style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.4rem" }}>
                <CheckCircle2 size={20} style={{ color: "var(--gain)" }} />
                Import Complete
              </h3>
              <p className="text-muted" style={{ fontSize: "0.9rem", marginBottom: "0.75rem" }}>
                Created <strong>{commitResult.created_investments}</strong> investment(s), updated{" "}
                <strong>{commitResult.updated_investments}</strong>, and recorded{" "}
                <strong>{commitResult.created_transactions}</strong> transaction(s).
              </p>
              <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                {Object.entries(commitResult.by_category || {}).map(([cat, count]) => (
                  <Link
                    key={cat}
                    to={`/investments?type=${cat}`}
                    className="btn btn-secondary btn-sm"
                  >
                    View {ASSET_TYPE_MAP[cat]?.label || cat} ({count}) →
                  </Link>
                ))}
              </div>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={undoing}
              onClick={handleUndo}
            >
              <RotateCcw size={15} /> {undoing ? "Undoing..." : "Undo this import (24h)"}
            </button>
          </div>
        </div>
      )}

      {/* Upload Card */}
      {(!job || job.status !== "ready") && !commitResult && (
        <div className="card" style={{ marginBottom: "1.5rem" }}>
          {profiles.length > 0 && (
            <div className="form-group" style={{ marginBottom: "1rem", maxWidth: 320 }}>
              <label className="form-label">Import into profile</label>
              <select
                className="select"
                value={targetProfileId || activeProfile?.id || ""}
                onChange={(e) => setTargetProfileId(e.target.value)}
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
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              handleAddFiles(e.dataTransfer.files);
            }}
            onClick={() => inputRef.current?.click()}
            style={{
              border: `2px dashed ${dragOver ? "var(--primary)" : "var(--border)"}`,
              background: dragOver ? "var(--primary-soft)" : "var(--surface-2)",
              borderRadius: "var(--radius)",
              padding: "2.25rem 1.25rem",
              textAlign: "center",
              cursor: "pointer",
              transition: "all 0.2s ease",
            }}
          >
            <Upload size={30} style={{ color: "var(--primary)", marginBottom: "0.6rem" }} />
            <div style={{ fontWeight: 700, fontSize: "1.02rem", marginBottom: "0.25rem" }}>
              Drag &amp; drop investment files here, or click to browse
            </div>
            <div className="text-muted" style={{ fontSize: "0.85rem" }}>
              Supports spreadsheets, PDFs, Word docs, text files, and screenshots · Up to 10 files (20 MB each)
            </div>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept={ACCEPTED_EXTS}
              style={{ display: "none" }}
              onChange={(e) => handleAddFiles(e.target.files)}
            />
          </div>

          {/* File Chips */}
          {files.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "1rem" }}>
              {files.map((f, idx) => (
                <div
                  key={`${f.name}-${f.size}`}
                  className="badge badge-neutral"
                  style={{
                    padding: "0.45rem 0.7rem",
                    gap: "0.45rem",
                    fontSize: "0.84rem",
                  }}
                >
                  <FileSpreadsheet size={14} />
                  <span>{f.name}</span>
                  <span className="text-muted">({formatBytes(f.size)})</span>
                  <button
                    type="button"
                    onClick={() => removeFile(idx)}
                    aria-label={`Remove ${f.name}`}
                    style={{
                      background: "none",
                      border: "none",
                      color: "inherit",
                      cursor: "pointer",
                      padding: 0,
                      display: "inline-flex",
                    }}
                  >
                    <X size={14} />
                  </button>
                </div>
              ))}
            </div>
          )}

          {/* Consent & Privacy */}
          <div
            style={{
              marginTop: "1rem",
              padding: "0.85rem 1rem",
              borderRadius: "var(--radius-sm)",
              background: "var(--surface-2)",
              border: "1px solid var(--border)",
              display: "grid",
              gap: "0.55rem",
              fontSize: "0.85rem",
            }}
          >
            <label style={{ display: "flex", alignItems: "flex-start", gap: "0.55rem", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={aiConsent}
                onChange={(e) => setAiConsent(e.target.checked)}
                style={{ marginTop: 3 }}
              />
              <span>
                I understand that the text in my files (with PAN, Aadhaar, and account numbers hidden) is read automatically to sort my investments.
              </span>
            </label>
            <div className="text-muted" style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontSize: "0.8rem" }}>
              <ShieldCheck size={15} style={{ color: "var(--gain)" }} />
              Your files are processed to extract investment details and are deleted right after import.
            </div>
          </div>

          <div style={{ marginTop: "1rem", display: "flex", justifyContent: "flex-end", gap: "0.75rem" }}>
            <button
              type="button"
              className="btn btn-primary"
              disabled={scanning || files.length === 0}
              onClick={handleScan}
            >
              <Sparkles size={16} /> {scanning ? "Reading files..." : "Read my files"}
            </button>
          </div>

          {/* Progress Stepper */}
          {job && (
            <div style={{ marginTop: "1.25rem", paddingTop: "1rem", borderTop: "1px solid var(--border)" }}>
              <div style={{ display: "flex", gap: "0.6rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
                {PROGRESS_STEPS.map((st, idx) => {
                  const done = currentStepIdx > idx || job.status === "ready";
                  const active = currentStepIdx === idx;
                  return (
                    <span
                      key={st.key}
                      className={`badge ${
                        done ? "badge-gain" : active ? "badge-warn" : "badge-neutral"
                      }`}
                    >
                      {st.label}
                    </span>
                  );
                })}
              </div>

              {job.status === "needs_password" && (
                <form
                  onSubmit={handleUnlockPdf}
                  style={{
                    display: "flex",
                    gap: "0.6rem",
                    alignItems: "center",
                    flexWrap: "wrap",
                    padding: "0.85rem",
                    borderRadius: "var(--radius-sm)",
                    background: "var(--warn-soft)",
                  }}
                >
                  <Lock size={16} style={{ color: "var(--warn)" }} />
                  <span style={{ fontSize: "0.88rem" }}>
                    {job.error_message || "PDF is password-protected."}
                  </span>
                  <input
                    type="password"
                    className="input"
                    placeholder="Enter PDF password"
                    value={pdfPassword}
                    onChange={(e) => setPdfPassword(e.target.value)}
                    style={{ maxWidth: 220 }}
                  />
                  <button type="submit" className="btn btn-primary btn-sm" disabled={unlocking}>
                    {unlocking ? "Unlocking..." : "Unlock & Scan"}
                  </button>
                </form>
              )}

              {job.status === "failed" && (
                <div className="alert-banner alert-error">
                  {job.error_message || "Unable to extract items from uploaded files."}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Review Screen */}
      {job?.status === "ready" && !commitResult && (
        <div>
          {/* Summary Bar */}
          <div
            className="card"
            style={{
              marginBottom: "1rem",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              flexWrap: "wrap",
              gap: "1rem",
            }}
          >
            <div>
              <div style={{ fontWeight: 700, fontSize: "1.02rem" }}>
                {job.summary?.files_read ?? (job.file_names?.length || 1)} file(s) read,{" "}
                {job.summary?.total_found ?? job.items.length} items found,{" "}
                <span className="text-gain">{job.summary?.ready ?? 0} ready</span>,{" "}
                <span style={{ color: "var(--warn)" }}>{job.summary?.needs_review ?? 0} need a check</span>
              </div>
              <div className="text-muted" style={{ fontSize: "0.82rem" }}>
                Detected: {(job.summary?.document_types || []).join(", ") || "statement"} · Nothing is saved until you click Import Selected
              </div>
            </div>
            <div style={{ display: "flex", gap: "0.6rem", flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={handleSelectHighConfidence}
              >
                Select all that look right
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setJob(null);
                  setFiles([]);
                }}
              >
                Start Over
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={committing || selectedIds.size === 0}
                onClick={handleCommit}
              >
                {committing ? "Importing..." : `Import Selected (${selectedIds.size})`}
              </button>
            </div>
          </div>

          {/* File Classification & "Wrong type? Change it" */}
          {Array.isArray(job.summary?.file_reports) && job.summary.file_reports.length > 0 && (
            <div className="glass-card" style={{ padding: "14px 18px", marginBottom: 16 }}>
              <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: 10 }}>
                What we found in your files
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {job.summary.file_reports.map((rep) => (
                  <div
                    key={rep.file_name}
                    style={{
                      display: "flex",
                      flexWrap: "wrap",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 10,
                      padding: "10px 12px",
                      borderRadius: 10,
                      background: "var(--surface-soft, rgba(148,163,184,0.08))",
                      border: rep.needs_help ? "1px solid var(--warn)" : "1px solid var(--border)",
                    }}
                  >
                    <div style={{ minWidth: 200, flex: 1 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>{rep.file_name}</span>
                        <span className="badge badge-info" style={{ fontSize: "0.75rem" }}>
                          {rep.document_type_label || rep.document_type}
                        </span>
                        <ConfidenceBadge score={rep.confidence ?? 0.7} />
                        {rep.needs_help && (
                          <span style={{ color: "var(--warn)", fontSize: "0.78rem", fontWeight: 600 }}>
                            Needs your help
                          </span>
                        )}
                      </div>
                      {rep.message && (
                        <div className="text-muted" style={{ fontSize: "0.8rem", marginTop: 4 }}>
                          {rep.message}
                        </div>
                      )}
                    </div>
                    {docTypes.length > 0 && (
                      <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.8rem" }}>
                        <span className="text-muted">Wrong type? Change it:</span>
                        <select
                          className="input"
                          style={{ padding: "4px 8px", fontSize: "0.8rem", minWidth: 190 }}
                          value={rep.document_type || "unknown_financial_document"}
                          disabled={reclassifyingFile === rep.file_name}
                          onChange={(e) => handleReclassify(rep.file_name, e.target.value)}
                        >
                          {docTypes.map((dt) => (
                            <option key={dt.value} value={dt.value}>
                              {dt.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Totals Verification Banner */}
          {Array.isArray(job.summary?.totals_checks) && job.summary.totals_checks.length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 14 }}>
              {job.summary.totals_checks.map((tc, i) => (
                <div
                  key={`${tc.file_name || i}`}
                  className={`alert-banner ${tc.status === "matched" ? "alert-success" : ""}`}
                  style={
                    tc.status === "matched"
                      ? { background: "rgba(16, 185, 129, 0.12)", border: "1px solid rgba(16, 185, 129, 0.35)", color: "var(--gain)" }
                      : { background: "rgba(245, 158, 11, 0.12)", border: "1px solid rgba(245, 158, 11, 0.35)" }
                  }
                >
                  {tc.message}
                </div>
              ))}
            </div>
          )}

          {/* Column Mapping UI for unfamiliar layouts */}
          {Array.isArray(job.summary?.column_mapping_needed) && job.summary.column_mapping_needed.length > 0 && (
            <div className="glass-card" style={{ padding: "14px 18px", marginBottom: 16 }}>
              <div style={{ fontWeight: 700, fontSize: "0.95rem", marginBottom: 6 }}>
                Help us match the columns
              </div>
              <p className="text-muted" style={{ fontSize: "0.82rem", marginBottom: 12 }}>
                We couldn&apos;t recognise these column names automatically. Pick what each column means, and we&apos;ll remember it for next time.
              </p>
              {job.summary.column_mapping_needed.map((cm) => (
                <div key={cm.file_name} style={{ marginBottom: 12 }}>
                  <div style={{ fontWeight: 600, fontSize: "0.85rem", marginBottom: 8 }}>
                    {cm.file_name}
                  </div>
                  <div style={{ overflowX: "auto" }}>
                    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.82rem" }}>
                      <thead>
                        <tr>
                          {(cm.headers || []).map((h) => (
                            <th key={h} style={{ padding: "6px 8px", textAlign: "left", borderBottom: "1px solid var(--border)" }}>
                              <div style={{ fontWeight: 600, marginBottom: 4 }}>{h}</div>
                              <select
                                className="select"
                                style={{ padding: "4px 6px", fontSize: "0.78rem", minWidth: 130 }}
                                value={colMappings[cm.file_name]?.[h] || "ignore"}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  setColMappings((prev) => ({
                                    ...prev,
                                    [cm.file_name]: { ...(prev[cm.file_name] || {}), [h]: val },
                                  }));
                                }}
                              >
                                {COLUMN_MAPPING_OPTIONS.map((opt) => (
                                  <option key={opt.value} value={opt.value}>
                                    {opt.label}
                                  </option>
                                ))}
                              </select>
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {(cm.sample_rows || []).map((sr, idx) => (
                          <tr key={idx}>
                            {(cm.headers || []).map((h) => (
                              <td key={h} style={{ padding: "6px 8px", borderBottom: "1px solid var(--border)" }}>
                                {sr[h] || "—"}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div style={{ marginTop: 10 }}>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={remappingFile === cm.file_name}
                      onClick={() => handleRemapColumns(cm.file_name, cm.layout_signature)}
                    >
                      {remappingFile === cm.file_name ? "Re-reading..." : "Re-read with my mapping"}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Category Review Tabs */}
          <div className="asset-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "needs_attention"}
              className={`asset-tab ${activeTab === "needs_attention" ? "active" : ""}`}
              onClick={() => setActiveTab("needs_attention")}
            >
              <span className="asset-tab-content">
                <AlertTriangle size={14} />
                <span>Needs attention</span>
                <span className="asset-tab-count">{tabCounts.needs_attention}</span>
              </span>
            </button>
            {ASSET_TYPES.map((t) => (
              <button
                key={t.value}
                type="button"
                role="tab"
                aria-selected={activeTab === t.value}
                className={`asset-tab ${activeTab === t.value ? "active" : ""}`}
                style={{ "--tab-accent": t.color, "--tab-accent-soft": t.soft }}
                onClick={() => setActiveTab(t.value)}
              >
                <span className="asset-tab-content">
                  <span>{t.label}</span>
                  <span className="asset-tab-count">{tabCounts[t.value] || 0}</span>
                </span>
              </button>
            ))}
          </div>

          {/* Editable Items */}
          {visibleItems.length === 0 ? (
            <div className="empty-state">
              <h3>No items in this tab</h3>
              <p>Switch tabs to review other extracted holdings.</p>
            </div>
          ) : (
            <div style={{ display: "grid", gap: "0.75rem" }}>
              {visibleItems.map((it) => {
                const ext = it.extracted || {};
                const checked = selectedIds.has(it.id);
                return (
                  <div
                    key={it.id}
                    className="card"
                    style={{
                      borderLeft: it.needs_attention
                        ? "4px solid var(--warn)"
                        : "4px solid var(--gain)",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "flex-start",
                        gap: "0.75rem",
                        flexWrap: "wrap",
                        marginBottom: "0.75rem",
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) => {
                            const next = new Set(selectedIds);
                            if (e.target.checked) next.add(it.id);
                            else next.delete(it.id);
                            setSelectedIds(next);
                          }}
                        />
                        <AssetTypeBadge assetType={it.category} />
                        <ConfidenceBadge score={it.confidence} />
                        {it.masked_identifier && (
                          <span className="badge badge-neutral">{it.masked_identifier}</span>
                        )}
                        {it.duplicate_of_name && (
                          <span className="badge badge-warn">
                            Duplicate of {it.duplicate_of_name}
                          </span>
                        )}
                      </div>

                      <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
                        <select
                          className="select"
                          style={{ padding: "0.3rem 0.6rem", fontSize: "0.82rem" }}
                          value={it.category}
                          onChange={(e) =>
                            handleItemPatch(it.id, { category: e.target.value })
                          }
                        >
                          {ASSET_TYPES.map((t) => (
                            <option key={t.value} value={t.value}>
                              {t.label}
                            </option>
                          ))}
                        </select>

                        <select
                          className="select"
                          style={{ padding: "0.3rem 0.6rem", fontSize: "0.82rem" }}
                          value={it.action}
                          onChange={(e) =>
                            handleItemPatch(it.id, { action: e.target.value })
                          }
                        >
                          <option value="create">Create new</option>
                          {it.duplicate_of_id && <option value="merge">Add to existing</option>}
                          {it.duplicate_of_id && <option value="update">Update existing</option>}
                          <option value="skip">Skip</option>
                        </select>

                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setSourceModal(it.source_ref)}
                        >
                          <Eye size={14} /> View source
                        </button>
                      </div>
                    </div>

                    <div className="form-grid">
                      <div className="form-group">
                        <label className="form-label">Name</label>
                        <input
                          className="input"
                          value={ext.name || ""}
                          onChange={(e) =>
                            handleItemPatch(it.id, {
                              extracted: { ...ext, name: e.target.value },
                            })
                          }
                        />
                      </div>
                      <div className="form-group">
                        <label className="form-label">Platform / Bank / AMC</label>
                        <input
                          className="input"
                          value={ext.platform || ""}
                          onChange={(e) =>
                            handleItemPatch(it.id, {
                              extracted: { ...ext, platform: e.target.value },
                            })
                          }
                        />
                      </div>

                      {it.category === "stock_etf" && (
                        <>
                          <div className="form-group">
                            <label className="form-label">Quantity</label>
                            <input
                              className="input"
                              type="number"
                              value={ext.quantity ?? ""}
                              onChange={(e) =>
                                handleItemPatch(it.id, {
                                  extracted: { ...ext, quantity: Number(e.target.value) },
                                })
                              }
                            />
                          </div>
                          <div className="form-group">
                            <label className="form-label">Avg Buy Price (₹)</label>
                            <input
                              className="input"
                              type="number"
                              value={ext.avg_buy_price ?? ""}
                              onChange={(e) =>
                                handleItemPatch(it.id, {
                                  extracted: { ...ext, avg_buy_price: Number(e.target.value) },
                                })
                              }
                            />
                          </div>
                        </>
                      )}

                      {it.category === "mutual_fund" && (
                        <>
                          <div className="form-group">
                            <label className="form-label">Invested Amount (₹)</label>
                            <input
                              className="input"
                              type="number"
                              value={ext.invested_amount ?? ""}
                              onChange={(e) =>
                                handleItemPatch(it.id, {
                                  extracted: { ...ext, invested_amount: Number(e.target.value) },
                                })
                              }
                            />
                          </div>
                          <div className="form-group">
                            <label className="form-label">Current Value (₹)</label>
                            <input
                              className="input"
                              type="number"
                              value={ext.current_value ?? ""}
                              onChange={(e) =>
                                handleItemPatch(it.id, {
                                  extracted: { ...ext, current_value: Number(e.target.value) },
                                })
                              }
                            />
                          </div>
                        </>
                      )}

                      {it.category === "fd" && (
                        <>
                          <div className="form-group">
                            <label className="form-label">Principal (₹)</label>
                            <input
                              className="input"
                              type="number"
                              value={ext.principal_amount ?? ""}
                              onChange={(e) =>
                                handleItemPatch(it.id, {
                                  extracted: { ...ext, principal_amount: Number(e.target.value) },
                                })
                              }
                            />
                          </div>
                          <div className="form-group">
                            <label className="form-label">Interest Rate (%)</label>
                            <input
                              className="input"
                              type="number"
                              step="0.01"
                              value={ext.interest_rate ?? ""}
                              onChange={(e) =>
                                handleItemPatch(it.id, {
                                  extracted: { ...ext, interest_rate: Number(e.target.value) },
                                })
                              }
                            />
                          </div>
                        </>
                      )}

                      {it.category === "lic" && (
                        <>
                          <div className="form-group">
                            <label className="form-label">Premium (₹)</label>
                            <input
                              className="input"
                              type="number"
                              value={ext.premium_amount ?? ""}
                              onChange={(e) =>
                                handleItemPatch(it.id, {
                                  extracted: { ...ext, premium_amount: Number(e.target.value) },
                                })
                              }
                            />
                          </div>
                          <div className="form-group">
                            <label className="form-label">Sum Assured (₹)</label>
                            <input
                              className="input"
                              type="number"
                              value={ext.sum_assured ?? ""}
                              onChange={(e) =>
                                handleItemPatch(it.id, {
                                  extracted: { ...ext, sum_assured: Number(e.target.value) },
                                })
                              }
                            />
                          </div>
                        </>
                      )}

                      {it.category === "other" && (
                        <div className="form-group">
                          <label className="form-label">Current Value (₹)</label>
                          <input
                            className="input"
                            type="number"
                            value={ext.current_value ?? ""}
                            onChange={(e) =>
                              handleItemPatch(it.id, {
                                extracted: { ...ext, current_value: Number(e.target.value) },
                              })
                            }
                          />
                        </div>
                      )}
                    </div>

                    {it.warnings?.length > 0 && (
                      <div style={{ marginTop: "0.65rem", display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                        {it.warnings.map((w, idx) => (
                          <span key={idx} className="badge badge-warn">
                            <AlertTriangle size={12} /> {w}
                          </span>
                        ))}
                      </div>
                    )}

                    {ext.transactions?.length > 0 && (
                      <div className="text-muted" style={{ marginTop: "0.5rem", fontSize: "0.8rem" }}>
                        Detected {ext.transactions.length} transaction(s), e.g.{" "}
                        {ext.transactions[0].type} <Amount value={ext.transactions[0].amount} /> on {ext.transactions[0].date || "today"}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* View Source Modal */}
      {sourceModal && (
        <div className="modal-backdrop" onClick={() => setSourceModal(null)}>
          <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">Source Reference</h3>
              <button className="btn btn-ghost btn-sm" onClick={() => setSourceModal(null)}>
                <X size={18} />
              </button>
            </div>
            <div style={{ fontSize: "0.88rem", marginBottom: "0.75rem" }}>
              <strong>File:</strong> {sourceModal.file} · <strong>Location:</strong> {sourceModal.location}
            </div>
            <pre
              style={{
                whiteSpace: "pre-wrap",
                background: "var(--surface-2)",
                padding: "0.85rem",
                borderRadius: "var(--radius-sm)",
                border: "1px solid var(--border)",
                fontSize: "0.82rem",
                maxHeight: 280,
                overflow: "auto",
              }}
            >
              {sourceModal.snippet || "No preview snippet available."}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
