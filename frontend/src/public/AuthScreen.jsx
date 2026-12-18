import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../services/api.js";
import { otherAuthPage } from "../services/navigation.js";
import BrandLogo from "../components/BrandLogo.jsx";
import { Wordmark } from "./BrandMark.jsx";

export default function AuthScreen({ initialMode = "login", onAuthenticated, onNavigate, theme }) {
  const [mode, setMode] = useState(initialMode === "register" ? "register" : "login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const submitLock = useRef(false);

  useLayoutEffect(() => {
    setMode(initialMode === "register" ? "register" : "login");
  }, [initialMode]);

  useEffect(() => {
    api.ensureClient().catch(() => {});
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (submitLock.current) return;
    submitLock.current = true;
    const form = new FormData(event.currentTarget);
    const submittedName = String(form.get("name") || name).trim();
    const submittedEmail = String(form.get("email") || email).trim();
    const submittedPassword = String(form.get("password") || password);
    setName(submittedName);
    setEmail(submittedEmail);
    setPassword(submittedPassword);
    setBusy(true);
    setError("");
    try {
      if (mode === "register" && submittedPassword.length < 8) {
        setError("Password must be at least 8 characters.");
        return;
      }
      const session = mode === "login"
        ? await api.login({ email: submittedEmail, password: submittedPassword })
        : await api.register({ email: submittedEmail, name: submittedName, password: submittedPassword });
      onAuthenticated(session.user);
    } catch (requestError) {
      if (requestError?.waking) {
        setError("The service may be waking up. Nothing was submitted. Wait a moment and try again.");
      } else if (requestError?.status === 401) {
        setError("Those sign-in details were not accepted. Check the email and password, or create an account.");
      } else if (requestError?.status === 429) {
        const seconds = Number.parseInt(String(requestError.retryAfter || ""), 10);
        const wait = Number.isFinite(seconds) && seconds > 0 && seconds <= 3600
          ? ` Try again in ${seconds} seconds.`
          : " Try again later.";
        setError(`Too many attempts.${wait}`);
      } else if (requestError?.uncertain) {
        setError("The service did not confirm the result. Check the current record before deciding again. Nothing has been marked successful or failed.");
      } else {
        setError(requestError.message || "Sign in failed.");
      }
    } finally {
      submitLock.current = false;
      setBusy(false);
    }
  }

  function switchMode() {
    const next = otherAuthPage(mode);
    setError("");
    setMode(next);
    onNavigate({ page: next });
  }

  return (
    <div className="auth-screen" data-theme={theme}>
      <div className="auth-frame">
        <div className="auth-brand">
          <button className="wordmark auth-logo" onClick={() => onNavigate({ page: "home" })} type="button">
            <BrandLogo glow size={64} />
          </button>
        </div>
        <h2>{mode === "login" ? "Sign in" : "Create account"}</h2>
        <form className="auth-form auth-stack" onSubmit={submit}>
          {mode === "register" && (
            <label>
              <span className="sr-only">Your name</span>
              <input autoComplete="name" name="name" onChange={(event) => setName(event.target.value)} placeholder="Your name" required value={name} />
            </label>
          )}
          <label>
            <span className="sr-only">Email address</span>
            <input autoComplete="email" name="email" onChange={(event) => setEmail(event.target.value)} placeholder="Email address" required type="email" value={email} />
          </label>
          <label>
            <span className="sr-only">Password</span>
            <span className="auth-password">
              <input
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                minLength={mode === "register" ? 8 : 1}
                name="password"
                onChange={(event) => setPassword(event.target.value)}
                placeholder="Password"
                required
                type={showPassword ? "text" : "password"}
                value={password}
              />
              <button
                aria-label={showPassword ? "Hide password" : "Show password"}
                className="auth-eye"
                onClick={() => setShowPassword((value) => !value)}
                type="button"
              >
                <EyeMark open={showPassword} />
              </button>
            </span>
          </label>
          {mode === "register" && <p className="field-hint">At least 8 characters.</p>}
          {error && <div className="auth-error" role="alert">{error}</div>}
          <button className="as-button as-button-primary auth-submit" disabled={busy} type="submit">
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>
        <p className="auth-switch">
          {mode === "login" ? "New to AgentShield?" : "Already have an account?"}{" "}
          <button onClick={switchMode} type="button">{mode === "login" ? "Create an account" : "Sign in"}</button>
        </p>
      </div>
    </div>
  );
}

function EyeMark({ open }) {
  return (
    <svg aria-hidden="true" fill="none" height="18" stroke="currentColor" strokeWidth="1.5" viewBox="0 0 24 24" width="18">
      <path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z" />
      <circle cx="12" cy="12" r="2.5" />
      {open ? null : <path d="M4 20 20 4" />}
    </svg>
  );
}

export function ConnectionScreen({ error, onRetry, onNavigate, theme }) {
  const message = error?.message
    || (error?.waking
      ? "The service may be waking up. Wait a moment and try again."
      : "The API could not be reached.");
  return (
    <div className="auth-screen auth-screen-single" data-theme={theme}>
      <section className="auth-form-panel">
        <Wordmark onClick={() => onNavigate({ page: "home" })} />
        <h2>Can’t connect to AgentShield</h2>
        <p>{message}</p>
        <p className="field-hint">The dashboard uses the same-origin API route.</p>
        <button className="as-button as-button-primary" onClick={onRetry} type="button">Try again</button>
      </section>
    </div>
  );
}
