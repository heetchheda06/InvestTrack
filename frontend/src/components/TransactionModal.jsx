import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { api } from "../api/client";
import { TRANSACTION_TYPES, formatINR } from "../utils/format";
import { useToast } from "./ToastContext";

function todayISO() {
  return new Date().toISOString().slice(0, 10);
}

export default function TransactionModal({
  open,
  initial,
  investments = [],
  fixedInvestmentId = null,
  presetType = "buy",
  presetAmount = "",
  onClose,
  onSaved,
}) {
  const { showToast } = useToast();
  const [form, setForm] = useState({
    investment_id: "",
    type: "buy",
    date: todayISO(),
    quantity: "",
    price: "",
    amount: "",
    fees: "0",
    notes: "",
  });
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setErrors({});
    setSubmitError("");
    if (initial) {
      setForm({
        investment_id: String(initial.investment_id),
        type: initial.type,
        date: initial.date,
        quantity: initial.quantity ?? "",
        price: initial.price ?? "",
        amount: initial.amount ?? "",
        fees: initial.fees ?? "0",
        notes: initial.notes || "",
      });
    } else {
      const defaultInvId =
        fixedInvestmentId ?? (investments[0]?.id ? String(investments[0].id) : "");
      setForm({
        investment_id: String(defaultInvId),
        type: presetType || "buy",
        date: todayISO(),
        quantity: "",
        price: "",
        amount: presetAmount !== null && presetAmount !== undefined ? String(presetAmount) : "",
        fees: "0",
        notes: "",
      });
    }
  }, [open, initial, fixedInvestmentId, investments, presetType, presetAmount]);

  if (!open) return null;

  const hasQtyAndPrice = form.quantity !== "" && form.price !== "";
  const computedAmount = hasQtyAndPrice
    ? Math.round(Number(form.quantity) * Number(form.price) * 100) / 100
    : null;

  const handleChange = (field, value) => {
    setForm((prev) => ({ ...prev, [field]: value }));
    if (errors[field]) {
      setErrors((prev) => ({ ...prev, [field]: undefined }));
    }
  };

  const validate = () => {
    const next = {};
    if (!form.investment_id) next.investment_id = "Select an investment.";
    if (!form.date) next.date = "Date is required.";
    if (form.quantity !== "" && Number(form.quantity) <= 0) {
      next.quantity = "Quantity must be greater than 0.";
    }
    if (form.price !== "" && Number(form.price) < 0) {
      next.price = "Price cannot be negative.";
    }
    if (form.fees !== "" && Number(form.fees) < 0) {
      next.fees = "Fees cannot be negative.";
    }
    if (!hasQtyAndPrice) {
      if (form.amount === "" || Number(form.amount) <= 0) {
        next.amount = "Amount > 0 is required when quantity & price are not both set.";
      }
    } else if (computedAmount <= 0) {
      next.amount = "Computed amount (quantity x price) must be greater than 0.";
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError("");
    if (!validate()) return;

    const payload = {
      investment_id: Number(form.investment_id),
      type: form.type,
      date: form.date,
      quantity: form.quantity === "" ? null : Number(form.quantity),
      price: form.price === "" ? null : Number(form.price),
      amount: hasQtyAndPrice ? computedAmount : Number(form.amount),
      fees: form.fees === "" ? 0 : Number(form.fees),
      notes: form.notes.trim() || null,
    };

    setSaving(true);
    try {
      const saved = initial
        ? await api.updateTransaction(initial.id, payload)
        : await api.createTransaction(payload);
      showToast(initial ? "Transaction updated." : "Transaction recorded.");
      onSaved(saved);
    } catch (err) {
      setSubmitError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return createPortal(
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3 className="modal-title">
            {initial ? "Edit Transaction" : "Add Transaction"}
          </h3>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="modal-form">
          <div className="modal-body">
            {submitError && <div className="alert-banner alert-error">{submitError}</div>}
            <div className="form-grid">
            {!fixedInvestmentId && (
              <div className="form-group full">
                <label className="form-label">Investment *</label>
                <select
                  className="select"
                  value={form.investment_id}
                  onChange={(e) => handleChange("investment_id", e.target.value)}
                >
                  <option value="">Select investment...</option>
                  {investments.map((inv) => (
                    <option key={inv.id} value={inv.id}>
                      {inv.name}
                    </option>
                  ))}
                </select>
                {errors.investment_id && (
                  <span className="form-error">{errors.investment_id}</span>
                )}
              </div>
            )}

            <div className="form-group">
              <label className="form-label">Type *</label>
              <select
                className="select"
                value={form.type}
                onChange={(e) => handleChange("type", e.target.value)}
              >
                {TRANSACTION_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label} ({t.direction})
                  </option>
                ))}
              </select>
            </div>

            <div className="form-group">
              <label className="form-label">Date *</label>
              <input
                className="input"
                type="date"
                value={form.date}
                onChange={(e) => handleChange("date", e.target.value)}
              />
              {errors.date && <span className="form-error">{errors.date}</span>}
            </div>

            <div className="form-group">
              <label className="form-label">Quantity / Units</label>
              <input
                className="input"
                type="number"
                step="any"
                min="0"
                placeholder="Optional"
                value={form.quantity}
                onChange={(e) => handleChange("quantity", e.target.value)}
              />
              {errors.quantity && <span className="form-error">{errors.quantity}</span>}
            </div>

            <div className="form-group">
              <label className="form-label">Price per Unit (₹)</label>
              <input
                className="input"
                type="number"
                step="any"
                min="0"
                placeholder="Optional"
                value={form.price}
                onChange={(e) => handleChange("price", e.target.value)}
              />
              {errors.price && <span className="form-error">{errors.price}</span>}
            </div>

            <div className="form-group">
              <label className="form-label">
                Amount (₹) {hasQtyAndPrice ? "(Auto: Qty × Price)" : "*"}
              </label>
              <input
                className="input"
                type="number"
                step="any"
                min="0"
                disabled={hasQtyAndPrice}
                placeholder={hasQtyAndPrice ? formatINR(computedAmount) : "0.00"}
                value={hasQtyAndPrice ? computedAmount : form.amount}
                onChange={(e) => handleChange("amount", e.target.value)}
              />
              {errors.amount && <span className="form-error">{errors.amount}</span>}
            </div>

            <div className="form-group">
              <label className="form-label">Fees / Brokerage (₹)</label>
              <input
                className="input"
                type="number"
                step="any"
                min="0"
                placeholder="0"
                value={form.fees}
                onChange={(e) => handleChange("fees", e.target.value)}
              />
              {errors.fees && <span className="form-error">{errors.fees}</span>}
            </div>

            <div className="form-group full">
              <label className="form-label">Notes</label>
              <input
                className="input"
                placeholder="Optional notes..."
                value={form.notes}
                onChange={(e) => handleChange("notes", e.target.value)}
              />
            </div>
            </div>
          </div>

          <div className="modal-footer">
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving..." : initial ? "Save Changes" : "Add Transaction"}
            </button>
          </div>
        </form>
      </div>
    </div>,
    document.body
  );
}
