import React, { useEffect, useState } from "react";
import { api } from "../services/api.js";
import BrandLogo from "../components/BrandLogo.jsx";
import { Wordmark } from "./BrandMark.jsx";

export default function AuthScreen({ initialMode = "login", onAuthenticated, onNavigate, theme, onToggleTheme, lockMode = false }) {
  const [mode, setMode] = useState(initialMode);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  useEffect(() => {
    if (!lockMode) setMode(initialMode);
  }, [initialMode, lockMode]);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "register" && password.length < 8) {
        setError("Password must be at least 8 characters.");
        return;
      }
      const session = mode === "login"
        ? await api.login({ email, password })
        : await api.register({ email, name, password });
      onAuthenticated(session.user);
    } catch (requestError) {
      if (requestError?.waking) {
        setError("The service may be waking up. Nothing was submitted. Wait a moment and try again.");
      } else if (requestError?.status === 401) {
        setError("The email or password was not accepted.");
      } else if (requestError?.uncertain) {
        setError("The service did not confirm the result. Check the current record before deciding again. Nothing has been marked successful or failed.");
      } else {
        setError(requestError.message || "Sign in failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  function switchMode() {
    const next = mode === "login" ? "register" : "login";
    setError("");
    if (lockMode) setMode(next);
    else onNavigate({ page: next });
  }

  const providerLabel = mode === "login" ? "Sign in" : "Sign up";

  return (
    <div className="auth-screen" data-theme={theme}>
      <div className="auth-frame">
        <div className="auth-brand">
          <button className="wordmark auth-logo" onClick={() => onNavigate({ page: "home" })} type="button">
            <BrandLogo glow size={64} />
          </button>
        </div>
        <h2>{mode === "login" ? "Sign in" : "Create account"}</h2>
        <div className="auth-providers">
          <button className="auth-provider" type="button">
            <GitHubMark />
            {providerLabel} with GitHub
          </button>
          <button className="auth-provider" type="button">
            <GoogleMark />
            {providerLabel} with Google
          </button>
        </div>
        <p className="auth-or"><span>OR</span></p>
        <form className="auth-form auth-stack" onSubmit={submit}>
          {mode === "register" && (
            <label>
              <span className="sr-only">Your name</span>
              <input autoComplete="name" onChange={(event) => setName(event.target.value)} placeholder="Your name" required value={name} />
            </label>
          )}
          <label>
            <span className="sr-only">Email address</span>
            <input autoComplete="email" onChange={(event) => setEmail(event.target.value)} placeholder="Email address" required type="email" value={email} />
          </label>
          <label>
            <span className="sr-only">Password</span>
            <span className="auth-password">
              <input
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                minLength={mode === "register" ? 8 : 1}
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

function GitHubMark() {
  return (
    <svg aria-hidden="true" fill="currentColor" height="16" viewBox="0 0 16 16" width="16">
      <path d="M8 0a8 8 0 0 0-2.53 15.59c.4.07.55-.17.55-.39v-1.36c-2.23.48-2.7-1.07-2.7-1.07-.36-.93-.89-1.18-.89-1.18-.73-.5.06-.49.06-.49.8.06 1.23.83 1.23.83.72 1.23 1.88.87 2.34.67.07-.52.28-.87.5-1.07-1.78-.2-3.65-.89-3.65-3.96 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.03 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.28.82 2.15 0 3.08-1.87 3.75-3.66 3.95.29.25.54.73.54 1.48v2.19c0 .22.15.47.55.39A8 8 0 0 0 8 0Z" />
    </svg>
  );
}

function GoogleMark() {
  return (
    <svg aria-hidden="true" height="16" viewBox="0 0 16 16" width="16">
      <path d="M15.7 8.2c0-.55-.05-1.08-.14-1.59H8v3.01h4.32a3.7 3.7 0 0 1-1.6 2.43v2.01h2.59c1.52-1.4 2.39-3.46 2.39-5.86Z" fill="#4285F4" />
      <path d="M8 16c2.16 0 3.97-.72 5.3-1.94l-2.59-2.01c-.72.48-1.64.77-2.71.77-2.08 0-3.85-1.4-4.48-3.29H.84v2.07A8 8 0 0 0 8 16Z" fill="#34A853" />
      <path d="M3.52 9.53A4.8 4.8 0 0 1 3.27 8c0-.53.09-1.04.25-1.53V4.4H.84A8 8 0 0 0 .84 11.6l2.68-2.07Z" fill="#FBBC05" />
      <path d="M8 3.18c1.17 0 2.23.4 3.06 1.2l2.29-2.29A8 8 0 0 0 .84 4.4l2.68 2.07C4.15 4.58 5.92 3.18 8 3.18Z" fill="#EA4335" />
    </svg>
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
  const message = error?.waking
    ? "The service may be waking up. Wait a moment and try again."
    : error?.uncertain
      ? "The API outcome is uncertain."
      : error?.message || "The API could not be reached.";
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
