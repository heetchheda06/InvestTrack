import { useEffect, useState } from "react";
import {
  ArrowLeft,
  Check,
  Copy,
  Download,
  Lock,
  Moon,
  ShieldCheck,
  Sun,
  TrendingUp,
} from "lucide-react";
import { api } from "../api/client";
import { formatApiError } from "../utils/apiError";
import { PasswordInput, PinKeypad } from "../components/AuthWidgets";
import GoogleButton from "../components/GoogleButton";
import TurnstileWidget from "../components/TurnstileWidget";
import { useScene } from "../context/SceneContext";
import {
  consumeGoogleRedirectResult,
  isFirebaseConfigured,
  mapFirebaseError,
  signInWithGoogle,
} from "../lib/firebase";

export default function LoginFlow({
  needsSetup,
  initialLockState = null,
  onAuthenticated,
}) {
  const { theme, toggleTheme, celebrate } = useScene();

  // step: 1 | 2 | 3 | "recovery_codes" | "forgot_password" | "forgot_pin" | "forgot_identity"
  const [view, setView] = useState(initialLockState ? 2 : 1);
  const [step1Mode, setStep1Mode] = useState(needsSetup ? "signup" : "signin");
  const [stepToken, setStepToken] = useState(initialLockState?.stepToken || "");
  const [needsPinSetup, setNeedsPinSetup] = useState(false);
  const [needsPasswordSetup, setNeedsPasswordSetup] = useState(false);
  const [googleLoading, setGoogleLoading] = useState(false);

  useEffect(() => {
    setStep1Mode(needsSetup ? "signup" : "signin");
  }, [needsSetup]);

  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");
  const [loading, setLoading] = useState(false);
  const [lockoutSeconds, setLockoutSeconds] = useState(0);

  // Step 1 fields
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [dateOfBirth, setDateOfBirth] = useState("");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState([]);
  const [copiedCodes, setCopiedCodes] = useState(false);

  // Step 2 fields
  const [pin, setPin] = useState("");
  const [confirmPin, setConfirmPin] = useState("");

  // Step 3 fields
  const [confirmPassword, setConfirmPassword] = useState("");

  // Optional 2FA (TOTP) & bot-filter fields
  const [totpCode, setTotpCode] = useState("");
  const [turnstileToken, setTurnstileToken] = useState("");
  const [turnstileResetKey, setTurnstileResetKey] = useState(0);
  const [honeypot, setHoneypot] = useState("");
  const [formStartedAt] = useState(() => Date.now());
  const turnstileConfigured = Boolean((import.meta.env.VITE_TURNSTILE_SITE_KEY || "").trim());
  const turnstileReady = !turnstileConfigured || Boolean(turnstileToken);
  const resetTurnstile = () => {
    setTurnstileToken("");
    setTurnstileResetKey((k) => k + 1);
  };

  // Forgot / Reset fields
  const [forgotIdentifier, setForgotIdentifier] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [resetCode, setResetCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newPin, setNewPin] = useState("");
  const [pinVerifyType, setPinVerifyType] = useState("otp");
  const [identityHint, setIdentityHint] = useState(null);

  useEffect(() => {
    if (initialLockState?.stepToken) {
      setStepToken(initialLockState.stepToken);
      setView(2);
      setNeedsPinSetup(false);
    }
  }, [initialLockState]);

  useEffect(() => {
    if (lockoutSeconds <= 0) return;
    const timer = setInterval(() => {
      setLockoutSeconds((s) => (s > 1 ? s - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [lockoutSeconds]);

  const handleApiError = (err) => {
    setError(formatApiError(err));
    if (err.status === 429 && err.retryAfter) {
      setLockoutSeconds(err.retryAfter);
    }
  };

  const resetToSignIn = () => {
    setView(1);
    setStepToken("");
    setPin("");
    setConfirmPin("");
    setPassword("");
    setConfirmPassword("");
    setError("");
    setInfoMsg("");
    setOtpSent(false);
    setResetCode("");
    setIdentityHint(null);
    resetTurnstile();
  };

  // --- Handlers ---

  const completeGoogleStep1 = async (idToken) => {
    const res = await api.googleLogin(idToken);
    setStepToken(res.step_token);
    setNeedsPinSetup(Boolean(res.needs_pin_setup));
    setNeedsPasswordSetup(Boolean(res.needs_password_setup));
    setPin("");
    setConfirmPin("");
    if (res.recovery_codes && res.recovery_codes.length > 0) {
      setRecoveryCodes(res.recovery_codes);
      setView("recovery_codes");
    } else {
      setView(2);
    }
  };

  useEffect(() => {
    let active = true;
    consumeGoogleRedirectResult()
      .then((idToken) => {
        if (active && idToken) {
          setGoogleLoading(true);
          return completeGoogleStep1(idToken);
        }
      })
      .catch((err) => {
        if (active) setError(mapFirebaseError(err));
      })
      .finally(() => {
        if (active) setGoogleLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleGoogleContinue = async () => {
    setError("");
    setInfoMsg("");
    setGoogleLoading(true);
    try {
      const idToken = await signInWithGoogle();
      if (idToken) {
        await completeGoogleStep1(idToken);
      }
    } catch (err) {
      handleApiError(err);
    } finally {
      setGoogleLoading(false);
    }
  };

  const handleCreateAccount = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await api.setupAccount({
        name,
        email,
        username,
        password,
        date_of_birth: dateOfBirth || null,
        turnstile_token: turnstileToken || undefined,
        website: honeypot,
        form_started_at: formStartedAt,
      });
      setStepToken(res.step_token);
      setRecoveryCodes(res.recovery_codes);
      setNeedsPinSetup(true);
      setNeedsPasswordSetup(false);
      setIdentifier(email);
      setPassword("");
      setView("recovery_codes");
    } catch (err) {
      handleApiError(err);
    } finally {
      resetTurnstile();
      setLoading(false);
    }
  };

  const handleStep1Login = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await api.step1Login({
        identifier,
        password,
        turnstile_token: turnstileToken || undefined,
        website: honeypot,
        form_started_at: formStartedAt,
      });
      setStepToken(res.step_token);
      setNeedsPinSetup(res.status === "pin_setup_required");
      setNeedsPasswordSetup(Boolean(res.needs_password_setup));
      setPassword("");
      setPin("");
      setConfirmPin("");
      setView(2);
    } catch (err) {
      handleApiError(err);
    } finally {
      resetTurnstile();
      setLoading(false);
    }
  };

  const handleStep2Submit = async (e) => {
    e.preventDefault();
    setError("");
    if (pin.length < 4) {
      setError("Enter a 4 to 6 digit PIN.");
      return;
    }
    if (needsPinSetup && pin !== confirmPin) {
      setError("PINs do not match.");
      return;
    }
    setLoading(true);
    try {
      const res = needsPinSetup
        ? await api.step2SetPin({ step_token: stepToken, pin, confirm_pin: confirmPin })
        : await api.step2VerifyPin({ step_token: stepToken, pin });
      setStepToken(res.step_token);
      setNeedsPasswordSetup(Boolean(res.needs_password_setup));
      setPin("");
      setConfirmPin("");
      setConfirmPassword("");
      setView(3);
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(false);
    }
  };

  const handleStep3Submit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = needsPasswordSetup
        ? await api.step3SetPassword({
            step_token: stepToken,
            password: confirmPassword,
          })
        : await api.step3VerifyPassword({
            step_token: stepToken,
            password: confirmPassword,
          });
      setConfirmPassword("");
      if (res?.requires_2fa) {
        setStepToken(res.step_token);
        setTotpCode("");
        setView("totp");
        return;
      }
      celebrate("coin");
      onAuthenticated(res.user);
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(false);
    }
  };

  const handleTotpSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await api.verify2faStep({ step_token: stepToken, code: totpCode });
      setTotpCode("");
      celebrate("coin");
      onAuthenticated(res.user);
    } catch (err) {
      handleApiError(err);
    } finally {
      setLoading(false);
    }
  };

  const handleSendOtp = async (purpose) => {
    setError("");
    setInfoMsg("");
    if (!forgotIdentifier.trim()) {
      setError("Enter your email or username first.");
      return;
    }
    setLoading(true);
    try {
      const res = await api.requestOtp({
        identifier: forgotIdentifier,
        purpose,
        turnstile_token: turnstileToken || undefined,
        website: honeypot,
        form_started_at: formStartedAt,
      });
      setOtpSent(true);
      setInfoMsg(res.message);
    } catch (err) {
      handleApiError(err);
    } finally {
      resetTurnstile();
      setLoading(false);
    }
  };

  const handleResetPassword = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await api.resetPassword({
        identifier: forgotIdentifier,
        code: resetCode,
        new_password: newPassword,
        turnstile_token: turnstileToken || undefined,
      });
      setNewPassword("");
      setResetCode("");
      resetToSignIn();
      setInfoMsg(res.message);
    } catch (err) {
      handleApiError(err);
    } finally {
      resetTurnstile();
      setLoading(false);
    }
  };

  const handleResetPin = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await api.resetPin({
        identifier: forgotIdentifier,
        verification_type: pinVerifyType,
        credential: resetCode,
        new_pin: newPin,
        turnstile_token: turnstileToken || undefined,
      });
      setNewPin("");
      setResetCode("");
      resetToSignIn();
      setInfoMsg(res.message);
    } catch (err) {
      handleApiError(err);
    } finally {
      resetTurnstile();
      setLoading(false);
    }
  };

  const handleVerifyIdentity = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await api.forgotVerifyIdentity({
        identifier: forgotIdentifier,
        code: resetCode,
        turnstile_token: turnstileToken || undefined,
      });
      setIdentityHint(res);
    } catch (err) {
      handleApiError(err);
    } finally {
      resetTurnstile();
      setLoading(false);
    }
  };

  const handleGoogleReset = async (action) => {
    setError("");
    if (action === "reset_pin" && newPin.length < 4) {
      setError("Enter your new 4 to 6 digit PIN first.");
      return;
    }
    if (action === "reset_password" && !newPassword) {
      setError("Enter your new strong password first.");
      return;
    }
    setGoogleLoading(true);
    try {
      const idToken = await signInWithGoogle();
      if (!idToken) return;
      const res = await api.resetWithGoogle({
        id_token: idToken,
        action,
        ...(action === "reset_pin" ? { new_pin: newPin } : { new_password: newPassword }),
      });
      setNewPin("");
      setNewPassword("");
      resetToSignIn();
      setInfoMsg(res.message);
    } catch (err) {
      handleApiError(err);
    } finally {
      setGoogleLoading(false);
    }
  };

  const copyRecoveryCodes = async () => {
    await navigator.clipboard.writeText(recoveryCodes.join("\n"));
    setCopiedCodes(true);
    setTimeout(() => setCopiedCodes(false), 2000);
  };

  const downloadRecoveryCodes = () => {
    const content = `InvestTrack One-Time Recovery Codes\nKeep these in a safe place. Each code works once.\n\n${recoveryCodes.join("\n")}\n`;
    const blob = new Blob([content], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "investtrack-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(url);
  };

  const stepNumber = typeof view === "number" ? view : null;

  return (
    <div className="auth-split">
      <aside className="auth-brand-panel">
        <div className="brand" style={{ position: "relative", zIndex: 1 }}>
          <span className="brand-icon" style={{ background: "rgba(255,255,255,0.18)" }}>
            <TrendingUp size={18} />
          </span>
          <span>InvestTrack</span>
        </div>

        <div className="auth-brand-copy">
          <h1>One calm place for every rupee you invest.</h1>
          <p>
            Track Indian stocks, mutual fund SIPs, fixed deposits, LIC policies, and more with XIRR, maturity alerts, and local-first privacy.
          </p>
        </div>

        <div className="auth-feature-list">
          <div className="auth-feature-item">
            <ShieldCheck size={17} />
            <span>3-step authentication with Argon2 &amp; PIN protection</span>
          </div>
          <div className="auth-feature-item">
            <Lock size={17} />
            <span>Private storage &amp; password-protected saved copies</span>
          </div>
        </div>
      </aside>

      <div className="auth-form-panel">
        <div className="auth-card card">
          <div className="auth-top">
            <div className="brand">
              <span className="brand-icon">
                <TrendingUp size={18} />
              </span>
              <span>InvestTrack</span>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={toggleTheme}
              aria-label="Toggle theme"
            >
              {theme === "light" ? <Moon size={16} /> : <Sun size={16} />}
            </button>
          </div>

          {stepNumber && (
            <div className="auth-step-dots" aria-label={`Step ${stepNumber} of 3`}>
              <span className="auth-step-label">Step {stepNumber} of 3</span>
              <div className="auth-dots-row">
                {[1, 2, 3].map((s) => (
                  <span
                    key={s}
                    className={`auth-step-dot ${
                      s === stepNumber ? "active" : s < stepNumber ? "done" : ""
                    }`}
                  />
                ))}
              </div>
            </div>
          )}

        {lockoutSeconds > 0 && (
          <div className="alert-banner alert-error">
            Locked out. Retry in {Math.floor(lockoutSeconds / 60)}m{" "}
            {lockoutSeconds % 60}s.
          </div>
        )}
        {error && lockoutSeconds === 0 && (
          <div className="alert-banner alert-error">{error}</div>
        )}
        {infoMsg && <div className="alert-banner alert-success">{infoMsg}</div>}

        {/* STEP 1: Sign Up or Sign In */}
        {view === 1 && (
          <>
            <GoogleButton
              loading={googleLoading}
              disabled={lockoutSeconds > 0}
              onClick={handleGoogleContinue}
            />
            {!isFirebaseConfigured() && (
              <p className="text-muted" style={{ fontSize: "0.75rem", textAlign: "center", marginTop: "0.35rem" }}>
                Add Firebase config in <code>frontend/.env</code> to enable Google sign-in.
              </p>
            )}
            <div className="auth-divider">
              <span>or</span>
            </div>
            <div className="segmented-control" style={{ marginBottom: "1rem" }} role="tablist" aria-label="Authentication mode">
            <button
              type="button"
              role="tab"
              aria-selected={step1Mode === "signup"}
              className={`segmented-btn ${step1Mode === "signup" ? "active" : ""}`}
              onClick={() => {
                setError("");
                setInfoMsg("");
                setStep1Mode("signup");
              }}
            >
              Sign Up
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={step1Mode === "signin"}
              className={`segmented-btn ${step1Mode === "signin" ? "active" : ""}`}
              onClick={() => {
                setError("");
                setInfoMsg("");
                setStep1Mode("signin");
              }}
            >
              Sign In
            </button>
          </div>
          </>
        )}

        {view === 1 && step1Mode === "signup" && (
          <form onSubmit={handleCreateAccount} className="auth-form">
            <h2 className="auth-title">Create your account</h2>
            <p className="auth-sub">
              Set up your account to keep all your investments in one safe place.
            </p>
            <div className="form-group">
              <label className="form-label" htmlFor="setup-name">Full Name</label>
              <input
                id="setup-name"
                className="input"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Alex Joseph"
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="setup-email">Email</label>
              <input
                id="setup-email"
                type="email"
                className="input"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="setup-username">Username</label>
              <input
                id="setup-username"
                className="input"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. alexj"
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="setup-dob">Date of birth (optional)</label>
              <input
                id="setup-dob"
                type="date"
                className="input"
                min="1900-01-01"
                max={new Date().toISOString().slice(0, 10)}
                value={dateOfBirth}
                onChange={(e) => setDateOfBirth(e.target.value)}
              />
              <span className="text-muted" style={{ fontSize: "0.76rem" }}>
                Used to protect the files you download. Only you can see it.
              </span>
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="setup-password">
                Password (min 10 chars, upper, lower, number, symbol)
              </label>
              <PasswordInput
                id="setup-password"
                value={password}
                onChange={setPassword}
                autoComplete="new-password"
                showStrength
              />
            </div>
            <input
              type="text"
              name="website"
              value={honeypot}
              onChange={(e) => setHoneypot(e.target.value)}
              tabIndex={-1}
              autoComplete="off"
              aria-hidden="true"
              style={{ position: "absolute", left: "-9999px", width: 1, height: 1, opacity: 0 }}
            />
            <TurnstileWidget onToken={setTurnstileToken} resetKey={turnstileResetKey} />
            <button type="submit" className="btn btn-primary" disabled={loading || !turnstileReady}>
              {loading ? "Creating account..." : "Create Account & Continue"}
            </button>
          </form>
        )}

        {view === 1 && step1Mode === "signin" && (
          <form onSubmit={handleStep1Login} className="auth-form">
            <h2 className="auth-title">Sign in</h2>
            <p className="auth-sub">Enter your email or username and password.</p>
            <input
              type="text"
              name="website"
              value={honeypot}
              onChange={(e) => setHoneypot(e.target.value)}
              tabIndex={-1}
              autoComplete="off"
              aria-hidden="true"
              style={{ position: "absolute", left: "-9999px", width: 1, height: 1, opacity: 0 }}
            />
            <div className="form-group">
              <label className="form-label" htmlFor="login-id">Email or Username</label>
              <input
                id="login-id"
                className="input"
                required
                autoComplete="username"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="Email or username"
              />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="login-pw">Password</label>
              <PasswordInput
                id="login-pw"
                value={password}
                onChange={setPassword}
              />
            </div>
            <TurnstileWidget onToken={setTurnstileToken} resetKey={turnstileResetKey} />
            <button
              type="submit"
              className="btn btn-primary"
              disabled={loading || lockoutSeconds > 0 || !turnstileReady}
            >
              {loading ? "Verifying..." : "Continue to PIN"}
            </button>
            <div className="auth-links">
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  setError("");
                  setInfoMsg("");
                  setForgotIdentifier(identifier);
                  setView("forgot_password");
                }}
              >
                Forgot password?
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  setError("");
                  setInfoMsg("");
                  setForgotIdentifier(identifier);
                  setView("forgot_identity");
                }}
              >
                Forgot email/username?
              </button>
            </div>
          </form>
        )}

        {/* RECOVERY CODES (shown once after setup) */}
        {view === "recovery_codes" && (
          <div className="auth-form">
            <h2 className="auth-title" style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
              <ShieldCheck size={20} className="text-gain" /> Save your backup codes
            </h2>
            <p className="auth-sub">
              Each code works once to recover your password or PIN if email verification isn&apos;t available. They will not be shown again.
            </p>
            <div className="recovery-grid">
              {recoveryCodes.map((c) => (
                <code key={c} className="recovery-code">
                  {c}
                </code>
              ))}
            </div>
            <div style={{ display: "flex", gap: "0.5rem" }}>
              <button type="button" className="btn btn-secondary" style={{ flex: 1 }} onClick={copyRecoveryCodes}>
                {copiedCodes ? <Check size={15} /> : <Copy size={15} />}
                {copiedCodes ? "Copied" : "Copy"}
              </button>
              <button type="button" className="btn btn-secondary" style={{ flex: 1 }} onClick={downloadRecoveryCodes}>
                <Download size={15} /> Download
              </button>
            </div>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setView(2)}
            >
              I saved them — Continue to Step 2
            </button>
          </div>
        )}

        {/* STEP 2: PIN */}
        {view === 2 && (
          <form onSubmit={handleStep2Submit} className="auth-form">
            <h2 className="auth-title">
              {needsPinSetup ? "Set your 4–6 digit PIN" : "Enter your PIN"}
            </h2>
            <p className="auth-sub">
              {needsPinSetup
                ? "Choose a 4 to 6 digit PIN (avoid 0000 or 1234)."
                : "Use the keypad or keyboard to enter your security PIN."}
            </p>

            <PinKeypad value={pin} onChange={setPin} label="Security PIN" />

            {needsPinSetup && (
              <div className="form-group">
                <label className="form-label">Confirm PIN</label>
                <PinKeypad
                  value={confirmPin}
                  onChange={setConfirmPin}
                  label="Confirm Security PIN"
                />
              </div>
            )}

            <button
              type="submit"
              className="btn btn-primary"
              disabled={loading || lockoutSeconds > 0}
            >
              {loading ? "Verifying PIN..." : needsPinSetup ? "Save PIN & Continue" : "Verify PIN"}
            </button>

            <div className="auth-links">
              {!needsPinSetup && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setError("");
                    setInfoMsg("");
                    setForgotIdentifier(identifier);
                    setView("forgot_pin");
                  }}
                >
                  Forgot PIN?
                </button>
              )}
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={resetToSignIn}
              >
                <ArrowLeft size={14} /> Back to sign in
              </button>
            </div>
          </form>
        )}

        {/* STEP 3: Password Confirmation or First-time App Password Setup */}
        {view === 3 && (
          <form onSubmit={handleStep3Submit} className="auth-form">
            <h2 className="auth-title" style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
              <Lock size={18} />{" "}
              {needsPasswordSetup ? "Create your app password" : "Confirm your password"}
            </h2>
            <p className="auth-sub">
              {needsPasswordSetup
                ? "Extra protection for your financial data. Used for Step 3 unlock and Backup/Restore."
                : "Final step: re-enter your account password to unlock your portfolio."}
            </p>
            <div className="form-group">
              <label className="form-label" htmlFor="step3-pw">
                {needsPasswordSetup
                  ? "App Password (min 10 chars, upper, lower, number, symbol)"
                  : "Password"}
              </label>
              <PasswordInput
                id="step3-pw"
                value={confirmPassword}
                onChange={setConfirmPassword}
                autoComplete={needsPasswordSetup ? "new-password" : "current-password"}
                showStrength={needsPasswordSetup}
              />
            </div>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={loading || lockoutSeconds > 0}
            >
              {loading
                ? "Unlocking..."
                : needsPasswordSetup
                ? "Save App Password & Unlock"
                : "Unlock InvestTrack"}
            </button>
            <div className="auth-links">
              {!needsPasswordSetup && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setError("");
                    setInfoMsg("");
                    setForgotIdentifier(identifier);
                    setView("forgot_password");
                  }}
                >
                  Forgot password?
                </button>
              )}
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={resetToSignIn}
              >
                <ArrowLeft size={14} /> Back to sign in
              </button>
            </div>
          </form>
        )}

        {/* STEP 4 (optional): TOTP Two-Factor Authentication */}
        {view === "totp" && (
          <form onSubmit={handleTotpSubmit} className="auth-form">
            <h2 className="auth-title" style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
              <ShieldCheck size={18} /> Extra security code
            </h2>
            <p className="auth-sub">
              Enter the 6-digit code from your phone app, or one of your backup codes.
            </p>
            <div className="form-group">
              <label className="form-label" htmlFor="totp-code">Security code or backup code</label>
              <input
                id="totp-code"
                className="input"
                required
                autoFocus
                autoComplete="one-time-code"
                value={totpCode}
                onChange={(e) => setTotpCode(e.target.value)}
                placeholder="123456 or XXXX-XXXX"
              />
            </div>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={loading || lockoutSeconds > 0}
            >
              {loading ? "Verifying..." : "Verify & Unlock"}
            </button>
            <div className="auth-links">
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={resetToSignIn}
              >
                <ArrowLeft size={14} /> Back to sign in
              </button>
            </div>
          </form>
        )}

        {/* FORGOT PASSWORD */}
        {view === "forgot_password" && (
          <form onSubmit={handleResetPassword} className="auth-form">
            <h2 className="auth-title">Reset Password</h2>
            <p className="auth-sub">
              Get a 6-digit verification code by email (or use a backup code).
            </p>
            <div className="form-group">
              <label className="form-label">Email or Username</label>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  value={forgotIdentifier}
                  onChange={(e) => setForgotIdentifier(e.target.value)}
                  placeholder="Email or username"
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={loading || !turnstileReady}
                  onClick={() => handleSendOtp("reset_password")}
                >
                  {otpSent ? "Resend code" : "Send code"}
                </button>
              </div>
            </div>
            <div className="form-group">
              <label className="form-label">6-digit verification code or backup code</label>
              <input
                className="input"
                required
                value={resetCode}
                onChange={(e) => setResetCode(e.target.value)}
                placeholder="e.g. 482910 or ABCD-EFGH"
              />
            </div>
            <div className="form-group">
              <label className="form-label">New Strong Password</label>
              <PasswordInput
                value={newPassword}
                onChange={setNewPassword}
                autoComplete="new-password"
                showStrength
              />
            </div>
            <TurnstileWidget onToken={setTurnstileToken} resetKey={turnstileResetKey} />
            <button type="submit" className="btn btn-primary" disabled={loading || !turnstileReady}>
              {loading ? "Resetting..." : "Reset Password"}
            </button>
            <GoogleButton
              label="Or verify with Google"
              loading={googleLoading}
              onClick={() => handleGoogleReset("reset_password")}
            />
            <button type="button" className="btn btn-ghost btn-sm" onClick={resetToSignIn}>
              <ArrowLeft size={14} /> Back to sign in
            </button>
          </form>
        )}

        {/* FORGOT PIN */}
        {view === "forgot_pin" && (
          <form onSubmit={handleResetPin} className="auth-form">
            <h2 className="auth-title">Reset PIN</h2>
            <p className="auth-sub">
              Verify it&apos;s you with your password, an email code, or a backup code.
            </p>
            <div className="form-group">
              <label className="form-label">Email or Username</label>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  value={forgotIdentifier}
                  onChange={(e) => setForgotIdentifier(e.target.value)}
                  placeholder="Email or username"
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={loading || !turnstileReady}
                  onClick={() => handleSendOtp("reset_pin")}
                >
                  Send code
                </button>
              </div>
            </div>
            <div className="form-group">
              <label className="form-label">Verification Method</label>
              <select
                className="select"
                value={pinVerifyType}
                onChange={(e) => setPinVerifyType(e.target.value)}
              >
                <option value="otp">6-digit email code</option>
                <option value="recovery">One-time backup code</option>
                <option value="password">Account Password</option>
              </select>
            </div>
            <div className="form-group">
              <label className="form-label">
                {pinVerifyType === "password"
                  ? "Account Password"
                  : pinVerifyType === "recovery"
                  ? "Backup code"
                  : "6-digit verification code"}
              </label>
              <input
                type={pinVerifyType === "password" ? "password" : "text"}
                className="input"
                required
                value={resetCode}
                onChange={(e) => setResetCode(e.target.value)}
              />
            </div>
            <div className="form-group">
              <label className="form-label">New 4–6 Digit PIN</label>
              <PinKeypad value={newPin} onChange={setNewPin} label="New PIN" />
            </div>
            <TurnstileWidget onToken={setTurnstileToken} resetKey={turnstileResetKey} />
            <button type="submit" className="btn btn-primary" disabled={loading || !turnstileReady}>
              {loading ? "Resetting PIN..." : "Reset PIN"}
            </button>
            <GoogleButton
              label="Or verify with Google"
              loading={googleLoading}
              onClick={() => handleGoogleReset("reset_pin")}
            />
            <button type="button" className="btn btn-ghost btn-sm" onClick={resetToSignIn}>
              <ArrowLeft size={14} /> Back to sign in
            </button>
          </form>
        )}

        {/* FORGOT IDENTITY */}
        {view === "forgot_identity" && (
          <form onSubmit={handleVerifyIdentity} className="auth-form">
            <h2 className="auth-title">Find Email / Username</h2>
            <p className="auth-sub">
              Enter the email or username you remember to get a verification code, or use a backup code.
            </p>
            <div className="form-group">
              <label className="form-label">Known Email or Username</label>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  value={forgotIdentifier}
                  onChange={(e) => setForgotIdentifier(e.target.value)}
                  placeholder="Email or username"
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={loading || !turnstileReady}
                  onClick={() => handleSendOtp("forgot_identity")}
                >
                  Send code
                </button>
              </div>
            </div>
            <div className="form-group">
              <label className="form-label">6-digit verification code or backup code</label>
              <input
                className="input"
                required
                value={resetCode}
                onChange={(e) => setResetCode(e.target.value)}
              />
            </div>
            {identityHint && (
              <div className="alert-banner alert-success">
                Email: <strong>{identityHint.email_hint}</strong> • Username:{" "}
                <strong>{identityHint.username_hint}</strong>
              </div>
            )}
            <TurnstileWidget onToken={setTurnstileToken} resetKey={turnstileResetKey} />
            <button type="submit" className="btn btn-primary" disabled={loading || !turnstileReady}>
              Verify &amp; Show Hint
            </button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={resetToSignIn}>
              <ArrowLeft size={14} /> Back to sign in
            </button>
          </form>
        )}
        </div>
      </div>
    </div>
  );
}
