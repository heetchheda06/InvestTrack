import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import confetti from "canvas-confetti";
import { playHoverTone, playSuccessChime } from "../utils/sound";

const SceneContext = createContext(null);

function detectWebGL() {
  if (typeof window === "undefined") return false;
  try {
    const canvas = document.createElement("canvas");
    return Boolean(
      window.WebGLRenderingContext &&
        (canvas.getContext("webgl") || canvas.getContext("experimental-webgl"))
    );
  } catch {
    return false;
  }
}

export function SceneProvider({ children }) {
  const [theme, setTheme] = useState(
    () => localStorage.getItem("investtrack_theme") || "dark"
  );
  const [reduceEffects, setReduceEffects] = useState(
    () => localStorage.getItem("investtrack_reduce_effects") === "true"
  );
  const [soundEnabled, setSoundEnabled] = useState(
    () => localStorage.getItem("investtrack_sound") === "true"
  );
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(() =>
    typeof window !== "undefined"
      ? window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches || false
      : false
  );
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth < 768 : false
  );
  const [tabHidden, setTabHidden] = useState(() =>
    typeof document !== "undefined" ? document.hidden : false
  );

  // Scene state for 3D camera & vault
  const [sceneMode, setSceneMode] = useState("loader");
  const [vaultStep, setVaultStep] = useState(1);
  const [pinLength, setPinLength] = useState(0);

  const webglSupported = useMemo(() => detectWebGL(), []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("investtrack_theme", theme);
  }, [theme]);

  useEffect(() => {
    localStorage.setItem("investtrack_reduce_effects", String(reduceEffects));
  }, [reduceEffects]);

  useEffect(() => {
    localStorage.setItem("investtrack_sound", String(soundEnabled));
  }, [soundEnabled]);

  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    const onMq = (e) => setPrefersReducedMotion(e.matches);
    mq?.addEventListener?.("change", onMq);

    const onResize = () => setIsMobile(window.innerWidth < 768);
    window.addEventListener("resize", onResize, { passive: true });

    const onVis = () => setTabHidden(document.hidden);
    document.addEventListener("visibilitychange", onVis);

    return () => {
      mq?.removeEventListener?.("change", onMq);
      window.removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);

  const effectsDisabled = reduceEffects || prefersReducedMotion;

  const qualityTier = useMemo(() => {
    if (effectsDisabled || !webglSupported) return "low";
    const cores = navigator.hardwareConcurrency || 4;
    if (isMobile || cores <= 2) return "low";
    if (cores <= 4) return "medium";
    return "high";
  }, [effectsDisabled, webglSupported, isMobile]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  const celebrate = useCallback(
    (kind = "coin") => {
      playSuccessChime(soundEnabled);
      if (effectsDisabled) return;
      try {
        confetti({
          particleCount: kind === "milestone" ? 90 : 48,
          spread: kind === "milestone" ? 85 : 65,
          origin: { y: 0.65 },
          colors: ["#6366F1", "#22D3EE", "#34D399", "#F59E0B", "#8B5CF6"],
          disableForReducedMotion: true,
        });
      } catch {
        // ignore
      }
    },
    [effectsDisabled, soundEnabled]
  );

  const playPlanetHover = useCallback(() => {
    playHoverTone(soundEnabled);
  }, [soundEnabled]);

  const value = {
    theme,
    setTheme,
    toggleTheme,
    reduceEffects,
    setReduceEffects,
    soundEnabled,
    setSoundEnabled,
    prefersReducedMotion,
    effectsDisabled,
    qualityTier,
    webglSupported,
    isMobile,
    tabHidden,
    sceneMode,
    setSceneMode,
    vaultStep,
    setVaultStep,
    pinLength,
    setPinLength,
    celebrate,
    playPlanetHover,
  };

  return (
    <SceneContext.Provider value={value}>{children}</SceneContext.Provider>
  );
}

export function useScene() {
  const ctx = useContext(SceneContext);
  if (!ctx) {
    throw new Error("useScene must be used inside SceneProvider");
  }
  return ctx;
}
