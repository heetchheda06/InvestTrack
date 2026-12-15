import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, ChevronDown, ChevronUp, X } from "lucide-react";
import { api } from "../api/client";
import {
  ASSET_TYPES,
  FD_CALC_METHODS,
  FD_COMPOUNDING_OPTIONS,
  FD_DAY_COUNT_OPTIONS,
  FD_ROUNDING_OPTIONS,
  PREMIUM_FREQUENCIES,
  SIP_STATUS_OPTIONS,
  addTenureToDate,
  computeFdMaturityClient,
  daysBetweenISO,
  diffDatesToTenure,
  formatDate,
  formatTenureVerbose,
  getInvestmentTenureParts,
  normalizeTenure,
  pnlClass,
  todayIST,
} from "../utils/format";
import { Amount, MASKED_AMOUNT, Percent as PercentValue } from "./Amount";
import { usePrivacy } from "../context/PrivacyContext";
import { useToast } from "./ToastContext";
import { useScene } from "../context/SceneContext";

export const ASSET_FIELD_CONFIG = {
  stock_etf: {
    fields: [
      "name",
      "symbol",
      "platform",
      "stock_quantity",
      "stock_avg_price",
      "current_price",
      "stock_purchase_date",
      "notes",
    ],
    showExpiryDate: false,
    showMaturingStatus: false,
  },
  mutual_fund: {
    fields: [
      "name",
      "symbol",
      "platform",
      "folio_number",
      "invested_amount",
      "current_value",
      "sip_status",
      "units_held_manual",
      "current_price",
      "notes",
    ],
    showExpiryDate: false,
    showMaturingStatus: false,
  },
  fd: {
    fields: [
      "name",
      "platform",
      "fd_number",
      "principal_amount",
      "interest_rate",
      "tenure",
      "start_date",
      "maturity_date",
      "compounding_frequency",
      "fd_calc_method",
      "maturity_amount",
      "tds_note",
      "notes",
    ],
    showExpiryDate: false,
    showMaturingStatus: true,
  },
  lic: {
    fields: [
      "name",
      "platform",
      "policy_number",
      "sum_assured",
      "premium_amount",
      "premium_frequency",
      "start_date",
      "current_value",
      "maturity_date",
      "notes",
    ],
    showExpiryDate: true,
    showMaturingStatus: true,
  },
  other: {
    fields: [
      "name",
      "platform",
      "start_date",
      "current_value",
      "maturity_date",
      "notes",
    ],
    showExpiryDate: true,
    showMaturingStatus: true,
  },
};

function todayISO() {
  return todayIST();
}

const EMPTY_FORM = {
  name: "",
  asset_type: "stock_etf",
  symbol: "",
  platform: "",
  current_price: "",
  current_value: "",
  interest_rate: "",
  start_date: todayISO(),
  maturity_date: "",
  // Stock opening buy
  stock_quantity: "",
  stock_avg_price: "",
  stock_purchase_date: todayISO(),
  // Mutual fund fields
  folio_number: "",
  invested_amount: "",
  sip_status: "active",
  sip_amount: "",
  sip_frequency: "monthly",
  sip_day: "5",
  sip_start_date: todayISO(),
  sip_end_date: "",
  sip_stop_date: "",
  units_held_manual: "",
  // FD fields
  fd_number: "",
  principal_amount: "",
  tenure_years: "1",
  tenure_months: "0",
  tenure_days: "0",
  compounding_frequency: "quarterly",
  fd_calc_method: "bank_style",
  fd_day_count_basis: "365",
  fd_rounding_mode: "nearest",
  maturity_amount: "",
  maturity_amount_is_manual: false,
  tds_note: "",
  // LIC fields
  policy_number: "",
  sum_assured: "",
  premium_amount: "",
  premium_frequency: "yearly",
  premium_due_months: {},
  premium_due_day: "",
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
  const { amountsVisible } = usePrivacy();
  const [form, setForm] = useState(EMPTY_FORM);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState("");
  const [saving, setSaving] = useState(false);
  const [matDateTouched, setMatDateTouched] = useState(false);
  const [tenureHint, setTenureHint] = useState("");
  const [showFormula, setShowFormula] = useState(false);
  const [showAdvancedFd, setShowAdvancedFd] = useState(false);
  const [pendingConfirm, setPendingConfirm] = useState(null);

  useEffect(() => {
    if (!open) return;
    setErrors({});
    setSubmitError("");
    setTenureHint("");
    setShowFormula(false);
    setShowAdvancedFd(false);
    setPendingConfirm(null);
    if (initial) {
      const tParts = getInvestmentTenureParts(initial);
      const calcMatFromStart =
        initial.start_date && (tParts.years + tParts.months + tParts.days > 0)
          ? addTenureToDate(initial.start_date, tParts.years, tParts.months, tParts.days)
          : "";
      setMatDateTouched(
        Boolean(initial.maturity_date && calcMatFromStart && initial.maturity_date !== calcMatFromStart)
      );
      setForm({
        ...EMPTY_FORM,
        name: initial.name || "",
        asset_type: initial.asset_type || "stock_etf",
        symbol: initial.symbol || "",
        platform: initial.platform || "",
        current_price: initial.current_price ?? "",
        current_value:
          initial.current_value ??
          (initial.asset_type === "mutual_fund"
            ? initial.metrics?.current_value ?? ""
            : ""),
        interest_rate: initial.interest_rate ?? "",
        start_date: initial.start_date || todayISO(),
        maturity_date: initial.asset_type === "stock_etf" ? "" : initial.maturity_date || "",
        stock_quantity:
          initial.asset_type === "stock_etf"
            ? String(initial.metrics?.units_held ?? 0)
            : "",
        stock_avg_price:
          initial.asset_type === "stock_etf"
            ? String(initial.metrics?.average_buy_price ?? initial.metrics?.avg_buy_price ?? 0)
            : "",
        stock_purchase_date: initial.start_date || todayISO(),
        folio_number: initial.folio_number || "",
        invested_amount:
          initial.invested_amount ??
          (initial.asset_type === "mutual_fund"
            ? initial.metrics?.total_invested ?? ""
            : ""),
        sip_status: initial.sip_status || "none",
        sip_amount: initial.sip_amount ?? "",
        sip_frequency: initial.sip_frequency || "monthly",
        sip_day: initial.sip_day ?? "5",
        sip_start_date: initial.sip_start_date || "",
        sip_end_date: initial.sip_end_date || "",
        sip_stop_date: initial.sip_stop_date || "",
        units_held_manual: initial.units_held_manual ?? "",
        fd_number: initial.fd_number || "",
        principal_amount:
          initial.principal_amount ??
          (initial.asset_type === "fd" ? initial.metrics?.total_invested ?? "" : ""),
        tenure_years: String(tParts.years),
        tenure_months: String(tParts.months),
        tenure_days: String(tParts.days),
        compounding_frequency: initial.compounding_frequency || "quarterly",
        fd_calc_method: initial.fd_calc_method || "standard",
        fd_day_count_basis: initial.fd_day_count_basis || "365",
        fd_rounding_mode: initial.fd_rounding_mode || (initial.fd_calc_method === "bank_style" ? "nearest" : "none"),
        maturity_amount: initial.maturity_amount ?? "",
        maturity_amount_is_manual: Boolean(initial.maturity_amount_is_manual),
        tds_note: initial.tds_note || "",
        policy_number: initial.policy_number || "",
        sum_assured: initial.sum_assured ?? "",
        premium_amount: initial.premium_amount ?? "",
        premium_frequency: initial.premium_frequency || "yearly",
        premium_due_months: (() => {
          if (initial.metrics?.premium_due_months) return initial.metrics.premium_due_months;
          if (initial.premium_due_months_json) {
            try { return JSON.parse(initial.premium_due_months_json); } catch { return {}; }
          }
          return {};
        })(),
        premium_due_day: initial.premium_due_day ?? initial.metrics?.premium_due_day ?? "",
        status: initial.status || "active",
        notes: initial.notes || "",
      });
    } else {
      setMatDateTouched(false);
      const isDefaultFd = (defaultAssetType || "stock_etf") === "fd";
      setForm({
        ...EMPTY_FORM,
        asset_type: defaultAssetType || "stock_etf",
        start_date: isDefaultFd ? "" : todayISO(),
        tenure_years: isDefaultFd ? "0" : "1",
        tenure_months: "0",
        tenure_days: "0",
        stock_purchase_date: todayISO(),
        sip_start_date: todayISO(),
      });
    }
  }, [open, initial, defaultAssetType]);

  const isStock = form.asset_type === "stock_etf";
  const isMF = form.asset_type === "mutual_fund";
  const isFD = form.asset_type === "fd";
  const isLIC = form.asset_type === "lic";
  const isOther = form.asset_type === "other";
  const fieldCfg = ASSET_FIELD_CONFIG[form.asset_type] || ASSET_FIELD_CONFIG.other;

  const fdCalc = useMemo(() => {
    if (!isFD) return null;
    return computeFdMaturityClient({
      principal: form.principal_amount,
      rate: form.interest_rate,
      tenureYears: form.tenure_years,
      tenureMonths: form.tenure_months,
      tenureDays: form.tenure_days,
      startDate: form.start_date,
      maturityDate: matDateTouched ? form.maturity_date : "",
      compounding: form.compounding_frequency || "quarterly",
      calcMethod: form.fd_calc_method || "bank_style",
      dayCountBasis: form.fd_day_count_basis || "365",
      roundingMode: form.fd_rounding_mode || null,
    });
  }, [
    isFD,
    form.principal_amount,
    form.interest_rate,
    form.tenure_years,
    form.tenure_months,
    form.tenure_days,
    form.start_date,
    form.maturity_date,
    matDateTouched,
    form.compounding_frequency,
    form.fd_calc_method,
    form.fd_day_count_basis,
    form.fd_rounding_mode,
  ]);

  useEffect(() => {
    if (!open || !isFD || matDateTouched) return;
    if (fdCalc?.calculatedMaturityDate) {
      setForm((prev) => ({ ...prev, maturity_date: fdCalc.calculatedMaturityDate }));
    }
  }, [open, isFD, matDateTouched, fdCalc?.calculatedMaturityDate]);

  if (!open) return null;

  const handleChange = (field, value) => {
    setForm((prev) => ({ ...prev, [field]: value }));
    if (errors[field]) {
      setErrors((prev) => ({ ...prev, [field]: undefined }));
    }
  };

  const handleTenurePartChange = (field, rawVal) => {
    setMatDateTouched(false);
    if (errors.tenure) {
      setErrors((prev) => ({ ...prev, tenure: undefined }));
    }
    if (rawVal === "") {
      setForm((prev) => ({ ...prev, [field]: "" }));
      setTenureHint("");
      return;
    }
    const num = Math.max(0, Math.floor(Number(rawVal) || 0));
    const nextRaw = {
      tenure_years: field === "tenure_years" ? num : Number(form.tenure_years || 0),
      tenure_months: field === "tenure_months" ? num : Number(form.tenure_months || 0),
      tenure_days: field === "tenure_days" ? num : Number(form.tenure_days || 0),
    };
    const norm = normalizeTenure(
      nextRaw.tenure_years,
      nextRaw.tenure_months,
      nextRaw.tenure_days
    );
    setForm((prev) => ({
      ...prev,
      tenure_years: String(norm.years),
      tenure_months: String(norm.months),
      tenure_days: String(norm.days),
    }));
    setTenureHint(norm.hint);
  };

  const handleMaturityDateManualChange = (newDate) => {
    setMatDateTouched(true);
    setTenureHint("");
    setForm((prev) => {
      const updated = { ...prev, maturity_date: newDate };
      if (isFD && prev.start_date && newDate && newDate > prev.start_date) {
        const diff = diffDatesToTenure(prev.start_date, newDate);
        updated.tenure_years = String(diff.years);
        updated.tenure_months = String(diff.months);
        updated.tenure_days = String(diff.days);
      }
      return updated;
    });
    if (errors.maturity_date || errors.tenure) {
      setErrors((prev) => ({ ...prev, maturity_date: undefined, tenure: undefined }));
    }
  };

  // Stock live preview
  const stockQty = Number(form.stock_quantity || 0);
  const stockAvg = Number(form.stock_avg_price || 0);
  const stockCurr = Number(form.current_price || 0);
  const stockInvested = stockQty * stockAvg;
  const stockValue = stockQty * stockCurr;
  const stockPnl = stockValue - stockInvested;
  const stockReturnPct = stockInvested > 0 ? (stockPnl / stockInvested) * 100 : 0;

  // MF live preview
  const mfInvested = Number(form.invested_amount || 0);
  const mfCurrent = Number(form.current_value || 0);
  const mfPnl = mfCurrent - mfInvested;
  const mfReturnPct = mfInvested > 0 ? (mfPnl / mfInvested) * 100 : 0;

  const validate = () => {
    const next = {};
    if (!form.name.trim()) {
      next.name = isMF ? "Fund Name is required." : "Name is required.";
    }
    if (isStock) {
      if (form.stock_quantity === "" || Number(form.stock_quantity) <= 0) {
        next.stock_quantity = "Quantity must be greater than 0.";
      }
      if (form.stock_avg_price === "" || Number(form.stock_avg_price) < 0) {
        next.stock_avg_price = "Average Buy Price (₹) is required.";
      }
      if (form.current_price === "" || Number(form.current_price) < 0) {
        next.current_price = "Current Price (₹) is required.";
      }
    } else if (form.current_price !== "" && Number(form.current_price) < 0) {
      next.current_price = "Price cannot be negative.";
    }
    if (isMF) {
      if (form.invested_amount === "" || Number(form.invested_amount) < 0) {
        next.invested_amount = "Total Invested Amount (₹) is required.";
      }
      if (form.current_value === "" || Number(form.current_value) < 0) {
        next.current_value = "Current Amount (₹) is required.";
      }
      if (form.sip_status === "active") {
        if (form.sip_amount === "" || Number(form.sip_amount) <= 0) {
          next.sip_amount = "SIP Amount > 0 is required for an active SIP.";
        }
        if (form.sip_day !== "" && (Number(form.sip_day) < 1 || Number(form.sip_day) > 31)) {
          next.sip_day = "SIP Date must be between 1 and 31.";
        }
      }
      if (form.sip_start_date && form.sip_end_date && form.sip_end_date < form.sip_start_date) {
        next.sip_end_date = "SIP end date cannot be earlier than start date.";
      }
    }
    if (isFD) {
      if (form.principal_amount === "" || Number(form.principal_amount) <= 0) {
        next.principal_amount = "Principal Amount > 0 is required.";
      }
      if (form.interest_rate === "" || Number(form.interest_rate) < 0 || Number(form.interest_rate) > 100) {
        next.interest_rate = "Interest rate must be between 0 and 100.";
      }
      if (!form.maturity_date) {
        next.maturity_date = "Maturity Date is required.";
      } else if (form.start_date && form.maturity_date <= form.start_date) {
        next.maturity_date = "Maturity date must be after start date.";
      }
    }
    if (!isFD && form.current_value !== "" && Number(form.current_value) < 0) {
      next.current_value = "Value cannot be negative.";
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

  const executeSave = async (skipConfirm = false) => {
    setSubmitError("");
    if (!validate()) return;

    const oldQty = Number(initial?.metrics?.units_held ?? 0);
    const oldAvg = Number(initial?.metrics?.average_buy_price ?? initial?.metrics?.avg_buy_price ?? 0);
    const newQty = Number(form.stock_quantity || 0);
    const newAvg = Number(form.stock_avg_price || 0);
    const holdingChanged =
      Boolean(initial) &&
      isStock &&
      (Math.abs(newQty - oldQty) > 1e-6 || Math.abs(newAvg - oldAvg) > 1e-4);

    if (holdingChanged && !skipConfirm) {
      const avgLabel = amountsVisible ? `₹${newAvg.toLocaleString("en-IN")}` : MASKED_AMOUNT;
      setPendingConfirm({
        message: `This will update your holding from ${oldQty} to ${newQty} shares at an average of ${avgLabel}. Continue?`,
      });
      return;
    }
    setPendingConfirm(null);

    const payload = {
      name: form.name.trim(),
      asset_type: form.asset_type,
      symbol: isStock || isMF ? form.symbol.trim() || null : null,
      platform: form.platform.trim() || null,
      current_price: isStock || isMF ? toNumOrNull(form.current_price) : null,
      current_value:
        isMF || isLIC || isOther ? toNumOrNull(form.current_value) : null,
      interest_rate: isFD || isOther ? toNumOrNull(form.interest_rate) : null,
      start_date:
        isFD || isLIC || isOther
          ? form.start_date || null
          : isStock
          ? form.stock_purchase_date || null
          : null,
      maturity_date: fieldCfg.showExpiryDate || isFD ? form.maturity_date || null : null,
      // MF fields
      folio_number: isMF ? form.folio_number.trim() || null : null,
      invested_amount: isMF ? toNumOrNull(form.invested_amount) : null,
      sip_status: isMF ? form.sip_status : null,
      sip_amount:
        isMF && (form.sip_status === "active" || form.sip_status === "stopped")
          ? toNumOrNull(form.sip_amount)
          : null,
      sip_frequency: isMF && form.sip_status === "active" ? form.sip_frequency || "monthly" : null,
      sip_day: isMF && form.sip_status === "active" ? toNumOrNull(form.sip_day) : null,
      sip_start_date: isMF && form.sip_status === "active" ? form.sip_start_date || null : null,
      sip_end_date: isMF && form.sip_status === "active" ? form.sip_end_date || null : null,
      sip_stop_date: isMF && form.sip_status === "stopped" ? form.sip_stop_date || null : null,
      units_held_manual: isMF ? toNumOrNull(form.units_held_manual) : null,
      // FD fields
      fd_number: isFD ? form.fd_number.trim() || null : null,
      principal_amount: isFD ? toNumOrNull(form.principal_amount) : null,
      tenure_years:
        isFD && Number(form.tenure_years || 0) + Number(form.tenure_months || 0) + Number(form.tenure_days || 0) > 0
          ? Number(form.tenure_years || 0)
          : null,
      tenure_months:
        isFD && Number(form.tenure_years || 0) + Number(form.tenure_months || 0) + Number(form.tenure_days || 0) > 0
          ? Number(form.tenure_months || 0)
          : null,
      tenure_days:
        isFD && Number(form.tenure_years || 0) + Number(form.tenure_months || 0) + Number(form.tenure_days || 0) > 0
          ? Number(form.tenure_days || 0)
          : null,
      compounding_frequency: isFD ? form.compounding_frequency : null,
      fd_calc_method: isFD ? form.fd_calc_method || "bank_style" : null,
      fd_day_count_basis: isFD ? form.fd_day_count_basis || "365" : null,
      fd_rounding_mode: isFD ? form.fd_rounding_mode || "nearest" : null,
      maturity_amount: isFD
        ? form.maturity_amount_is_manual
          ? toNumOrNull(form.maturity_amount)
          : fdCalc?.maturityAmount ?? null
        : null,
      maturity_amount_is_manual: isFD ? Boolean(form.maturity_amount_is_manual) : false,
      tds_note: isFD ? form.tds_note.trim() || null : null,
      // LIC fields
      policy_number: isLIC ? form.policy_number.trim() || null : null,
      sum_assured: isLIC ? toNumOrNull(form.sum_assured) : null,
      premium_amount: isLIC ? toNumOrNull(form.premium_amount) : null,
      premium_frequency: isLIC ? form.premium_frequency || null : null,
      premium_due_months_json:
        isLIC && form.premium_due_months && Object.keys(form.premium_due_months).length > 0
          ? JSON.stringify(form.premium_due_months)
          : null,
      premium_due_day: isLIC ? toNumOrNull(form.premium_due_day) : null,
      status: isStock
        ? newQty <= 0
          ? "closed"
          : "active"
        : fieldCfg.showMaturingStatus
        ? form.status || "active"
        : "active",
      notes: form.notes.trim() || null,
    };

    setSaving(true);
    try {
      const saved = initial
        ? await api.updateInvestment(initial.id, payload)
        : await api.createInvestment(payload);

      if (holdingChanged) {
        const adjDate = todayISO();
        const oldTotal = oldQty * oldAvg;
        const newTotal = newQty * newAvg;
        if (newQty > oldQty && newTotal >= oldTotal - 1e-4) {
          const diffQty = Math.round((newQty - oldQty) * 1e6) / 1e6;
          const diffAmt = Math.max(0, Math.round((newTotal - oldTotal) * 100) / 100);
          await api.createTransaction({
            investment_id: saved.id,
            type: "buy",
            date: adjDate,
            quantity: diffQty,
            price: diffQty > 0 ? Math.round((diffAmt / diffQty) * 10000) / 10000 : newAvg,
            amount: diffAmt,
            fees: 0,
            notes: "Holding adjustment",
          });
        } else {
          if (oldQty > 0) {
            await api.createTransaction({
              investment_id: saved.id,
              type: "sell",
              date: adjDate,
              quantity: oldQty,
              price: oldAvg,
              amount: Math.round(oldQty * oldAvg * 100) / 100,
              fees: 0,
              notes: "Holding adjustment (re-cost)",
            });
          }
          if (newQty > 0) {
            await api.createTransaction({
              investment_id: saved.id,
              type: "buy",
              date: adjDate,
              quantity: newQty,
              price: newAvg,
              amount: Math.round(newQty * newAvg * 100) / 100,
              fees: 0,
              notes: "Holding adjustment (re-cost)",
            });
          }
        }
      }

      // Create opening transaction on add so Dashboard monthly chart & history stay consistent
      if (!initial) {
        if (isStock && Number(form.stock_quantity) > 0 && form.stock_avg_price !== "") {
          await api.createTransaction({
            investment_id: saved.id,
            type: "buy",
            date: form.stock_purchase_date || todayISO(),
            quantity: Number(form.stock_quantity),
            price: Number(form.stock_avg_price),
            amount: Math.round(Number(form.stock_quantity) * Number(form.stock_avg_price) * 100) / 100,
            fees: 0,
            notes: "Opening position",
          });
        } else if (isMF && Number(form.invested_amount) > 0) {
          await api.createTransaction({
            investment_id: saved.id,
            type: form.sip_status === "none" ? "buy" : "sip",
            date: form.sip_start_date || todayISO(),
            amount: Number(form.invested_amount),
            fees: 0,
            notes: form.sip_status === "none" ? "Initial lump sum" : "Total invested at setup",
          });
        } else if (isFD && form.start_date && Number(form.principal_amount) > 0) {
          await api.createTransaction({
            investment_id: saved.id,
            type: "deposit",
            date: form.start_date,
            amount: Number(form.principal_amount),
            fees: 0,
            notes: `FD deposit @ ${form.interest_rate}%`,
          });
        }
      }

      showToast(initial ? "Investment updated." : "Investment added.");
      if (!initial) celebrate("coin");
      onSaved(saved);
    } catch (err) {
      setSubmitError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    executeSave(false);
  };

  return createPortal(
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

        <form onSubmit={handleSubmit} className="modal-form">
          <div className="modal-body">
            {submitError && <div className="alert-banner alert-error">{submitError}</div>}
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
              <label className="form-label">
                {isMF ? "Fund Name *" : "Name *"}
              </label>
              <input
                className="input"
                placeholder={
                  isMF
                    ? "e.g. Parag Parikh Flexi Cap Fund"
                    : isFD
                    ? "e.g. HDFC Bank 1-Year FD"
                    : "e.g. Tata Consultancy Services"
                }
                value={form.name}
                onChange={(e) => handleChange("name", e.target.value)}
              />
              {errors.name && <span className="form-error">{errors.name}</span>}
            </div>

            {(isStock || isMF) && (
              <div className="form-group">
                <label className="form-label">Symbol / Code</label>
                <input
                  className="input"
                  placeholder={isMF ? "e.g. PPFCF-DG" : "e.g. TCS.NS"}
                  value={form.symbol}
                  onChange={(e) => handleChange("symbol", e.target.value)}
                />
              </div>
            )}

            <div className="form-group">
              <label className="form-label">
                {isFD
                  ? "Bank / Institution"
                  : isLIC
                  ? "Insurer"
                  : isMF
                  ? "AMC / Platform"
                  : "Broker / Platform"}
              </label>
              <input
                className="input"
                placeholder={
                  isFD
                    ? "e.g. HDFC Bank"
                    : isLIC
                    ? "e.g. LIC of India"
                    : isMF
                    ? "e.g. Groww / Zerodha Coin / PPFAS"
                    : "e.g. Zerodha Kite"
                }
                value={form.platform}
                onChange={(e) => handleChange("platform", e.target.value)}
              />
            </div>

            {/* STOCKS & ETFs */}
            {isStock && (
              <>
                <div className="form-group">
                  <label className="form-label">Quantity (number of shares) *</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="e.g. 50"
                    value={form.stock_quantity}
                    onChange={(e) => handleChange("stock_quantity", e.target.value)}
                  />
                  {errors.stock_quantity && (
                    <span className="form-error">{errors.stock_quantity}</span>
                  )}
                </div>
                <div className="form-group">
                  <label className="form-label">Average Buy Price (₹) *</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="e.g. 350.00"
                    value={form.stock_avg_price}
                    onChange={(e) => handleChange("stock_avg_price", e.target.value)}
                  />
                  {errors.stock_avg_price && (
                    <span className="form-error">{errors.stock_avg_price}</span>
                  )}
                </div>
                <div className="form-group">
                  <label className="form-label">Current Price (₹) *</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="e.g. 390.00"
                    value={form.current_price}
                    onChange={(e) => handleChange("current_price", e.target.value)}
                  />
                  {errors.current_price && (
                    <span className="form-error">{errors.current_price}</span>
                  )}
                </div>
                <div className="form-group">
                  <label className="form-label">Purchase Date</label>
                  <input
                    className="input"
                    type="date"
                    value={form.stock_purchase_date}
                    onChange={(e) => handleChange("stock_purchase_date", e.target.value)}
                  />
                </div>
                {stockQty > 0 && (
                  <div
                    className="form-group full"
                    style={{
                      padding: "0.85rem 1rem",
                      borderRadius: "var(--radius-sm)",
                      background: "var(--surface-2)",
                      border: "1px solid var(--border)",
                    }}
                  >
                    <div style={{ fontSize: "0.75rem", fontWeight: 700, textTransform: "uppercase", color: "var(--text-muted)", marginBottom: "0.4rem" }}>
                      Live Preview
                    </div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "1rem", fontSize: "0.9rem" }}>
                      <span>Invested: <strong className="tabular-nums"><Amount value={stockInvested} /></strong></span>
                      <span>Current Value: <strong className="tabular-nums"><Amount value={stockValue} /></strong></span>
                      <span className={pnlClass(stockPnl)}>
                        Profit / Loss: <strong className="tabular-nums"><Amount value={stockPnl} signed /></strong> (<PercentValue value={stockReturnPct} signed />)
                      </span>
                    </div>
                  </div>
                )}
              </>
            )}

            {/* MUTUAL FUNDS */}
            {isMF && (
              <>
                <div className="form-group">
                  <label className="form-label">Folio Number (optional)</label>
                  <input
                    className="input"
                    placeholder="e.g. 10482910/44"
                    value={form.folio_number}
                    onChange={(e) => handleChange("folio_number", e.target.value)}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Total Invested Amount (₹) *</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="e.g. 90000"
                    value={form.invested_amount}
                    onChange={(e) => handleChange("invested_amount", e.target.value)}
                  />
                  {errors.invested_amount && (
                    <span className="form-error">{errors.invested_amount}</span>
                  )}
                </div>
                <div className="form-group">
                  <label className="form-label">Current Amount / Value (₹) *</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="e.g. 101450"
                    value={form.current_value}
                    onChange={(e) => handleChange("current_value", e.target.value)}
                  />
                  {errors.current_value && (
                    <span className="form-error">{errors.current_value}</span>
                  )}
                </div>

                <div className="form-group full">
                  <label className="form-label">SIP Status *</label>
                  <div className="segmented-control" role="radiogroup" aria-label="SIP Status">
                    {SIP_STATUS_OPTIONS.map((opt) => (
                      <button
                        key={opt.value}
                        type="button"
                        className={`segmented-btn ${form.sip_status === opt.value ? "active" : ""}`}
                        onClick={() => handleChange("sip_status", opt.value)}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                {form.sip_status === "active" && (
                  <>
                    <div className="form-group">
                      <label className="form-label">SIP Amount (₹) *</label>
                      <input
                        className="input"
                        type="number"
                        step="any"
                        min="0"
                        placeholder="e.g. 15000"
                        value={form.sip_amount}
                        onChange={(e) => handleChange("sip_amount", e.target.value)}
                      />
                      {errors.sip_amount && (
                        <span className="form-error">{errors.sip_amount}</span>
                      )}
                    </div>
                    <div className="form-group">
                      <label className="form-label">SIP Frequency</label>
                      <select
                        className="select"
                        value={form.sip_frequency}
                        onChange={(e) => handleChange("sip_frequency", e.target.value)}
                      >
                        {PREMIUM_FREQUENCIES.filter((f) => f.value !== "single").map((f) => (
                          <option key={f.value} value={f.value}>
                            {f.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="form-group">
                      <label className="form-label">SIP Date (Day of Month)</label>
                      <input
                        className="input"
                        type="number"
                        min="1"
                        max="31"
                        placeholder="e.g. 5"
                        value={form.sip_day}
                        onChange={(e) => handleChange("sip_day", e.target.value)}
                      />
                      {errors.sip_day && <span className="form-error">{errors.sip_day}</span>}
                    </div>
                    <div className="form-group">
                      <label className="form-label">SIP Start Date</label>
                      <input
                        className="input"
                        type="date"
                        value={form.sip_start_date}
                        onChange={(e) => handleChange("sip_start_date", e.target.value)}
                      />
                    </div>
                    <div className="form-group">
                      <label className="form-label">SIP End Date (optional)</label>
                      <input
                        className="input"
                        type="date"
                        value={form.sip_end_date}
                        onChange={(e) => handleChange("sip_end_date", e.target.value)}
                      />
                      {errors.sip_end_date && (
                        <span className="form-error">{errors.sip_end_date}</span>
                      )}
                    </div>
                  </>
                )}

                {form.sip_status === "stopped" && (
                  <>
                    <div className="form-group">
                      <label className="form-label">Stop Date (optional)</label>
                      <input
                        className="input"
                        type="date"
                        value={form.sip_stop_date}
                        onChange={(e) => handleChange("sip_stop_date", e.target.value)}
                      />
                    </div>
                    <div className="form-group">
                      <label className="form-label">Last SIP Amount (₹)</label>
                      <input
                        className="input"
                        type="number"
                        step="any"
                        min="0"
                        placeholder="e.g. 10000"
                        value={form.sip_amount}
                        onChange={(e) => handleChange("sip_amount", e.target.value)}
                      />
                    </div>
                  </>
                )}

                <div className="form-group">
                  <label className="form-label">Units Held (optional)</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="Optional"
                    value={form.units_held_manual}
                    onChange={(e) => handleChange("units_held_manual", e.target.value)}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Current NAV (₹, optional)</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="Optional"
                    value={form.current_price}
                    onChange={(e) => handleChange("current_price", e.target.value)}
                  />
                </div>

                {(form.invested_amount !== "" || form.current_value !== "") && (
                  <div
                    className="form-group full"
                    style={{
                      padding: "0.85rem 1rem",
                      borderRadius: "var(--radius-sm)",
                      background: "var(--surface-2)",
                      border: "1px solid var(--border)",
                    }}
                  >
                    <div style={{ fontSize: "0.75rem", fontWeight: 700, textTransform: "uppercase", color: "var(--text-muted)", marginBottom: "0.4rem" }}>
                      Live Preview
                    </div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "1rem", fontSize: "0.95rem" }}>
                      <span className={pnlClass(mfPnl)}>
                        Gain / Loss: <strong className="tabular-nums"><Amount value={mfPnl} signed /></strong>
                      </span>
                      <span className={pnlClass(mfReturnPct)}>
                        Return: <strong className="tabular-nums"><PercentValue value={mfReturnPct} signed /></strong>
                      </span>
                    </div>
                  </div>
                )}
              </>
            )}

            {/* FIXED DEPOSITS */}
            {isFD && (
              <>
                <div className="form-group">
                  <label className="form-label">FD Number (optional)</label>
                  <input
                    className="input"
                    placeholder="e.g. FD-5030091827"
                    value={form.fd_number}
                    onChange={(e) => handleChange("fd_number", e.target.value)}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Principal Amount (₹) *</label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="e.g. 200000"
                    value={form.principal_amount}
                    onChange={(e) => handleChange("principal_amount", e.target.value)}
                  />
                  {errors.principal_amount && (
                    <span className="form-error">{errors.principal_amount}</span>
                  )}
                </div>
                <div className="form-group">
                  <label className="form-label">Interest Rate (% p.a.) *</label>
                  <input
                    className="input"
                    type="number"
                    step="0.01"
                    min="0"
                    max="100"
                    placeholder="e.g. 7.0"
                    value={form.interest_rate}
                    onChange={(e) => handleChange("interest_rate", e.target.value)}
                  />
                  {errors.interest_rate && (
                    <span className="form-error">{errors.interest_rate}</span>
                  )}
                </div>
                <div className="form-group full">
                  <label className="form-label">Tenure (optional)</label>
                  <div className="tenure-grid">
                    <div className="tenure-field">
                      <label className="tenure-label" htmlFor="fd-tenure-years">
                        Years
                      </label>
                      <input
                        id="fd-tenure-years"
                        className="input tenure-input"
                        type="number"
                        inputMode="numeric"
                        min="0"
                        max="30"
                        step="1"
                        placeholder="0"
                        aria-label="Years (0-30)"
                        title="Years (0–30)"
                        value={form.tenure_years}
                        onChange={(e) => handleTenurePartChange("tenure_years", e.target.value)}
                      />
                    </div>
                    <div className="tenure-field">
                      <label className="tenure-label" htmlFor="fd-tenure-months">
                        Months
                      </label>
                      <input
                        id="fd-tenure-months"
                        className="input tenure-input"
                        type="number"
                        inputMode="numeric"
                        min="0"
                        step="1"
                        placeholder="0"
                        aria-label="Months (0-11)"
                        title="Months (0–11)"
                        value={form.tenure_months}
                        onChange={(e) => handleTenurePartChange("tenure_months", e.target.value)}
                      />
                    </div>
                    <div className="tenure-field">
                      <label className="tenure-label" htmlFor="fd-tenure-days">
                        Days
                      </label>
                      <input
                        id="fd-tenure-days"
                        className="input tenure-input"
                        type="number"
                        inputMode="numeric"
                        min="0"
                        step="1"
                        placeholder="0"
                        aria-label="Days (0-30)"
                        title="Days (0–30)"
                        value={form.tenure_days}
                        onChange={(e) => handleTenurePartChange("tenure_days", e.target.value)}
                      />
                    </div>
                  </div>
                  {(tenureHint || Number(form.tenure_years || 0) + Number(form.tenure_months || 0) + Number(form.tenure_days || 0) > 0) && (
                    <div className="tenure-meta">
                      {tenureHint && (
                        <span style={{ color: "var(--primary)", fontWeight: 500 }}>
                          {tenureHint}
                        </span>
                      )}
                      {Number(form.tenure_years || 0) + Number(form.tenure_months || 0) + Number(form.tenure_days || 0) > 0 && (
                        <span className="text-muted">
                          Tenure: {formatTenureVerbose(Number(form.tenure_years || 0), Number(form.tenure_months || 0), Number(form.tenure_days || 0))}
                          {fdCalc?.totalDays > 0 ? ` (${fdCalc.totalDays} days)` : ""}
                        </span>
                      )}
                    </div>
                  )}
                  {errors.tenure && (
                    <span className="form-error">{errors.tenure}</span>
                  )}
                </div>
                <div className="form-group">
                  <label className="form-label">Start Date (optional)</label>
                  <input
                    className="input"
                    type="date"
                    value={form.start_date}
                    onChange={(e) => {
                      setMatDateTouched(false);
                      handleChange("start_date", e.target.value);
                    }}
                  />
                  <span className="text-muted" style={{ fontSize: "0.75rem", marginTop: "0.2rem", display: "block" }}>
                    Add it to see accrued interest and tenure.
                  </span>
                  {!form.start_date && fdCalc?.estimatedStartDate && (
                    <div
                      style={{
                        marginTop: "0.35rem",
                        display: "flex",
                        alignItems: "center",
                        gap: "0.5rem",
                        flexWrap: "wrap",
                        fontSize: "0.78rem",
                      }}
                    >
                      <span style={{ color: "var(--primary)", fontWeight: 600 }}>
                        Estimated start date: {formatDate(fdCalc.estimatedStartDate)}
                      </span>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        style={{ padding: "0.15rem 0.5rem", fontSize: "0.75rem" }}
                        onClick={() => handleChange("start_date", fdCalc.estimatedStartDate)}
                      >
                        Use date
                      </button>
                    </div>
                  )}
                </div>
                <div className="form-group">
                  <label className="form-label">Compounding</label>
                  <select
                    className="select"
                    value={form.compounding_frequency}
                    onChange={(e) => handleChange("compounding_frequency", e.target.value)}
                  >
                    {FD_COMPOUNDING_OPTIONS.map((c) => (
                      <option key={c.value} value={c.value}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="form-group">
                  <label className="form-label">Maturity Date *</label>
                  <input
                    id="fd-maturity-date"
                    className="input"
                    type="date"
                    value={form.maturity_date}
                    onChange={(e) => handleMaturityDateManualChange(e.target.value)}
                  />
                  {matDateTouched &&
                    fdCalc?.calculatedMaturityDate &&
                    form.maturity_date !== fdCalc.calculatedMaturityDate && (
                      <span className="text-muted" style={{ fontSize: "0.76rem", color: "var(--warn)", marginTop: "0.2rem", display: "block" }}>
                        Maturity date set manually
                      </span>
                    )}
                  {errors.maturity_date && (
                    <span className="form-error">{errors.maturity_date}</span>
                  )}
                </div>

                {/* FD Result Card */}
                {(fdCalc?.maturityAmount !== null || Number(form.principal_amount) > 0 || form.maturity_date) && (
                  <div
                    className="form-group full fd-result-card"
                    style={{
                      padding: "1rem",
                      borderRadius: "var(--radius-sm)",
                      background: "var(--surface-2)",
                      border: "1px solid var(--border)",
                      display: "grid",
                      gap: "0.75rem",
                    }}
                  >
                    {fdCalc?.maturityAmount === null && !form.maturity_amount_is_manual && (
                      <div className="text-muted" style={{ fontSize: "0.82rem" }}>
                        Enter a start date or tenure to calculate the maturity amount.
                      </div>
                    )}
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: "0.75rem" }}>
                      <div>
                        <div className="text-muted" style={{ fontSize: "0.75rem" }}>Maturity Date</div>
                        <div style={{ fontWeight: 700 }}>{formatDate(form.maturity_date || fdCalc?.maturityDate)}</div>
                        {fdCalc?.totalDays > 0 && (
                          <div className="text-muted" style={{ fontSize: "0.72rem" }}>
                            {fdCalc.totalDays} days
                          </div>
                        )}
                      </div>
                      <div>
                        <div className="text-muted" style={{ fontSize: "0.75rem" }}>
                          Maturity Amount {form.maturity_amount_is_manual && <span className="badge badge-neutral">Manually set</span>}
                        </div>
                        <div className="tabular-nums" style={{ fontWeight: 800, fontSize: "1.1rem" }}>
                          {form.maturity_amount_is_manual && form.maturity_amount !== ""
                            ? <Amount value={Number(form.maturity_amount)} />
                            : fdCalc?.maturityAmount !== null
                            ? <Amount value={fdCalc.maturityAmount} />
                            : "—"}
                        </div>
                      </div>
                      <div>
                        <div className="text-muted" style={{ fontSize: "0.75rem" }}>Interest Earned</div>
                        <div className="text-gain tabular-nums" style={{ fontWeight: 700 }}>
                          {form.maturity_amount_is_manual && form.maturity_amount !== ""
                            ? <Amount value={Number(form.maturity_amount) - Number(form.principal_amount || 0)} signed />
                            : fdCalc?.interestEarned !== null
                            ? <Amount value={fdCalc.interestEarned} signed />
                            : "—"}
                        </div>
                      </div>
                      <div>
                        <div className="text-muted" style={{ fontSize: "0.75rem" }}>Effective Annual Yield</div>
                        <div className="tabular-nums" style={{ fontWeight: 700 }}>
                          {fdCalc?.effectiveYield !== null && fdCalc?.effectiveYield !== undefined
                            ? `${fdCalc.effectiveYield}%`
                            : "—"}
                        </div>
                      </div>
                    </div>
                    {!form.start_date && (
                      <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                        Add a start date to see accrued interest.
                      </div>
                    )}

                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "0.75rem",
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flex: "1 1 200px" }}>
                        <label className="text-muted" style={{ fontSize: "0.78rem", whiteSpace: "nowrap" }} htmlFor="fd-calc-method">
                          Calculation method
                        </label>
                        <select
                          id="fd-calc-method"
                          className="select"
                          style={{ padding: "0.35rem 0.6rem", fontSize: "0.82rem" }}
                          value={form.fd_calc_method}
                          onChange={(e) => {
                            const m = e.target.value;
                            handleChange("fd_calc_method", m);
                            handleChange("fd_rounding_mode", m === "bank_style" ? "nearest" : "none");
                          }}
                        >
                          {FD_CALC_METHODS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      {initial && form.fd_calc_method !== "bank_style" && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          style={{ fontSize: "0.78rem", color: "var(--primary)" }}
                          onClick={() => {
                            handleChange("fd_calc_method", "bank_style");
                            handleChange("fd_rounding_mode", "nearest");
                            handleChange("maturity_amount_is_manual", false);
                          }}
                        >
                          Recalculate with bank style?
                        </button>
                      )}
                    </div>

                    <div
                      style={{
                        display: "flex",
                        alignItems: "flex-start",
                        gap: "0.6rem",
                        padding: "0.7rem 0.85rem",
                        borderRadius: "var(--radius-sm)",
                        background: "var(--warn-soft)",
                        border: "1px solid rgba(251, 191, 36, 0.35)",
                        fontSize: "0.84rem",
                        lineHeight: 1.45,
                      }}
                    >
                      <AlertTriangle size={16} style={{ color: "var(--warn)", flexShrink: 0, marginTop: 2 }} />
                      <span>
                        Please double-check the maturity amount. This app may make mistakes, so verify it with your bank&apos;s FD receipt or certificate. Banks may calculate slightly differently. Use the manual override to enter your receipt&apos;s exact figure.
                      </span>
                    </div>

                    {fdCalc?.maturityAmount !== null && (
                      <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", alignItems: "center" }}>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setShowFormula((s) => !s)}
                          style={{ paddingLeft: 0, fontSize: "0.82rem" }}
                        >
                          {showFormula ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                          How is this calculated?
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setShowAdvancedFd((s) => !s)}
                          style={{ paddingLeft: 0, fontSize: "0.82rem" }}
                        >
                          {showAdvancedFd ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                          Advanced options
                        </button>
                      </div>
                    )}

                    {showFormula && fdCalc?.maturityAmount !== null && (
                      <div
                        className="tabular-nums"
                        style={{
                          padding: "0.65rem 0.8rem",
                          borderRadius: "var(--radius-sm)",
                          background: "var(--surface)",
                          border: "1px solid var(--border)",
                          fontSize: "0.8rem",
                          color: "var(--text-muted)",
                          lineHeight: 1.55,
                        }}
                      >
                        <div style={{ fontWeight: 600, color: "var(--text)", marginBottom: "0.2rem" }}>
                          Method: {FD_CALC_METHODS.find((m) => m.value === fdCalc.calcMethod)?.label || fdCalc.calcMethod}
                        </div>
                        {fdCalc.calcMethod === "bank_style" ? (
                          <>
                            <div>
                              Full periods (k): <strong>{fdCalc.k}</strong> · Leftover days: <strong>{fdCalc.leftoverDays}</strong> (basis {fdCalc.denom} days)
                            </div>
                            <div>
                              After compounding: <Amount value={Number(form.principal_amount || 0)} /> × (1 + {fdCalc.r.toFixed(4)}/{fdCalc.n})^{fdCalc.k} = <strong><Amount value={fdCalc.compoundedAmount} /></strong>
                            </div>
                            {fdCalc.leftoverDays > 0 && (
                              <div>
                                Simple interest for {fdCalc.leftoverDays} days: <strong><Amount value={fdCalc.simpleInterestDays} /></strong> → Unrounded: <strong><Amount value={fdCalc.rawMaturity} /></strong>
                              </div>
                            )}
                            <div>
                              Rounding ({fdCalc.roundingMode}): <strong><Amount value={fdCalc.maturityAmount} /></strong>
                            </div>
                          </>
                        ) : fdCalc.calcMethod === "simple" ? (
                          <>
                            <div>
                              FD = <Amount value={Number(form.principal_amount || 0)} /> × (1 + {fdCalc.r.toFixed(4)} × {fdCalc.yearsT?.toFixed(4)}) = <strong><Amount value={fdCalc.rawMaturity} /></strong>
                            </div>
                            <div style={{ fontSize: "0.75rem", marginTop: "0.2rem" }}>
                              T = {fdCalc.totalDays ? `${fdCalc.totalDays} days ÷ ${fdCalc.denom}` : "Years + Months/12 + Days/365"} = {fdCalc.yearsT?.toFixed(4)} years · Rounding ({fdCalc.roundingMode}): <strong><Amount value={fdCalc.maturityAmount} /></strong>
                            </div>
                          </>
                        ) : (
                          <>
                            <div>
                              FD = <Amount value={Number(form.principal_amount || 0)} /> × (1 + {fdCalc.r.toFixed(4)}/{fdCalc.n})^({fdCalc.n} × {fdCalc.yearsT?.toFixed(4)}) = <strong><Amount value={fdCalc.rawMaturity} /></strong>
                            </div>
                            <div style={{ fontSize: "0.75rem", marginTop: "0.2rem" }}>
                              T = {fdCalc.totalDays ? `${fdCalc.totalDays} days ÷ ${fdCalc.denom}` : "Years + Months/12 + Days/365"} = {fdCalc.yearsT?.toFixed(4)} years · Rounding ({fdCalc.roundingMode}): <strong><Amount value={fdCalc.maturityAmount} /></strong>
                            </div>
                          </>
                        )}
                      </div>
                    )}

                    {showAdvancedFd && (
                      <div className="form-grid" style={{ gap: "0.65rem" }}>
                        <div className="form-group">
                          <label className="form-label" htmlFor="fd-day-basis">Day-count basis</label>
                          <select
                            id="fd-day-basis"
                            className="select"
                            value={form.fd_day_count_basis}
                            onChange={(e) => handleChange("fd_day_count_basis", e.target.value)}
                          >
                            {FD_DAY_COUNT_OPTIONS.map((opt) => (
                              <option key={opt.value} value={opt.value}>{opt.label}</option>
                            ))}
                          </select>
                        </div>
                        <div className="form-group">
                          <label className="form-label" htmlFor="fd-rounding-mode">Rounding</label>
                          <select
                            id="fd-rounding-mode"
                            className="select"
                            value={form.fd_rounding_mode}
                            onChange={(e) => handleChange("fd_rounding_mode", e.target.value)}
                          >
                            {FD_ROUNDING_OPTIONS.map((opt) => (
                              <option key={opt.value} value={opt.value}>{opt.label}</option>
                            ))}
                          </select>
                        </div>
                      </div>
                    )}

                    <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                      <label style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem", fontSize: "0.85rem", cursor: "pointer" }}>
                        <input
                          type="checkbox"
                          checked={form.maturity_amount_is_manual}
                          onChange={(e) => {
                            const checked = e.target.checked;
                            handleChange("maturity_amount_is_manual", checked);
                            if (checked && !form.maturity_amount) {
                              handleChange("maturity_amount", String(fdCalc.maturityAmount));
                            }
                          }}
                        />
                        Override maturity amount manually (exact bank figure)
                      </label>
                      {form.maturity_amount_is_manual && (
                        <input
                          className="input"
                          type="number"
                          step="any"
                          min="0"
                          style={{ maxWidth: 180 }}
                          value={form.maturity_amount}
                          onChange={(e) => handleChange("maturity_amount", e.target.value)}
                          placeholder="Exact bank maturity ₹"
                        />
                      )}
                    </div>
                  </div>
                )}

                <div className="form-group full">
                  <label className="form-label">Senior Citizen / TDS Note (optional)</label>
                  <input
                    className="input"
                    placeholder="e.g. Form 15G submitted / 0.50% senior citizen rate"
                    value={form.tds_note}
                    onChange={(e) => handleChange("tds_note", e.target.value)}
                  />
                </div>
              </>
            )}

            {/* OTHER */}
            {isOther && (
              <div className="form-group">
                <label className="form-label">Interest Rate (% p.a.)</label>
                <input
                  className="input"
                  type="number"
                  step="0.01"
                  min="0"
                  max="100"
                  placeholder="e.g. 7.1"
                  value={form.interest_rate}
                  onChange={(e) => handleChange("interest_rate", e.target.value)}
                />
                {errors.interest_rate && (
                  <span className="form-error">{errors.interest_rate}</span>
                )}
              </div>
            )}

            {/* LIC */}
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
                  <label className="form-label">Due Day of Month (1–31)</label>
                  <input
                    className="input"
                    type="number"
                    min="1"
                    max="31"
                    placeholder="e.g. 15"
                    value={form.premium_due_day}
                    onChange={(e) => handleChange("premium_due_day", e.target.value)}
                  />
                </div>
                <div className="form-group full">
                  <label className="form-label">Due Months (tap to toggle)</label>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem" }}>
                    {[
                      ["1", "Jan"], ["2", "Feb"], ["3", "Mar"], ["4", "Apr"],
                      ["5", "May"], ["6", "Jun"], ["7", "Jul"], ["8", "Aug"],
                      ["9", "Sep"], ["10", "Oct"], ["11", "Nov"], ["12", "Dec"],
                    ].map(([mKey, mLabel]) => {
                      const active = Object.prototype.hasOwnProperty.call(
                        form.premium_due_months || {},
                        mKey
                      );
                      return (
                        <button
                          key={mKey}
                          type="button"
                          className={`asset-tab ${active ? "active" : ""}`}
                          style={{ padding: "0.3rem 0.65rem", fontSize: "0.8rem" }}
                          onClick={() => {
                            const cur = { ...(form.premium_due_months || {}) };
                            if (active) delete cur[mKey];
                            else cur[mKey] = Number(form.premium_amount || 0);
                            handleChange("premium_due_months", cur);
                          }}
                        >
                          {mLabel}
                        </button>
                      );
                    })}
                  </div>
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

            {(isLIC || isOther) && (
              <>
                <div className="form-group">
                  <label className="form-label">Start Date</label>
                  <input
                    className="input"
                    type="date"
                    value={form.start_date}
                    onChange={(e) => handleChange("start_date", e.target.value)}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">
                    {isLIC ? "Policy value now (optional, ₹)" : "Current Value (₹, optional)"}
                  </label>
                  <input
                    className="input"
                    type="number"
                    step="any"
                    min="0"
                    placeholder={
                      isLIC
                        ? "Optional — leave blank unless you want to track policy value"
                        : "Leave blank to use invested"
                    }
                    value={form.current_value}
                    onChange={(e) => handleChange("current_value", e.target.value)}
                  />
                  {errors.current_value && (
                    <span className="form-error">{errors.current_value}</span>
                  )}
                </div>
              </>
            )}

            {fieldCfg.showExpiryDate && (
              <div className="form-group">
                <label className="form-label">
                  {isLIC ? "Maturity Date (optional)" : "Expiry / Maturity Date (optional)"}
                </label>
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
            )}

            {initial && fieldCfg.showMaturingStatus && (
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
          </div>

          {pendingConfirm && (
            <div
              className="alert-banner"
              style={{
                margin: "0 1.25rem 0.75rem",
                background: "rgba(99, 102, 241, 0.12)",
                border: "1px solid rgba(99, 102, 241, 0.35)",
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                justifyContent: "space-between",
                gap: "0.75rem",
              }}
            >
              <span style={{ fontSize: "0.88rem", fontWeight: 500 }}>
                {pendingConfirm.message}
              </span>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => setPendingConfirm(null)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={saving}
                  onClick={() => executeSave(true)}
                >
                  {saving ? "Saving..." : "Continue"}
                </button>
              </div>
            </div>
          )}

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
    </div>,
    document.body
  );
}
