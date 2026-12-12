import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { api } from "./api/client";
import Layout from "./components/Layout";
import { ToastProvider } from "./components/ToastContext";
import Dashboard from "./pages/Dashboard";
import InvestmentDetail from "./pages/InvestmentDetail";
import Investments from "./pages/Investments";
import LoginFlow from "./pages/LoginFlow";
import Settings from "./pages/Settings";
import Transactions from "./pages/Transactions";

const INACTIVITY_MS = 30 * 60 * 1000;

export default function App() {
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
        needsSetup: false,
        user: null,
        lockState: null,
      });
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  const handleLogout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // ignore if already expired
    }
    setAuthState((prev) => ({
      ...prev,
      authenticated: false,
      user: null,
      lockState: null,
    }));
  }, []);

  const handleLock = useCallback(async () => {
    try {
      const res = await api.lockApp();
      setAuthState((prev) => ({
        ...prev,
        authenticated: false,
        user: null,
        lockState: { stepToken: res.step_token },
      }));
    } catch {
      handleLogout();
    }
  }, [handleLogout]);

  // Listen for 401 session-expired events from API client
  useEffect(() => {
    const onExpired = () => {
      setAuthState((prev) => ({
        ...prev,
        authenticated: false,
        user: null,
        lockState: null,
      }));
    };
    window.addEventListener("investtrack:session-expired", onExpired);
    return () => window.removeEventListener("investtrack:session-expired", onExpired);
  }, []);

  // Auto-logout on 30 minutes of inactivity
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

  if (authState.loading) {
    return (
      <div className="auth-shell">
        <p className="text-muted">Checking security session...</p>
      </div>
    );
  }

  if (!authState.authenticated) {
    return (
      <ToastProvider>
        <LoginFlow
          needsSetup={authState.needsSetup}
          initialLockState={authState.lockState}
          onAuthenticated={(user) =>
            setAuthState({
              loading: false,
              authenticated: true,
              needsSetup: false,
              user,
              lockState: null,
            })
          }
        />
      </ToastProvider>
    );
  }

  return (
    <ToastProvider>
      <BrowserRouter>
        <Layout onLock={handleLock} onLogout={handleLogout}>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/investments" element={<Investments />} />
            <Route path="/investments/:id" element={<InvestmentDetail />} />
            <Route path="/transactions" element={<Transactions />} />
            <Route path="/settings" element={<Settings user={authState.user} />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Layout>
      </BrowserRouter>
    </ToastProvider>
  );
}
