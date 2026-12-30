import { PasswordInput } from "./PasswordInput";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "../../api/client";
import { useAuth } from "../../app/auth";
import { Button } from "../../components/Button";
import { AuthLayout, AuthSwitch, useOpenSignup, usePasswordReset } from "./AuthLayout";

// Only ever return to a path inside this app. "//host" and "/\host" are read as another site
// (react-router GHSA-wrjc-x8rr-h8h6), and history state is not ours alone to write.
function inAppPath(value: unknown): string {
  if (typeof value !== "string") return "/";
  const safe = value.startsWith("/") && !value.startsWith("//") && !value.includes("\\");
  return safe ? value : "/";
}

/** Sign in (US-19). One generic message for a wrong e-mail or password, as the API gives. */
export function LoginPage() {
  const { login, expired } = useAuth();
  const openSignup = useOpenSignup();
  const passwordReset = usePasswordReset();
  const navigate = useNavigate();
  const location = useLocation();
  const returnTo = inAppPath((location.state as { from?: unknown } | null)?.from);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [step, setStep] = useState<"password" | "app" | "recovery">("password");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(email.trim(), password, step === "password" ? undefined : code);
      navigate(returnTo, { replace: true });
    } catch (caught) {
      setCode("");
      if (caught instanceof ApiError && caught.code === "two_step_required") {
        setStep((current) => (current === "password" ? "app" : current));
        return; // `finally` still runs
      }
      setError(caught instanceof ApiError ? caught.message : "Sign-in failed. Try again.");
    } finally {
      setBusy(false);
    }
  };

  if (step !== "password") {
    const other = step === "app" ? "recovery" : "app";
    return (
      <AuthLayout>
        <h1>Two-step sign-in</h1>
        <p className="muted">
          {step === "app"
            ? "Enter the 6 digits your authenticator app shows for CohereSpace."
            : "Enter one of the recovery codes you saved. Each works once."}
        </p>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <form onSubmit={submit}>
          <div className="field">
            <label htmlFor="login-code">{step === "app" ? "Code from the app" : "Recovery code"}</label>
            <input
              key={step}
              id="login-code"
              className="input"
              autoFocus
              required
              autoComplete="one-time-code"
              inputMode={step === "app" ? "numeric" : "text"}
              spellCheck={false}
              maxLength={32}
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
          </div>
          <Button type="submit" variant="primary" className="btn-block" loading={busy}>
            Sign in
          </Button>
        </form>
        <div className="button-row auth-footnote">
          <Button size="sm" variant="ghost" onClick={() => { setStep(other); setCode(""); setError(null); }}>
            {other === "recovery" ? "Use a recovery code" : "Use the app"}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => { setStep("password"); setPassword(""); setCode(""); setError(null); }}>
            Back
          </Button>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout>
      <h1>Welcome back</h1>
      <p className="muted">Sign in to your workspace.</p>
      <AuthSwitch />
      {expired && !error && (
        <p className="form-error" role="status">
          Your session ended. Sign in again to continue.
        </p>
      )}
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <form onSubmit={submit}>
        <div className="field">
          <label htmlFor="login-email">Work email</label>
          <input
            id="login-email"
            className="input"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="login-password">Password</label>
          <PasswordInput
            id="login-password"
            className="input"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>
        <Button type="submit" variant="primary" className="btn-block" loading={busy}>
          Sign in
        </Button>
      </form>
      {passwordReset && (
        <p className="auth-footnote">
          <Link to="/forgot-password" state={{ email: email.trim() }}>Forgot your password?</Link>
        </p>
      )}
      {openSignup ? (
        <p className="muted auth-footnote">
          New here? <Link to="/register">Create an account</Link> for your organisation, or{" "}
          <Link to="/signup">use a join code</Link> to join your team.
        </p>
      ) : (
        <p className="muted auth-footnote">
          New here? You need a join code from your project manager.{" "}
          <Link to="/signup">Use a code</Link>
        </p>
      )}
    </AuthLayout>
  );
}
