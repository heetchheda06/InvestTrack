import { useEffect, useState } from "react";
import { AlertCircle, RefreshCw, TrendingUp } from "lucide-react";
import { useScene } from "../context/SceneContext";

const MESSAGES = [
  "Securing your session…",
  "Counting your coins…",
  "Updating your portfolio…",
  "Growing your wealth…",
];

export default function WealthLoader({
  status = "loading",
  waking = false,
  errorMessage = "",
  onRetry,
}) {
  const { effectsDisabled } = useScene();
  const [msgIndex, setMsgIndex] = useState(0);

  useEffect(() => {
    if (status !== "loading" || effectsDisabled) return;
    const interval = setInterval(() => {
      setMsgIndex((prev) => (prev + 1) % MESSAGES.length);
    }, 2000);
    return () => clearInterval(interval);
  }, [status, effectsDisabled]);

  const isError = status === "error";
  const isDone = status === "done";

  return (
    <div
      className={`wealth-loader-shell ${isDone ? "wealth-loader-exit" : ""}`}
      role="status"
      aria-live="polite"
    >
      <div className="wealth-loader-inner">
        {/* Logo + Wordmark */}
        <div className="wealth-loader-brand">
          <span className="brand-icon">
            <TrendingUp size={20} />
          </span>
          <span className="wealth-loader-wordmark">InvestTrack</span>
        </div>

        {/* 280px Centred Animation Stage */}
        <div className="wealth-stage" aria-hidden="true">
          {effectsDisabled ? (
            <svg viewBox="0 0 280 200" className="wealth-svg">
              <defs>
                <linearGradient id="wlGradStatic" x1="0%" y1="0%" x2="100%" y2="0%">
                  <stop offset="0%" stopColor="#6366F1" />
                  <stop offset="50%" stopColor="#22D3EE" />
                  <stop offset="100%" stopColor="#34D399" />
                </linearGradient>
              </defs>
              <circle cx="88" cy="112" r="28" fill="rgba(99,102,241,0.16)" stroke="#6366F1" strokeWidth="2.5" />
              <text x="88" y="121" textAnchor="middle" fill="#6366F1" fontSize="24" fontWeight="700">₹</text>
              <path
                d="M 124 142 L 160 116 L 190 126 L 236 68"
                fill="none"
                stroke="url(#wlGradStatic)"
                strokeWidth="4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx="236" cy="68" r="6" fill="#34D399" />
            </svg>
          ) : (
            <svg
              viewBox="0 0 280 210"
              className={`wealth-svg ${isError ? "wealth-paused" : ""} ${
                isDone ? "wealth-success" : ""
              }`}
            >
              <defs>
                <linearGradient id="wlLineGrad" x1="0%" y1="100%" x2="100%" y2="0%">
                  <stop offset="0%" stopColor="#6366F1" />
                  <stop offset="55%" stopColor="#22D3EE" />
                  <stop offset="100%" stopColor="#34D399" />
                </linearGradient>
                <linearGradient id="wlVaultGrad" x1="0%" y1="0%" x2="0%" y2="100%">
                  <stop offset="0%" stopColor="rgba(99,102,241,0.22)" />
                  <stop offset="100%" stopColor="rgba(34,211,238,0.06)" />
                </linearGradient>
                <filter id="wlGlow" x="-30%" y="-30%" width="160%" height="160%">
                  <feGaussianBlur stdDeviation="3.5" result="blur" />
                  <feMerge>
                    <feMergeNode in="blur" />
                    <feMergeNode in="SourceGraphic" />
                  </feMerge>
                </filter>
              </defs>

              {/* Soft ambient halo */}
              <ellipse cx="140" cy="168" rx="92" ry="12" fill="rgba(99,102,241,0.14)" />

              {/* Glass Piggy-Bank / Vault Base */}
              <rect
                x="44"
                y="94"
                width="74"
                height="68"
                rx="16"
                fill="url(#wlVaultGrad)"
                stroke="rgba(129,140,248,0.45)"
                strokeWidth="1.75"
              />
              {/* Vault coin slot */}
              <rect x="66" y="91" width="30" height="5" rx="2.5" fill="#22D3EE" opacity="0.8" />

              {/* Dropping Glowing ₹ Coin */}
              <g className="wl-coin-drop" filter="url(#wlGlow)">
                <circle cx="81" cy="46" r="16" fill="#6366F1" stroke="#22D3EE" strokeWidth="2" />
                <text
                  x="81"
                  y="52"
                  textAnchor="middle"
                  fill="#FFFFFF"
                  fontSize="16"
                  fontWeight="700"
                >
                  ₹
                </text>
              </g>

              {/* Stacked Coins inside Vault morphing into Rising Candlesticks */}
              <g className="wl-candles">
                <rect x="134" y="132" width="12" height="30" rx="4" fill="#6366F1" className="wl-bar b1" />
                <rect x="156" y="114" width="12" height="48" rx="4" fill="#8B5CF6" className="wl-bar b2" />
                <rect x="178" y="98" width="12" height="64" rx="4" fill="#22D3EE" className="wl-bar b3" />
                <rect x="200" y="78" width="12" height="84" rx="4" fill="#34D399" className="wl-bar b4" />
              </g>

              {/* Smooth Upward Growth Line + Travelling Glowing Dot */}
              <path
                d="M 56 150 C 98 144, 126 122, 152 110 C 178 98, 200 72, 238 44"
                fill="none"
                stroke="url(#wlLineGrad)"
                strokeWidth="3.5"
                strokeLinecap="round"
                className="wl-growth-path"
                filter="url(#wlGlow)"
              />
              <circle
                cx="238"
                cy="44"
                r="5.5"
                fill="#34D399"
                className="wl-growth-dot"
                filter="url(#wlGlow)"
              />

              {/* Sparkle burst on completion */}
              <g className="wl-sparkle" transform="translate(238, 44)">
                <circle r="10" fill="none" stroke="#34D399" strokeWidth="2" />
                <line x1="-14" y1="0" x2="-8" y2="0" stroke="#22D3EE" strokeWidth="2" strokeLinecap="round" />
                <line x1="8" y1="0" x2="14" y2="0" stroke="#22D3EE" strokeWidth="2" strokeLinecap="round" />
                <line x1="0" y1="-14" x2="0" y2="-8" stroke="#22D3EE" strokeWidth="2" strokeLinecap="round" />
                <line x1="0" y1="8" x2="0" y2="14" stroke="#22D3EE" strokeWidth="2" strokeLinecap="round" />
              </g>
            </svg>
          )}
        </div>

        {/* Progress Bar & Status Pill or Error State */}
        {isError ? (
          <div className="wealth-error-box">
            <div className="wealth-error-pill">
              <AlertCircle size={16} />
              <span>
                {errorMessage || "Can't reach the server. Make sure the backend is running"}
              </span>
            </div>
            <button type="button" className="btn btn-primary" onClick={onRetry}>
              <RefreshCw size={15} /> Retry
            </button>
          </div>
        ) : (
          <>
            <div className="wealth-progress-track">
              <div
                className={`wealth-progress-fill ${isDone ? "complete" : ""}`}
              />
            </div>

            <div className="wealth-status-pill">
              <span key={waking ? "waking" : msgIndex} className="wealth-status-text">
                {isDone
                  ? "Ready!"
                  : waking
                  ? "Waking up the server, this can take up to a minute…"
                  : MESSAGES[msgIndex]}
              </span>
            </div>
          </>
        )}

        <p className="wealth-tip">
          Tip: SIPs work best when you stay consistent.
        </p>
      </div>
    </div>
  );
}
