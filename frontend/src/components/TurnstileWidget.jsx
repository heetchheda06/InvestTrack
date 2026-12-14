import { useEffect, useRef, useState } from "react";
import { useScene } from "../context/SceneContext";

export default function TurnstileWidget({ onToken, resetKey = 0 }) {
  const containerRef = useRef(null);
  const widgetIdRef = useRef(null);
  const { theme } = useScene();
  const siteKey = (import.meta.env.VITE_TURNSTILE_SITE_KEY || "").trim();
  const [loadError, setLoadError] = useState(false);
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    if (!siteKey || !containerRef.current) return;
    setLoadError(false);

    const renderWidget = () => {
      if (!window.turnstile || !containerRef.current) return;
      if (widgetIdRef.current !== null) {
        try {
          window.turnstile.remove(widgetIdRef.current);
        } catch {
          // ignore
        }
      }
      widgetIdRef.current = window.turnstile.render(containerRef.current, {
        sitekey: siteKey,
        theme: theme === "dark" ? "dark" : "light",
        callback: (token) => onToken?.(token),
        "expired-callback": () => onToken?.(""),
        "error-callback": () => {
          onToken?.("");
          setLoadError(true);
        },
      });
    };

    if (window.turnstile) {
      renderWidget();
      return;
    }

    const existing = document.querySelector('script[data-turnstile="true"]');
    if (existing) {
      existing.addEventListener("load", renderWidget);
      return () => existing.removeEventListener("load", renderWidget);
    }

    const script = document.createElement("script");
    script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
    script.async = true;
    script.defer = true;
    script.dataset.turnstile = "true";
    script.onload = renderWidget;
    script.onerror = () => setLoadError(true);
    document.head.appendChild(script);
  }, [siteKey, resetKey, retryCount, theme]);

  if (!siteKey) {
    return (
      <div
        data-testid="turnstile-missing"
        style={{
          margin: "10px 0",
          padding: "8px 12px",
          borderRadius: 10,
          fontSize: 12,
          color: "var(--amber, #f59e0b)",
          background: "rgba(245, 158, 11, 0.1)",
        }}
      >
        Security check is not configured
      </div>
    );
  }

  return (
    <div data-testid="turnstile-widget" style={{ margin: "10px 0", maxWidth: "100%", overflowX: "auto" }}>
      <div ref={containerRef} />
      {loadError && (
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 6, flexWrap: "wrap" }}>
          <span className="muted" style={{ fontSize: 12, color: "var(--rose, #fb7185)" }}>
            Verification widget failed to load. Check your connection or content blocker.
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => {
              const old = document.querySelector('script[data-turnstile="true"]');
              if (old) old.remove();
              setRetryCount((c) => c + 1);
            }}
          >
            Retry
          </button>
        </div>
      )}
    </div>
  );
}
