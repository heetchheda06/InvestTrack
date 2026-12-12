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
    value: "crypto",
    label: "Crypto",
    color: "#F97316",
    soft: "rgba(249, 115, 22, 0.12)",
  },
  {
    value: "gold",
    label: "Gold",
    color: "#F59E0B",
    soft: "rgba(245, 158, 11, 0.12)",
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

export const UNIT_BASED_TYPES = new Set([
  "stock_etf",
  "mutual_fund",
  "crypto",
  "gold",
]);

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
