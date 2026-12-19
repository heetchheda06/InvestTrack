import { useEffect, useState } from "react";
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

export function PrivacyEyeButton({ className = "", showLabel = true }) {
  const { amountsVisible, toggleAmounts } = usePrivacy();
  const label = amountsVisible ? "Hide amounts" : "Show amounts";

  return (
    <button
      type="button"
      className={`privacy-eye-btn privacy-eye-pill ${className}`.trim()}
      onClick={toggleAmounts}
      aria-label={label}
      aria-pressed={amountsVisible}
      title={label}
    >
      {amountsVisible ? <Eye size={16} aria-hidden="true" /> : <EyeOff size={16} aria-hidden="true" />}
      {showLabel && <span className="privacy-eye-label">{label}</span>}
    </button>
  );
}

export function FloatingPrivacyEyeButton({ targetRef }) {
  const { amountsVisible, toggleAmounts } = usePrivacy();
  const [stripOutOfView, setStripOutOfView] = useState(false);

  useEffect(() => {
    const el = targetRef?.current;
    if (!el || typeof IntersectionObserver === "undefined") {
      setStripOutOfView(false);
      return;
    }
    const obs = new IntersectionObserver(
      ([entry]) => setStripOutOfView(!entry.isIntersecting),
      { threshold: 0.05 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [targetRef]);

  if (!stripOutOfView) return null;
  const label = amountsVisible ? "Hide amounts" : "Show amounts";

  return (
    <button
      type="button"
      className="privacy-floating-eye"
      onClick={toggleAmounts}
      aria-label={label}
      aria-pressed={amountsVisible}
      title={label}
    >
      {amountsVisible ? <Eye size={18} aria-hidden="true" /> : <EyeOff size={18} aria-hidden="true" />}
    </button>
  );
}
