import { useEffect, useRef, useState } from "react";
import { useScene } from "../context/SceneContext";

export default function TurnstileWidget({ onToken, resetKey = 0 }) {
  const containerRef = useRef(null);
  const widgetIdRef = useRef(null);
  const { theme } = useScene();
  const siteKey = (import.meta.env.VITE_TURNSTILE_SITE_KEY || "").trim();
  const [statusMsg, setStatusMsg] = useState("");
  const [loadFailed, setLoadFailed] = useState(false);
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    if (!siteKey) {
      console.warn(
        "[InvestTrack] VITE_TURNSTILE_SITE_KEY is missing; Security check is not configured."
      );
    }
  }, [siteKey]);

  useEffect(() => {
    if (resetKey > 0 && widgetIdRef.current !== null && window.turnstile?.reset) {
      try {
        window.turnstile.reset(widgetIdRef.current);
      } catch {
        // fallback to re-render
      }
    }
  }, [resetKey]);

  useEffect(() => {
    if (!siteKey || !containerRef.current) return;
    setLoadFailed(false);
    setStatusMsg("");
    let cancelled = false;

    const autoReset = (msg) => {
      onToken?.("");
      setStatusMsg(msg);
      if (widgetIdRef.current !== null && window.turnstile?.reset) {
        setTimeout(() => {
          if (!cancelled && widgetIdRef.current !== null) {
            try {
              window.turnstile.reset(widgetIdRef.current);
            } catch {
              // ignore
            }
          }
        }, 400);
      }
    };

    const renderWidget = () => {
      if (cancelled || !window.turnstile || !containerRef.current) return;
      if (widgetIdRef.current !== null) {
        try {
          window.turnstile.remove?.(widgetIdRef.current);
        } catch {
          // ignore
        }
        widgetIdRef.current = null;
      }
      widgetIdRef.current = window.turnstile.render(containerRef.current, {
        sitekey: siteKey,
        theme: theme === "dark" ? "dark" : "light",
        callback: (token) => {
          setStatusMsg("");
          setLoadFailed(false);
          onToken?.(token);
        },
        "expired-callback": () =>
          autoReset("Security check expired. Refreshing verification..."),
        "timeout-callback": () =>
          autoReset("Security check timed out. Refreshing verification..."),
        "error-callback": () =>
          autoReset("Verification widget encountered an error. Retrying..."),
      });
    };

    if (window.turnstile) {
      renderWidget();
      return () => {
        cancelled = true;
      };
    }

    const loadTimer = setTimeout(() => {
      if (!cancelled && !window.turnstile) {
        setLoadFailed(true);
        setStatusMsg("Verification widget timed out loading.");
      }
    }, 10000);

    const existing = document.querySelector('script[data-turnstile="true"]');
    if (existing) {
      existing.addEventListener("load", renderWidget);
      return () => {
        cancelled = true;
        clearTimeout(loadTimer);
        existing.removeEventListener("load", renderWidget);
      };
    }

    const script = document.createElement("script");
    script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
    script.async = true;
    script.defer = true;
    script.dataset.turnstile = "true";
    script.onload = () => {
      clearTimeout(loadTimer);
      renderWidget();
    };
    script.onerror = () => {
      clearTimeout(loadTimer);
      setLoadFailed(true);
      setStatusMsg("Verification widget failed to load. Check your connection or content blocker.");
    };
    document.head.appendChild(script);

    return () => {
      cancelled = true;
      clearTimeout(loadTimer);
    };
  }, [siteKey, retryCount, theme]);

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
    <div
      data-testid="turnstile-widget"
      style={{ margin: "10px 0", maxWidth: "100%", overflowX: "auto" }}
    >
      <div ref={containerRef} />
      {statusMsg && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            marginTop: 6,
            flexWrap: "wrap",
          }}
        >
          <span
            className="muted"
            style={{ fontSize: 12, color: "var(--rose, #fb7185)" }}
          >
            {statusMsg}
          </span>
          {loadFailed && (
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
          )}
        </div>
      )}
    </div>
  );
}
