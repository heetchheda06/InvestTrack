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
    color: "#10B981",
    soft: "rgba(16, 185, 129, 0.12)",
  },
  {
    value: "mutual_fund",
    label: "Mutual Funds",
    color: "#0EA5E9",
    soft: "rgba(14, 165, 233, 0.12)",
  },
  {
    value: "fd",
    label: "Fixed Deposits",
    color: "#F59E0B",
    soft: "rgba(245, 158, 11, 0.12)",
  },
  {
    value: "lic",
    label: "LIC / Insurance",
    color: "#F97316",
    soft: "rgba(249, 115, 22, 0.12)",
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
  { value: "half_yearly", label: "Half-yearly" },
  { value: "yearly", label: "Yearly" },
  { value: "simple", label: "Simple interest" },
];

export const FD_CALC_METHODS = [
  { value: "bank_style", label: "Bank style (default)" },
  { value: "standard", label: "Standard formula" },
  { value: "simple", label: "Simple interest" },
];

export const FD_DAY_COUNT_OPTIONS = [
  { value: "365", label: "365 (default)" },
  { value: "actual", label: "Actual / Actual" },
];

export const FD_ROUNDING_OPTIONS = [
  { value: "nearest", label: "Nearest rupee (default)" },
  { value: "floor", label: "Round down" },
  { value: "none", label: "No rounding" },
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

export function todayIST() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

function parseISOParts(iso) {
  if (!iso || typeof iso !== "string") return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim());
  if (!m) return null;
  return { y: Number(m[1]), m: Number(m[2]), d: Number(m[3]) };
}

function pad2(n) {
  return String(n).padStart(2, "0");
}

function daysInMonth(year, month1to12) {
  return new Date(Date.UTC(year, month1to12, 0)).getUTCDate();
}

function addMonthsParts(parts, monthsToAdd) {
  const idx = parts.m - 1 + monthsToAdd;
  const y = parts.y + Math.floor(idx / 12);
  const m = ((idx % 12) + 12) % 12 + 1;
  const maxD = daysInMonth(y, m);
  return { y, m, d: Math.min(parts.d, maxD) };
}

function partsToUTCms(parts) {
  return Date.UTC(parts.y, parts.m - 1, parts.d);
}

function utcMsToISO(ms) {
  const dt = new Date(ms);
  return `${dt.getUTCFullYear()}-${pad2(dt.getUTCMonth() + 1)}-${pad2(dt.getUTCDate())}`;
}

export function daysBetweenISO(startIso, endIso) {
  const s = parseISOParts(startIso);
  const e = parseISOParts(endIso);
  if (!s || !e) return null;
  return Math.round((partsToUTCms(e) - partsToUTCms(s)) / 86400000);
}

export function normalizeTenure(years = 0, months = 0, days = 0) {
  let y = Math.max(0, Math.floor(Number(years) || 0));
  let m = Math.max(0, Math.floor(Number(months) || 0));
  let d = Math.max(0, Math.floor(Number(days) || 0));
  const orig = [y, m, d];
  if (d > 30) {
    m += Math.floor(d / 30);
    d = d % 30;
  }
  if (m > 11) {
    y += Math.floor(m / 12);
    m = m % 12;
  }
  if (y > 30) {
    y = 30;
  }
  const adjusted = y !== orig[0] || m !== orig[1] || d !== orig[2];
  const hint = adjusted ? `Adjusted to ${formatTenureVerbose(y, m, d)}` : "";
  return { years: y, months: m, days: d, adjusted, hint };
}

export function addTenureToDate(startIso, years = 0, months = 0, days = 0) {
  const s = parseISOParts(startIso);
  if (!s) return "";
  const y = Math.max(0, Math.floor(Number(years) || 0));
  const m = Math.max(0, Math.floor(Number(months) || 0));
  const d = Math.max(0, Math.floor(Number(days) || 0));
  if (y + m + d <= 0) return "";
  const anchor = addMonthsParts(s, y * 12 + m);
  return utcMsToISO(partsToUTCms(anchor) + d * 86400000);
}

export function subtractTenureFromDate(endIso, years = 0, months = 0, days = 0) {
  const e = parseISOParts(endIso);
  if (!e) return "";
  const y = Math.max(0, Math.floor(Number(years) || 0));
  const m = Math.max(0, Math.floor(Number(months) || 0));
  const d = Math.max(0, Math.floor(Number(days) || 0));
  if (y + m + d <= 0) return "";
  const beforeDaysIso = utcMsToISO(partsToUTCms(e) - d * 86400000);
  const beforeDaysParts = parseISOParts(beforeDaysIso);
  if (!beforeDaysParts) return "";
  const result = addMonthsParts(beforeDaysParts, -(y * 12 + m));
  return `${result.y}-${pad2(result.m)}-${pad2(result.d)}`;
}

export function diffDatesToTenure(startIso, endIso) {
  const s = parseISOParts(startIso);
  const e = parseISOParts(endIso);
  if (!s || !e) return { years: 0, months: 0, days: 0 };
  const eMs = partsToUTCms(e);
  if (eMs <= partsToUTCms(s)) return { years: 0, months: 0, days: 0 };

  let years = e.y - s.y;
  let months = e.m - s.m;
  if (months < 0) {
    years -= 1;
    months += 12;
  }
  let anchor = addMonthsParts(s, years * 12 + months);
  if (partsToUTCms(anchor) > eMs) {
    if (months === 0) {
      years -= 1;
      months = 11;
    } else {
      months -= 1;
    }
    anchor = addMonthsParts(s, years * 12 + months);
  }
  const days = Math.round((eMs - partsToUTCms(anchor)) / 86400000);
  return {
    years: Math.max(0, years),
    months: Math.max(0, months),
    days: Math.max(0, days),
  };
}

export function formatTenureShort(years = 0, months = 0, days = 0) {
  const parts = [];
  if (years > 0) parts.push(`${years}y`);
  if (months > 0) parts.push(`${months}m`);
  if (days > 0) parts.push(`${days}d`);
  return parts.length ? parts.join(" ") : "—";
}

export function formatTenureVerbose(years = 0, months = 0, days = 0) {
  const parts = [];
  if (years > 0) parts.push(`${years} ${years === 1 ? "year" : "years"}`);
  if (months > 0) parts.push(`${months} ${months === 1 ? "month" : "months"}`);
  if (days > 0) parts.push(`${days} ${days === 1 ? "day" : "days"}`);
  return parts.length ? parts.join(", ") : "0 days";
}

export function getInvestmentTenureParts(inv) {
  if (!inv) return { years: 0, months: 0, days: 0 };
  if (
    inv.tenure_years !== null && inv.tenure_years !== undefined ||
    inv.tenure_months !== null && inv.tenure_months !== undefined ||
    inv.tenure_days !== null && inv.tenure_days !== undefined
  ) {
    return {
      years: Number(inv.tenure_years || 0),
      months: Number(inv.tenure_months || 0),
      days: Number(inv.tenure_days || 0),
    };
  }
  if (inv.start_date && inv.maturity_date && inv.maturity_date > inv.start_date) {
    return diffDatesToTenure(inv.start_date, inv.maturity_date);
  }
  if (inv.tenure_value) {
    const val = Number(inv.tenure_value);
    const unit = (inv.tenure_unit || "years").toLowerCase();
    if (unit === "years") return { years: val, months: 0, days: 0 };
    if (unit === "months") return { years: Math.floor(val / 12), months: val % 12, days: 0 };
    return { years: 0, months: Math.floor(val / 30), days: val % 30 };
  }
  return { years: 0, months: 0, days: 0 };
}

function applyFdRoundingClient(val, mode = "nearest") {
  if (mode === "floor") return Math.floor(val);
  if (mode === "none") return Math.round(val * 100) / 100;
  return Math.round(val);
}

function isLeapYear(year) {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

export function computeFdMaturityClient({
  principal,
  rate,
  tenureYears = 0,
  tenureMonths = 0,
  tenureDays = 0,
  startDate = "",
  maturityDate = "",
  compounding = "quarterly",
  calcMethod = "bank_style",
  dayCountBasis = "365",
  roundingMode = null,
}) {
  const p = Number(principal);
  const rPct = Number(rate || 0);
  const y = Math.max(0, Number(tenureYears || 0));
  const m = Math.max(0, Number(tenureMonths || 0));
  const d = Math.max(0, Number(tenureDays || 0));

  const calculatedMatDate =
    startDate && y + m + d > 0 ? addTenureToDate(startDate, y, m, d) : "";
  const effectiveMatDate = maturityDate || calculatedMatDate;
  const totalDays =
    startDate && effectiveMatDate ? daysBetweenISO(startDate, effectiveMatDate) : null;
  const estimatedStartDate =
    !startDate && maturityDate && y + m + d > 0
      ? subtractTenureFromDate(maturityDate, y, m, d)
      : "";

  const method = compounding === "simple" ? "simple" : calcMethod || "bank_style";
  const effRounding = roundingMode || (method === "bank_style" ? "nearest" : "none");

  const startParts = parseISOParts(startDate);
  const matParts = parseISOParts(effectiveMatDate);
  const denom =
    dayCountBasis === "actual" &&
    ((matParts && isLeapYear(matParts.y)) || (startParts && isLeapYear(startParts.y)))
      ? 366
      : 365;

  if (!p || p <= 0) {
    return {
      maturityDate: effectiveMatDate,
      calculatedMaturityDate: calculatedMatDate,
      estimatedStartDate,
      maturityAmount: null,
      rawMaturity: null,
      interestEarned: null,
      effectiveYield: null,
      totalDays,
      yearsT: null,
      n: 4,
      r: rPct / 100,
      canComputeT: false,
      calcMethod: method,
      roundingMode: effRounding,
      denom,
      k: 0,
      leftoverDays: 0,
      compoundedAmount: null,
      simpleInterestDays: 0,
    };
  }

  let hasDatesT = Boolean(startDate && effectiveMatDate && totalDays !== null && totalDays > 0);
  let hasYmdT = y + m + d > 0;
  if (!hasDatesT && !hasYmdT) {
    return {
      maturityDate: effectiveMatDate,
      calculatedMaturityDate: calculatedMatDate,
      estimatedStartDate,
      maturityAmount: null,
      rawMaturity: null,
      interestEarned: null,
      effectiveYield: null,
      totalDays,
      yearsT: null,
      n: 4,
      r: rPct / 100,
      canComputeT: false,
      calcMethod: method,
      roundingMode: effRounding,
      denom,
      k: 0,
      leftoverDays: 0,
      compoundedAmount: null,
      simpleInterestDays: 0,
    };
  }

  const r = rPct / 100;
  const nMap = {
    quarterly: 4,
    monthly: 12,
    half_yearly: 2,
    yearly: 1,
    payout_at_maturity: 4,
  };
  const periodMonthsMap = {
    quarterly: 3,
    monthly: 1,
    half_yearly: 6,
    yearly: 12,
    payout_at_maturity: 3,
  };
  const n = nMap[compounding] || 4;
  const periodM = periodMonthsMap[compounding] || 3;

  if (method === "bank_style") {
    let totalMonths = 0;
    let extraDays = 0;
    if (hasYmdT) {
      totalMonths = y * 12 + m;
      extraDays = d;
    } else {
      const diff = diffDatesToTenure(startDate, effectiveMatDate);
      totalMonths = diff.years * 12 + diff.months;
      extraDays = diff.days;
    }
    const k = Math.floor(totalMonths / periodM);
    const remM = totalMonths % periodM;
    let leftoverDays = extraDays;
    if (remM > 0) {
      const refStart = startDate || "2025-01-01";
      const kEnd = addTenureToDate(refStart, 0, k * periodM, 0);
      const remEnd = addTenureToDate(refStart, 0, totalMonths, 0);
      const remDays = kEnd && remEnd ? daysBetweenISO(kEnd, remEnd) : remM * 30;
      leftoverDays = (remDays || 0) + extraDays;
    }
    const compoundedAmount = p * Math.pow(1 + r / n, k);
    const rawMaturity = compoundedAmount * (1 + r * (leftoverDays / denom));
    const simpleInterestDays = rawMaturity - compoundedAmount;
    const finalMat = applyFdRoundingClient(rawMaturity, effRounding);
    const roundedInt = Math.round((finalMat - p) * 100) / 100;
    const effectiveYield = r > 0 ? (Math.pow(1 + r / n, n) - 1) * 100 : 0;
    return {
      maturityDate: effectiveMatDate,
      calculatedMaturityDate: calculatedMatDate,
      estimatedStartDate,
      maturityAmount: finalMat,
      rawMaturity: Math.round(rawMaturity * 100) / 100,
      interestEarned: roundedInt,
      effectiveYield: Math.round(effectiveYield * 100) / 100,
      totalDays,
      yearsT: totalDays ? totalDays / denom : y + m / 12 + d / denom,
      n,
      r,
      canComputeT: true,
      calcMethod: method,
      roundingMode: effRounding,
      denom,
      k,
      leftoverDays,
      compoundedAmount: Math.round(compoundedAmount * 100) / 100,
      simpleInterestDays: Math.round(simpleInterestDays * 100) / 100,
    };
  }

  const t = hasDatesT ? totalDays / denom : y + m / 12 + d / denom;
  let rawMaturity = p;
  let effectiveYield = rPct;
  if (method === "simple") {
    rawMaturity = p * (1 + r * t);
    const interest = rawMaturity - p;
    effectiveYield = p > 0 && t > 0 ? (interest / p / t) * 100 : rPct;
  } else {
    rawMaturity = p * Math.pow(1 + r / n, n * t);
    effectiveYield = r > 0 ? (Math.pow(1 + r / n, n) - 1) * 100 : 0;
  }

  const finalMat = applyFdRoundingClient(rawMaturity, effRounding);
  const roundedInt = Math.round((finalMat - p) * 100) / 100;
  return {
    maturityDate: effectiveMatDate,
    calculatedMaturityDate: calculatedMatDate,
    estimatedStartDate,
    maturityAmount: finalMat,
    rawMaturity: Math.round(rawMaturity * 100) / 100,
    interestEarned: roundedInt,
    effectiveYield: Math.round(effectiveYield * 100) / 100,
    totalDays,
    yearsT: t,
    n,
    r,
    canComputeT: true,
    calcMethod: method,
    roundingMode: effRounding,
    denom,
    k: 0,
    leftoverDays: 0,
    compoundedAmount: null,
    simpleInterestDays: 0,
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
  { value: "custom", label: "Custom Months" },
];
