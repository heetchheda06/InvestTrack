import { Eye, EyeOff } from "lucide-react";
import { usePrivacy } from "../context/PrivacyContext";
import {
  formatINR,
  formatSignedINR,
  formatSignedPct,
  formatTrendPct,
} from "../utils/format";

export const MASKED_AMOUNT = "₹ ••••••";
export const MASKED_PERCENT = "•••%";

export function Amount({
  value,
  signed = false,
  compact = false,
  className = "",
  fallback = "—",
}) {
  const { amountsVisible } = usePrivacy();

  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return <span className={className}>{fallback}</span>;
  }

  if (!amountsVisible) {
    return (
      <span
        className={`amount-masked tabular-nums ${className}`.trim()}
        aria-label="Amount hidden"
        onCopy={(e) => e.preventDefault()}
      >
        {MASKED_AMOUNT}
      </span>
    );
  }

  const formatted = signed
    ? formatSignedINR(value)
    : compact
    ? formatINR(value, { compact: true })
    : formatINR(value);

  return (
    <span className={`amount-revealed tabular-nums ${className}`.trim()}>
      {formatted}
    </span>
  );
}

export function Percent({
  value,
  signed = false,
  trend = false,
  className = "",
  fallback = "—",
}) {
  const { amountsVisible, settings } = usePrivacy();

  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return <span className={className}>{fallback}</span>;
  }

  if (!amountsVisible && settings?.also_hide_percentages) {
    return (
      <span
        className={`amount-masked tabular-nums ${className}`.trim()}
        aria-label="Percentage hidden"
        onCopy={(e) => e.preventDefault()}
      >
        {MASKED_PERCENT}
      </span>
    );
  }

  const formatted = trend
    ? formatTrendPct(value)
    : signed
    ? formatSignedPct(value)
    : `${Number(value)}%`;

  return <span className={`tabular-nums ${className}`.trim()}>{formatted}</span>;
}

export function PrivacyEyeButton({ className = "", showLabel = false }) {
  const { amountsVisible, toggleAmounts } = usePrivacy();
  const label = amountsVisible ? "Hide amounts" : "Show amounts";

  return (
    <button
      type="button"
      className={`btn btn-ghost btn-sm privacy-eye-btn ${className}`.trim()}
      onClick={toggleAmounts}
      aria-label={label}
      aria-pressed={amountsVisible}
      title={label}
    >
      {amountsVisible ? <Eye size={17} /> : <EyeOff size={17} />}
      {showLabel && <span>{label}</span>}
    </button>
  );
}
