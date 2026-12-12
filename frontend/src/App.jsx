import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { api } from "./api/client";
import IntroLogo from "./components/IntroLogo";
import Layout from "./components/Layout";
import { ToastProvider } from "./components/ToastContext";
import { SceneProvider, useScene } from "./context/SceneContext";
import Dashboard from "./pages/Dashboard";
import InvestmentDetail from "./pages/InvestmentDetail";
import Investments from "./pages/Investments";
import LoginFlow from "./pages/LoginFlow";
import Settings from "./pages/Settings";
import Transactions from "./pages/Transactions";

const ThreeBackground = lazy(() => import("./three/ThreeBackground"));

const INACTIVITY_MS = 30 * 60 * 1000;

function AnimatedRoutes({ user }) {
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
        <Routes location={location}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/investments" element={<Investments />} />
          <Route path="/investments/:id" element={<InvestmentDetail />} />
          <Route path="/transactions" element={<Transactions />} />
          <Route path="/settings" element={<Settings user={user} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </motion.div>
    </AnimatePresence>
  );
}

function AppShell() {
  const { setSceneMode, setVaultStep } = useScene();
  const [authState, setAuthState] = useState({
    loading: true,
    authenticated: false,
    needsSetup: false,
    user: null,
    lockState: null,
  });

  const checkAuth = useCallback(async () => {
    try {
      const res = await api.getAuthMe();
      setAuthState({
        loading: false,
        authenticated: res.authenticated,
        needsSetup: res.needs_setup,
        user: res.user,
        lockState: null,
      });
    } catch {
      setAuthState({
        loading: false,
        authenticated: false,
        needsSetup: true,
        user: null,
        lockState: null,
      });
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    if (!authState.authenticated && !authState.loading) {
      setSceneMode("login");
    }
  }, [authState.authenticated, authState.loading, setSceneMode]);

  const handleLogout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // ignore if already expired
    }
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
      <IntroLogo />
      <Suspense fallback={null}>
        <ThreeBackground />
      </Suspense>
      <div className="film-grain" aria-hidden="true" />

      <div className="ui-layer">
        {authState.loading ? (
          <div className="auth-shell">
            <p className="text-muted">Checking security session...</p>
          </div>
        ) : !authState.authenticated ? (
          <LoginFlow
            needsSetup={authState.needsSetup}
            initialLockState={authState.lockState}
            onAuthenticated={(user) => {
              setVaultStep("unlocked");
              setTimeout(() => {
                setSceneMode("dashboard");
                setAuthState({
                  loading: false,
                  authenticated: true,
                  needsSetup: false,
                  user,
                  lockState: null,
                });
              }, 350);
            }}
          />
        ) : (
          <BrowserRouter>
            <Layout onLock={handleLock} onLogout={handleLogout}>
              <AnimatedRoutes user={authState.user} />
            </Layout>
          </BrowserRouter>
        )}
      </div>
    </div>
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
