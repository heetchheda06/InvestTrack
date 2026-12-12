import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { api } from "../api/client";
import {
  ASSET_TYPES,
  PREMIUM_FREQUENCIES,
  UNIT_BASED_TYPES,
} from "../utils/format";
import { useToast } from "./ToastContext";
import { useScene } from "../context/SceneContext";

const EMPTY_FORM = {
  name: "",
  asset_type: "stock_etf",
  symbol: "",
  platform: "",
  current_price: "",
  current_value: "",
  interest_rate: "",
  start_date: "",
  maturity_date: "",
  policy_number: "",
  sum_assured: "",
  premium_amount: "",
  premium_frequency: "yearly",
  status: "active",
  notes: "",
};

function toNumOrNull(val) {
  if (val === "" || val === null || val === undefined) return null;
  return Number(val);
}

export default function InvestmentModal({
  open,
  initial,
  defaultAssetType = "stock_etf",
  onClose,
  onSaved,
}) {
  const { showToast } = useToast();
  const { celebrate } = useScene();
  const [form, setForm] = useState(EMPTY_FORM);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setErrors({});
    setSubmitError("");
    if (initial) {
      setForm({
        name: initial.name || "",
        asset_type: initial.asset_type || "stock_etf",
        symbol: initial.symbol || "",
        platform: initial.platform || "",
        current_price: initial.current_price ?? "",
        current_value: initial.current_value ?? "",
        interest_rate: initial.interest_rate ?? "",
        start_date: initial.start_date || "",
        maturity_date: initial.maturity_date || "",
        policy_number: initial.policy_number || "",
        sum_assured: initial.sum_assured ?? "",
        premium_amount: initial.premium_amount ?? "",
        premium_frequency: initial.premium_frequency || "yearly",
        status: initial.status || "active",
        notes: initial.notes || "",
      });
    } else {
      setForm({
        ...EMPTY_FORM,
        asset_type: defaultAssetType || "stock_etf",
      });
    }
  }, [open, initial, defaultAssetType]);

  if (!open) return null;

  const isUnitBased = UNIT_BASED_TYPES.has(form.asset_type);
  const isFD = form.asset_type === "fd";
  const isLIC = form.asset_type === "lic";
  const isOther = form.asset_type === "other";

  const handleChange = (field, value) => {
    setForm((prev) => ({ ...prev, [field]: value }));
    if (errors[field]) {
      setErrors((prev) => ({ ...prev, [field]: undefined }));
    }
  };

  const validate = () => {
    const next = {};
    if (!form.name.trim()) {
      next.name = "Name is required.";
    }
    if (form.current_price !== "" && Number(form.current_price) < 0) {
      next.current_price = "Price cannot be negative.";
    }
    if (form.current_value !== "" && Number(form.current_value) < 0) {
      next.current_value = "Value cannot be negative.";
    }
    if (
      form.interest_rate !== "" &&
      (Number(form.interest_rate) < 0 || Number(form.interest_rate) > 100)
    ) {
      next.interest_rate = "Interest rate must be between 0 and 100.";
    }
    if (form.sum_assured !== "" && Number(form.sum_assured) < 0) {
      next.sum_assured = "Sum assured cannot be negative.";
    }
    if (form.premium_amount !== "" && Number(form.premium_amount) < 0) {
      next.premium_amount = "Premium amount cannot be negative.";
    }
    if (form.start_date && form.maturity_date && form.maturity_date < form.start_date) {
      next.maturity_date = "Maturity date cannot be earlier than start date.";
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError("");
    if (!validate()) return;

    const payload = {
      name: form.name.trim(),
      asset_type: form.asset_type,
      symbol: form.symbol.trim() || null,
      platform: form.platform.trim() || null,
      current_price: isUnitBased ? toNumOrNull(form.current_price) : null,
      current_value: !isUnitBased ? toNumOrNull(form.current_value) : null,
      interest_rate: isFD || isOther ? toNumOrNull(form.interest_rate) : null,
      start_date: isFD || isLIC || isOther ? form.start_date || null : null,
      maturity_date: form.maturity_date || null,
      policy_number: isLIC ? form.policy_number.trim() || null : null,
      sum_assured: isLIC ? toNumOrNull(form.sum_assured) : null,
      premium_amount: isLIC ? toNumOrNull(form.premium_amount) : null,
      premium_frequency: isLIC ? form.premium_frequency || null : null,
      status: form.status || "active",
      notes: form.notes.trim() || null,
    };

    setSaving(true);
    try {
      const saved = initial
        ? await api.updateInvestment(initial.id, payload)
        : await api.createInvestment(payload);
      showToast(initial ? "Investment updated." : "Investment added.");
      if (!initial) celebrate("coin");
      onSaved(saved);
    } catch (err) {
      setSubmitError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3 className="modal-title">
            {initial ? "Edit Investment" : "Add Investment"}
          </h3>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        {submitError && <div className="alert-banner alert-error">{submitError}</div>}

        <form onSubmit={handleSubmit}>
          <div className="form-grid">
            <div className="form-group">
              <label className="form-label">Asset Type *</label>
              <select
                className="select"
                value={form.asset_type}
                onChange={(e) => handleChange("asset_type", e.target.value)}
              >
                {ASSET_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="form-group">
              <label className="form-label">Name *</label>
              <input
                className="input"
                placeholder="e.g. Tata Consultancy Services"
                value={form.name}
                onChange={(e) => handleChange("name", e.target.value)}
              />
              {errors.name && <span className="form-error">{errors.name}</span>}
            </div>

            <div className="form-group">
              <label className="form-label">Symbol / Code</label>
              <input
                className="input"
                placeholder="e.g. TCS.NS, BTC, SGB"
                value={form.symbol}
                onChange={(e) => handleChange("symbol", e.target.value)}
              />
            </div>

            <div className="form-group">
              <label className="form-label">
                {isFD ? "Bank / Institution" : isLIC ? "Insurer" : "Broker / Platform"}
              </label>
              <input
                className="input"
                placeholder={
                  isFD ? "e.g. HDFC Bank" : isLIC ? "e.g. LIC of India" : "e.g. Zerodha / Groww"
                }
                value={form.platform}
                onChange={(e) => handleChange("platform", e.target.value)}
              />
            </div>

            {isUnitBased && (
              <div className="form-group">
                <label className="form-label">
                  {form.asset_type === "mutual_fund"
                    ? "Current NAV (₹)"
                    : form.asset_type === "gold"
                    ? "Current Price / gram (₹)"
                    : "Current Price (₹)"}
                </label>
                <input
                  className="input"
                  type="number"
                  step="any"
                  min="0"
                  placeholder="0.00"
                  value={form.current_price}
                  onChange={(e) => handleChange("current_price", e.target.value)}
                />
                {errors.current_price && (
                  <span className="form-error">{errors.current_price}</span>
                )}
              </div>
            )}

            {(isFD || isOther) && (
              <div className="form-group">
                <label className="form-label">Interest Rate (% p.a.)</label>
                <input
                  className="input"
                  type="number"
                  step="0.01"
                  min="0"
                  max="100"
                  placeholder="e.g. 7.25"
                  value={form.interest_rate}
                  onChange={(e) => handleChange("interest_rate", e.target.value)}
                />
                {errors.interest_rate && (
                  <span className="form-error">{errors.interest_rate}</span>
                )}
              </div>
            )}

            {isLIC && (
              <>
                <div className="form-group">
                  <label className="form-label">Policy Number</label>
                  <input
                    className="input"
                    placeholder="e.g. 847291045"
                    value={form.policy_number}
                    onChange={(e) => handleChange("policy_number", e.target.value)}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Premium Amount (₹)</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="e.g. 45000"
                    value={form.premium_amount}
                    onChange={(e) => handleChange("premium_amount", e.target.value)}
                  />
                  {errors.premium_amount && (
                    <span className="form-error">{errors.premium_amount}</span>
                  )}
                </div>
                <div className="form-group">
                  <label className="form-label">Premium Frequency</label>
                  <select
                    className="select"
                    value={form.premium_frequency}
                    onChange={(e) => handleChange("premium_frequency", e.target.value)}
                  >
                    {PREMIUM_FREQUENCIES.map((f) => (
                      <option key={f.value} value={f.value}>
                        {f.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="form-group">
                  <label className="form-label">Sum Assured (₹)</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="e.g. 1000000"
                    value={form.sum_assured}
                    onChange={(e) => handleChange("sum_assured", e.target.value)}
                  />
                  {errors.sum_assured && (
                    <span className="form-error">{errors.sum_assured}</span>
                  )}
                </div>
              </>
            )}

            {(isFD || isLIC || isOther) && (
              <div className="form-group">
                <label className="form-label">Start Date</label>
                <input
                  className="input"
                  type="date"
                  value={form.start_date}
                  onChange={(e) => handleChange("start_date", e.target.value)}
                />
              </div>
            )}

            <div className="form-group">
              <label className="form-label">Expiry / Maturity Date (optional)</label>
              <input
                className="input"
                type="date"
                value={form.maturity_date}
                onChange={(e) => handleChange("maturity_date", e.target.value)}
              />
              {errors.maturity_date && (
                <span className="form-error">{errors.maturity_date}</span>
              )}
            </div>

            {!isUnitBased && (
              <div className="form-group">
                <label className="form-label">
                  {isFD
                    ? "Manual Current Value (₹, optional)"
                    : "Current Value (₹, optional)"}
                </label>
                <input
                  className="input"
                  type="number"
                  step="any"
                  min="0"
                  placeholder={
                    isFD ? "Leave blank for accrued estimate" : "Leave blank to use invested"
                  }
                  value={form.current_value}
                  onChange={(e) => handleChange("current_value", e.target.value)}
                />
                {errors.current_value && (
                  <span className="form-error">{errors.current_value}</span>
                )}
              </div>
            )}

            {initial && (
              <div className="form-group full">
                <label className="form-label">Status</label>
                <div className="segmented-control" role="radiogroup" aria-label="Investment status">
                  {["active", "matured", "closed"].map((st) => (
                    <button
                      key={st}
                      type="button"
                      className={`segmented-btn ${form.status === st ? "active" : ""}`}
                      onClick={() => handleChange("status", st)}
                      style={{ textTransform: "capitalize" }}
                    >
                      {st}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="form-group full">
              <label className="form-label">Notes</label>
              <textarea
                className="textarea"
                rows={2}
                placeholder="Optional notes..."
                value={form.notes}
                onChange={(e) => handleChange("notes", e.target.value)}
              />
            </div>
          </div>

          <div className="modal-footer">
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving..." : initial ? "Save Changes" : "Add Investment"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
