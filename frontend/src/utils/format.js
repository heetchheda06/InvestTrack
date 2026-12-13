const inrFormatter = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 2,
});

const inrCompactFormatter = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

export function formatINR(value, { compact = false } = {}) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "—";
  }
  const num = Number(value);
  return compact ? inrCompactFormatter.format(num) : inrFormatter.format(num);
}

export function formatSignedINR(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "—";
  }
  const num = Number(value);
  if (num > 0) return `+${inrFormatter.format(num)}`;
  if (num < 0) return `-${inrFormatter.format(Math.abs(num))}`;
  return inrFormatter.format(0);
}

export function formatSignedPct(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "—";
  }
  const num = Number(value);
  const abs = Math.abs(num).toFixed(2);
  if (num > 0) return `+${abs}%`;
  if (num < 0) return `-${abs}%`;
  return `0.00%`;
}

export function formatTrendPct(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "—";
  }
  const num = Number(value);
  if (num > 0) return `▲ +${Math.abs(num).toFixed(2)}%`;
  if (num < 0) return `▼ -${Math.abs(num).toFixed(2)}%`;
  return `0.00%`;
}

export function pnlClass(value) {
  const num = Number(value || 0);
  if (num > 0) return "text-gain";
  if (num < 0) return "text-loss";
  return "text-muted";
}

export function formatDate(isoDate) {
  if (!isoDate) return "—";
  const d = new Date(`${isoDate}T00:00:00`);
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export const ASSET_TYPES = [
  {
    value: "stock_etf",
    label: "Stocks & ETFs",
    color: "#6366F1",
    soft: "rgba(99, 102, 241, 0.12)",
  },
  {
    value: "mutual_fund",
    label: "Mutual Funds",
    color: "#14B8A6",
    soft: "rgba(20, 184, 166, 0.12)",
  },
  {
    value: "fd",
    label: "Fixed Deposits",
    color: "#0EA5E9",
    soft: "rgba(14, 165, 233, 0.12)",
  },
  {
    value: "lic",
    label: "LIC / Insurance",
    color: "#F43F5E",
    soft: "rgba(244, 63, 94, 0.12)",
  },
  {
    value: "other",
    label: "Other",
    color: "#64748B",
    soft: "rgba(100, 116, 139, 0.12)",
  },
];

export const ASSET_TYPE_MAP = Object.fromEntries(
  ASSET_TYPES.map((item) => [item.value, item])
);

export const UNIT_BASED_TYPES = new Set(["stock_etf"]);

export const FD_COMPOUNDING_OPTIONS = [
  { value: "quarterly", label: "Quarterly (default)" },
  { value: "monthly", label: "Monthly" },
  { value: "half_yearly", label: "Half-Yearly" },
  { value: "yearly", label: "Yearly" },
  { value: "simple", label: "Simple Interest" },
  { value: "payout_at_maturity", label: "Payout at Maturity" },
];

export const TENURE_UNITS = [
  { value: "years", label: "Years" },
  { value: "months", label: "Months" },
  { value: "days", label: "Days" },
];

export const SIP_STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "stopped", label: "Stopped" },
  { value: "none", label: "No SIP (lump sum)" },
];

export function computeFdMaturityClient({
  principal,
  rate,
  tenureValue,
  tenureUnit,
  startDate,
  compounding = "quarterly",
}) {
  const p = Number(principal);
  const rPct = Number(rate || 0);
  const tVal = Number(tenureValue);
  let maturityDate = "";

  if (startDate && tVal > 0) {
    const d = new Date(`${startDate}T00:00:00`);
    if (!Number.isNaN(d.getTime())) {
      if (tenureUnit === "years") {
        d.setMonth(d.getMonth() + tVal * 12);
      } else if (tenureUnit === "months") {
        d.setMonth(d.getMonth() + tVal);
      } else if (tenureUnit === "days") {
        d.setDate(d.getDate() + tVal);
      }
      maturityDate = d.toISOString().slice(0, 10);
    }
  }

  if (!p || p <= 0 || !tVal || tVal <= 0) {
    return { maturityDate, maturityAmount: null, interestEarned: null, effectiveYield: null };
  }

  const r = rPct / 100;
  const t =
    tenureUnit === "years"
      ? tVal
      : tenureUnit === "months"
      ? tVal / 12
      : tVal / 365;

  const nMap = {
    quarterly: 4,
    monthly: 12,
    half_yearly: 2,
    yearly: 1,
    payout_at_maturity: 4,
  };

  let maturityAmount = p;
  let effectiveYield = rPct;
  if (compounding === "simple") {
    maturityAmount = p * (1 + r * t);
    const interest = maturityAmount - p;
    effectiveYield = p > 0 && t > 0 ? (interest / p / t) * 100 : rPct;
  } else {
    const n = nMap[compounding] || 4;
    maturityAmount = p * Math.pow(1 + r / n, n * t);
    effectiveYield = r > 0 ? (Math.pow(1 + r / n, n) - 1) * 100 : 0;
  }

  const roundedMat = Math.round(maturityAmount * 100) / 100;
  const roundedInt = Math.round((roundedMat - p) * 100) / 100;
  return {
    maturityDate,
    maturityAmount: roundedMat,
    interestEarned: roundedInt,
    effectiveYield: Math.round(effectiveYield * 100) / 100,
  };
}

export const TRANSACTION_TYPES = [
  { value: "buy", label: "Buy", direction: "outflow" },
  { value: "sip", label: "SIP", direction: "outflow" },
  { value: "deposit", label: "Deposit", direction: "outflow" },
  { value: "premium", label: "Premium", direction: "outflow" },
  { value: "sell", label: "Sell", direction: "inflow" },
  { value: "maturity", label: "Maturity", direction: "inflow" },
  { value: "dividend", label: "Dividend", direction: "inflow" },
  { value: "interest", label: "Interest", direction: "inflow" },
  { value: "withdrawal", label: "Withdrawal", direction: "inflow" },
];

export const TRANSACTION_TYPE_MAP = Object.fromEntries(
  TRANSACTION_TYPES.map((t) => [t.value, t])
);

export const PREMIUM_FREQUENCIES = [
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "half-yearly", label: "Half-Yearly" },
  { value: "yearly", label: "Yearly" },
  { value: "single", label: "Single Premium" },
];
