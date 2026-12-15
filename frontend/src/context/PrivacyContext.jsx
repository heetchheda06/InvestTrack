import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Lock, X } from "lucide-react";
import { api } from "../api/client";
import { formatApiError } from "../utils/apiError";

const DEFAULT_SETTINGS = {
  hide_amounts_auto_seconds: 60,
  pin_to_reveal_amounts: false,
  also_hide_percentages: false,
  include_insurance_in_invested: false,
};

const PrivacyContext = createContext({
  amountsVisible: false,
  settings: DEFAULT_SETTINGS,
  toggleAmounts: () => {},
  hideAmountsNow: () => {},
  updateSettings: async () => {},
});

export function PrivacyProvider({ authenticated, activeProfileId, children }) {
  // Always starts hidden on every login, lock, reload, and profile switch. Never persisted.
  const [amountsVisible, setAmountsVisible] = useState(false);
  const [settings, setSettings] = useState(DEFAULT_SETTINGS);
  const [pinModalOpen, setPinModalOpen] = useState(false);
  const [pinValue, setPinValue] = useState("");
  const [pinError, setPinError] = useState("");
  const [pinLoading, setPinLoading] = useState(false);
  const timerRef = useRef(null);

  const hideAmountsNow = useCallback(() => {
    setAmountsVisible(false);
    setPinModalOpen(false);
    setPinValue("");
    setPinError("");
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  // Load saved privacy settings when authenticated; reset visibility on logout/profile switch
  useEffect(() => {
    hideAmountsNow();
    if (!authenticated) {
      setSettings(DEFAULT_SETTINGS);
      return;
    }
    let cancelled = false;
    api
      .getPrivacySettings()
      .then((res) => {
        if (!cancelled && res) {
          setSettings({
            hide_amounts_auto_seconds:
              res.hide_amounts_auto_seconds === undefined || res.hide_amounts_auto_seconds === null
                ? 60
                : Number(res.hide_amounts_auto_seconds),
            pin_to_reveal_amounts: Boolean(res.pin_to_reveal_amounts),
            also_hide_percentages: Boolean(res.also_hide_percentages),
            include_insurance_in_invested: Boolean(res.include_insurance_in_invested),
          });
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [authenticated, activeProfileId, hideAmountsNow]);

  // Hide immediately when tab is hidden, app locks, or user prints / saves as PDF
  useEffect(() => {
    const onVisChange = () => {
      if (document.visibilityState === "hidden") {
        hideAmountsNow();
      }
    };
    const onBeforePrint = () => {
      hideAmountsNow();
    };
    const onLockEvent = () => {
      hideAmountsNow();
    };
    document.addEventListener("visibilitychange", onVisChange);
    window.addEventListener("beforeprint", onBeforePrint);
    window.addEventListener("investtrack:lock", onLockEvent);
    return () => {
      document.removeEventListener("visibilitychange", onVisChange);
      window.removeEventListener("beforeprint", onBeforePrint);
      window.removeEventListener("investtrack:lock", onLockEvent);
    };
  }, [hideAmountsNow]);

  // Auto-hide inactivity timer when amounts are visible
  useEffect(() => {
    if (!amountsVisible) {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      return undefined;
    }
    const seconds = Number(settings.hide_amounts_auto_seconds ?? 60);
    if (!seconds || seconds <= 0) return undefined;

    const resetTimer = () => {
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => {
        setAmountsVisible(false);
      }, seconds * 1000);
    };
    resetTimer();

    const events = ["mousemove", "keydown", "click", "touchstart", "scroll"];
    for (const ev of events) {
      window.addEventListener(ev, resetTimer, { passive: true });
    }
    return () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      for (const ev of events) {
        window.removeEventListener(ev, resetTimer);
      }
    };
  }, [amountsVisible, settings.hide_amounts_auto_seconds]);

  const toggleAmounts = useCallback(() => {
    if (amountsVisible) {
      hideAmountsNow();
      return;
    }
    if (settings.pin_to_reveal_amounts) {
      setPinValue("");
      setPinError("");
      setPinModalOpen(true);
      return;
    }
    setAmountsVisible(true);
  }, [amountsVisible, settings.pin_to_reveal_amounts, hideAmountsNow]);

  const updateSettings = useCallback(async (nextPartial) => {
    const merged = { ...settings, ...nextPartial };
    const saved = await api.updatePrivacySettings(merged);
    setSettings({
      hide_amounts_auto_seconds:
        saved.hide_amounts_auto_seconds === undefined || saved.hide_amounts_auto_seconds === null
          ? 60
          : Number(saved.hide_amounts_auto_seconds),
      pin_to_reveal_amounts: Boolean(saved.pin_to_reveal_amounts),
      also_hide_percentages: Boolean(saved.also_hide_percentages),
      include_insurance_in_invested: Boolean(saved.include_insurance_in_invested),
    });
    return saved;
  }, [settings]);

  const handlePinSubmit = async (e) => {
    e.preventDefault();
    if (!pinValue || pinValue.length < 4) {
      setPinError("Enter your 4 to 6 digit PIN.");
      return;
    }
    setPinLoading(true);
    setPinError("");
    try {
      await api.verifyPinToReveal(pinValue);
      setPinModalOpen(false);
      setPinValue("");
      setAmountsVisible(true);
    } catch (err) {
      setPinError(formatApiError(err));
      setPinValue("");
    } finally {
      setPinLoading(false);
    }
  };

  return (
    <PrivacyContext.Provider
      value={{
        amountsVisible,
        settings,
        toggleAmounts,
        hideAmountsNow,
        updateSettings,
      }}
    >
      {children}
      {pinModalOpen &&
        createPortal(
          <div className="modal-backdrop" onClick={() => setPinModalOpen(false)}>
            <div
              className="modal"
              style={{ maxWidth: 380 }}
              role="dialog"
              aria-modal="true"
              aria-labelledby="pin-reveal-title"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="modal-header">
                <h3 id="pin-reveal-title" className="modal-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <Lock size={17} /> Enter PIN to show amounts
                </h3>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setPinModalOpen(false)}
                  aria-label="Close"
                >
                  <X size={18} />
                </button>
              </div>
              <form onSubmit={handlePinSubmit} className="modal-form">
                <div className="modal-body">
                  {pinError && (
                    <div className="alert-banner alert-error" role="alert" style={{ marginBottom: "0.75rem" }}>
                      {pinError}
                    </div>
                  )}
                  <div className="form-group">
                    <label className="form-label" htmlFor="pin-reveal-input">
                      Security PIN (4–6 digits)
                    </label>
                    <input
                      id="pin-reveal-input"
                      className="input"
                      type="password"
                      inputMode="numeric"
                      pattern="[0-9]*"
                      maxLength={6}
                      autoFocus
                      placeholder="••••"
                      value={pinValue}
                      onChange={(e) => setPinValue(e.target.value.replace(/\D/g, "").slice(0, 6))}
                      style={{ textAlign: "center", letterSpacing: "0.35em", fontSize: "1.15rem" }}
                    />
                  </div>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(3, 1fr)",
                      gap: 8,
                      marginTop: "0.75rem",
                    }}
                  >
                    {["1", "2", "3", "4", "5", "6", "7", "8", "9", "Clear", "0", "⌫"].map((key) => (
                      <button
                        key={key}
                        type="button"
                        className="btn btn-secondary btn-sm"
                        style={{ minHeight: 44 }}
                        onClick={() => {
                          setPinError("");
                          if (key === "Clear") setPinValue("");
                          else if (key === "⌫") setPinValue((p) => p.slice(0, -1));
                          else setPinValue((p) => (p.length < 6 ? p + key : p));
                        }}
                      >
                        {key}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="modal-footer">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setPinModalOpen(false)}
                  >
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={pinLoading}>
                    {pinLoading ? "Checking..." : "Show amounts"}
                  </button>
                </div>
              </form>
            </div>
          </div>,
          document.body
        )}
    </PrivacyContext.Provider>
  );
}

export function usePrivacy() {
  return useContext(PrivacyContext);
}
