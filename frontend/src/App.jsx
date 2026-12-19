import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { api } from "./api/client";
import ErrorBoundary from "./components/ErrorBoundary";
import Layout from "./components/Layout";
import { ToastProvider } from "./components/ToastContext";
import { DashboardSkeleton } from "./components/Skeleton";
import WealthLoader from "./components/WealthLoader";
import ProfilePicker from "./components/ProfilePicker";
import { ProfileProvider, useProfiles } from "./context/ProfileContext";
import { PrivacyProvider } from "./context/PrivacyContext";
import { SceneProvider, useScene } from "./context/SceneContext";
import { signOutFirebase } from "./lib/firebase";

const Dashboard = lazy(() => import("./pages/Dashboard"));
const FamilyOverview = lazy(() => import("./pages/FamilyOverview"));
const InvestmentDetail = lazy(() => import("./pages/InvestmentDetail"));
const Investments = lazy(() => import("./pages/Investments"));
const LoginFlow = lazy(() => import("./pages/LoginFlow"));
const Profiles = lazy(() => import("./pages/Profiles"));
const Settings = lazy(() => import("./pages/Settings"));
const SmartImport = lazy(() => import("./pages/SmartImport"));
const Transactions = lazy(() => import("./pages/Transactions"));

const ThreeBackground = lazy(() => import("./three/ThreeBackground"));

const INACTIVITY_MS = 30 * 60 * 1000;

function AnimatedRoutes({ user, onUserUpdated }) {
  const location = useLocation();
  const { setSceneMode, effectsDisabled } = useScene();

  useEffect(() => {
    if (location.pathname === "/") setSceneMode("dashboard");
    else if (location.pathname.startsWith("/investments")) setSceneMode("investments");
    else setSceneMode("other");
  }, [location.pathname, setSceneMode]);

  const motionProps = effectsDisabled
    ? {}
    : {
        initial: { opacity: 0, filter: "blur(6px)", y: 8 },
        animate: { opacity: 1, filter: "blur(0px)", y: 0 },
        exit: { opacity: 0, filter: "blur(4px)", y: -6 },
        transition: { duration: 0.22, ease: "easeOut" },
      };

  return (
    <AnimatePresence mode="wait">
      <motion.div key={location.pathname} {...motionProps}>
        <Suspense fallback={<DashboardSkeleton />}>
          <Routes location={location}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/investments" element={<Investments />} />
            <Route path="/investments/:id" element={<InvestmentDetail />} />
            <Route path="/transactions" element={<Transactions />} />
            <Route path="/smart-import" element={<SmartImport />} />
            <Route path="/profiles" element={<Profiles />} />
            <Route path="/family" element={<FamilyOverview />} />
            <Route path="/settings" element={<Settings user={user} onUserUpdated={onUserUpdated} />} />
            <Route path="/settings/:tab" element={<Settings user={user} onUserUpdated={onUserUpdated} />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </motion.div>
    </AnimatePresence>
  );
}

function AppShell() {
  const { setSceneMode, setVaultStep } = useScene();
  const [waking, setWaking] = useState(false);
  const [loaderError, setLoaderError] = useState("");
  const [authState, setAuthState] = useState({
    phase: "loading", // "loading" | "done" | "error" | "ready"
    authenticated: false,
    needsSetup: true,
    user: null,
    lockState: null,
  });

  useEffect(() => {
    const onWaking = (e) => setWaking(Boolean(e?.detail?.waking));
    window.addEventListener("investtrack:server-waking", onWaking);
    return () => window.removeEventListener("investtrack:server-waking", onWaking);
  }, []);

  const checkAuth = useCallback(async () => {
    const startTime = Date.now();
    setLoaderError("");
    setAuthState((prev) => ({ ...prev, phase: "loading" }));
    try {
      const res = await api.getAuthMe();
      const elapsed = Date.now() - startTime;
      if (elapsed < 700) {
        await new Promise((r) => setTimeout(r, 700 - elapsed));
      }
      setAuthState({
        phase: "done",
        authenticated: res.authenticated,
        needsSetup: res.needs_setup,
        user: res.user,
        lockState: null,
      });
      setTimeout(() => {
        setAuthState((prev) => ({ ...prev, phase: "ready" }));
      }, 360);
    } catch (err) {
      setLoaderError(
        err?.isColdStartTimeout
          ? "This is taking longer than usual. Please try again."
          : "We couldn't connect. Please check your internet and try again."
      );
      setAuthState((prev) => ({
        ...prev,
        phase: "error",
        authenticated: false,
      }));
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    if (!authState.authenticated && authState.phase === "ready") {
      setSceneMode("login");
    }
  }, [authState.authenticated, authState.phase, setSceneMode]);

  const handleLogout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // ignore if already expired
    }
    await signOutFirebase();
    setVaultStep(1);
    setSceneMode("login");
    setAuthState((prev) => ({
      ...prev,
      authenticated: false,
      user: null,
      lockState: null,
    }));
  }, [setSceneMode, setVaultStep]);

  const handleLock = useCallback(async () => {
    try {
      const res = await api.lockApp();
      setVaultStep(2);
      setSceneMode("login");
      setAuthState((prev) => ({
        ...prev,
        authenticated: false,
        user: null,
        lockState: { stepToken: res.step_token },
      }));
    } catch {
      handleLogout();
    }
  }, [handleLogout, setSceneMode, setVaultStep]);

  useEffect(() => {
    const onExpired = () => {
      setVaultStep(1);
      setSceneMode("login");
      setAuthState((prev) => ({
        ...prev,
        authenticated: false,
        user: null,
        lockState: null,
      }));
    };
    window.addEventListener("investtrack:session-expired", onExpired);
    return () => window.removeEventListener("investtrack:session-expired", onExpired);
  }, [setSceneMode, setVaultStep]);

  useEffect(() => {
    if (!authState.authenticated) return;
    let timer = setTimeout(handleLogout, INACTIVITY_MS);
    const resetTimer = () => {
      clearTimeout(timer);
      timer = setTimeout(handleLogout, INACTIVITY_MS);
    };
    const events = ["mousemove", "keydown", "click", "scroll", "touchstart"];
    events.forEach((ev) => window.addEventListener(ev, resetTimer, { passive: true }));
    return () => {
      clearTimeout(timer);
      events.forEach((ev) => window.removeEventListener(ev, resetTimer));
    };
  }, [authState.authenticated, handleLogout]);

  return (
    <div className="app-root">
      {authState.phase === "ready" && authState.authenticated && (
        <ErrorBoundary fallback={null}>
          <Suspense fallback={null}>
            <ThreeBackground />
          </Suspense>
        </ErrorBoundary>
      )}
      <div className="film-grain" aria-hidden="true" />

      <div className="ui-layer">
        {waking && authState.phase === "ready" && (
          <div
            role="status"
            aria-live="polite"
            style={{
              position: "fixed",
              bottom: "1rem",
              right: "1rem",
              zIndex: 60,
              padding: "0.6rem 1rem",
              borderRadius: "999px",
              background: "var(--surface-glass)",
              backdropFilter: "blur(12px)",
              border: "1px solid var(--border)",
              boxShadow: "var(--shadow-md)",
              fontSize: "0.84rem",
              fontWeight: 600,
            }}
          >
            Waking up the server, this can take up to a minute…
          </div>
        )}
        {authState.phase !== "ready" ? (
          <WealthLoader
            status={authState.phase}
            waking={waking}
            errorMessage={loaderError}
            onRetry={checkAuth}
          />
        ) : !authState.authenticated ? (
          <Suspense fallback={<WealthLoader status="loading" />}>
            <LoginFlow
              needsSetup={authState.needsSetup}
              initialLockState={authState.lockState}
              onAuthenticated={(user) => {
                setSceneMode("dashboard");
                setAuthState({
                  phase: "ready",
                  authenticated: true,
                  needsSetup: false,
                  user,
                  lockState: null,
                });
              }}
            />
          </Suspense>
        ) : (
          <ProfileProvider authenticated={authState.authenticated}>
            <AuthenticatedContent
              user={authState.user}
              onLock={handleLock}
              onLogout={handleLogout}
              onUserUpdated={(updatedUser) =>
                setAuthState((prev) => ({ ...prev, user: updatedUser }))
              }
            />
          </ProfileProvider>
        )}
      </div>
    </div>
  );
}

function AuthenticatedContent({ user, onLock, onLogout, onUserUpdated }) {
  const { needsPicker, activeProfile } = useProfiles();
  return (
    <PrivacyProvider authenticated={true} activeProfileId={activeProfile?.id}>
      {needsPicker ? (
        <ProfilePicker />
      ) : (
        <BrowserRouter>
          <Layout user={user} onLock={onLock} onLogout={onLogout}>
            <AnimatedRoutes
              key={activeProfile?.id || "default"}
              user={user}
              onUserUpdated={onUserUpdated}
            />
          </Layout>
        </BrowserRouter>
      )}
    </PrivacyProvider>
  );
}

export default function App() {
  return (
    <SceneProvider>
      <ToastProvider>
        <AppShell />
      </ToastProvider>
    </SceneProvider>
  );
}
