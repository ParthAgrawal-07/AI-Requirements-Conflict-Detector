import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { ApiError, apiFetch } from "../../api/client";
import { Button } from "../../components/Button";
import { AuthLayout } from "./AuthLayout";
import { Field } from "./Field";
import { PasswordInput } from "./PasswordInput";

const message = (caught: unknown) =>
  caught instanceof ApiError ? caught.message : "That did not work. Try again.";

/** "Forgot your password?", step 1 (ADR-75). It says the same whether or not the address has an
 *  account, as the API does. */
export function ForgotPasswordPage() {
  const from = useLocation().state as { email?: unknown } | null;
  const [email, setEmail] = useState(typeof from?.email === "string" ? from.email : "");
  const [minutes, setMinutes] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const sent = await apiFetch<{ expires_in_minutes: number }>("/auth/password/forgot", {
        method: "POST",
        json: { email: email.trim() },
      });
      setMinutes(sent.expires_in_minutes);
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  };

  if (minutes !== null) {
    return (
      <AuthLayout>
        <h1>Check your inbox</h1>
        <p role="status">
          If <strong>{email.trim()}</strong> has an account, a link to set a new password is on its
          way. It works once and expires in {minutes} minutes.
        </p>
        <p className="muted">
          No e-mail after a few minutes? Check your spam folder, or{" "}
          <button type="button" className="link-button" onClick={() => setMinutes(null)}>
            try again
          </button>
          .
        </p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout>
      <h1>Forgot your password?</h1>
      <p className="muted">Enter your work email and we send you a link to set a new one.</p>
      {error && <p className="form-error" role="alert">{error}</p>}
      <form onSubmit={submit}>
        <Field id="forgot-email" label="Work email">
          <input
            id="forgot-email"
            className="input"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </Field>
        <Button type="submit" variant="primary" className="btn-block" loading={busy}>
          Send the link
        </Button>
      </form>
      <p className="auth-footnote"><Link to="/login">Back to sign in</Link></p>
    </AuthLayout>
  );
}

/** Step 2: the page the e-mail links to (/reset-password?token=…). The token leaves the address
 *  bar at once, so it does not stay in the history. */
export function ResetPasswordPage() {
  const [params, setParams] = useSearchParams();
  const [token] = useState(() => params.get("token")?.trim() ?? "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [linkDead, setLinkDead] = useState(!token);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (params.has("token")) setParams({}, { replace: true });
  }, [params, setParams]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await apiFetch<void>("/auth/password/reset", { method: "POST", json: { token, password } });
      setDone(true);
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "reset_invalid") setLinkDead(true);
      else setError(message(caught));
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <AuthLayout>
        <h1>Your new password is set</h1>
        <p role="status">You are signed out everywhere. Sign in with the new password.</p>
        <Link to="/login" className="btn btn-primary btn-block">Sign in</Link>
      </AuthLayout>
    );
  }
  if (linkDead) {
    return (
      <AuthLayout>
        <h1>This link does not work</h1>
        <p role="alert">It is incomplete, already used or expired.</p>
        <Link to="/forgot-password" className="btn btn-primary btn-block">Get a new link</Link>
      </AuthLayout>
    );
  }
  return (
    <AuthLayout>
      <h1>Set a new password</h1>
      {error && <p className="form-error" role="alert">{error}</p>}
      <form onSubmit={submit}>
        <Field id="reset-password" label="New password" hint="At least 12 characters.">
          <PasswordInput
            id="reset-password"
            className="input"
            autoComplete="new-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </Field>
        <Button type="submit" variant="primary" className="btn-block" loading={busy}>
          Save password
        </Button>
      </form>
    </AuthLayout>
  );
}
