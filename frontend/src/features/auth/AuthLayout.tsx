import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink } from "react-router-dom";
import { apiFetch } from "../../api/client";
import type { SignupOptions } from "../../api/types";
import { Badge } from "../../components/Badge";
import { BrandMark } from "../../components/BrandMark";

const useSignupOptions = () =>
  useQuery({
    queryKey: ["auth", "signup-options"],
    queryFn: () => apiFetch<SignupOptions>("/auth/signup-options"),
    staleTime: Infinity,
    retry: false,
  });

/** Whether this server offers open sign-up (ADR-37): `undefined` until it answers, and `false`
 *  if asking fails, so a server without the setting never shows a form it would refuse. */
export function useOpenSignup(): boolean | undefined {
  const { data, isError } = useSignupOptions();
  if (isError) return false;
  return data?.open_signup;
}

/** Whether this server can e-mail a link for a new password (ADR-75). */
export const usePasswordReset = () => useSignupOptions().data?.password_reset === true;

/** The two-panel frame of the Sign in board: on the left, a short replay of what the product does
 *  (two requirements read, the clash found, a person left to decide); the form on the right. */
export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="auth-layout">
      <aside className="auth-art">
        <Link className="auth-brand" to="/">
          <BrandMark size={34} />
          CohereSpace
        </Link>
        <div className="auth-story">
          <p className="auth-tagline">Catch conflicts <em>before you build.</em></p>
          <p className="auth-caption">AI flags the difference. Your team decides what to change.</p>
        </div>
        <AnalysisDemo />
      </aside>
      <main className="auth-panel">
        <div className="auth-form">
          <Link to="/" className="auth-brand auth-brand-compact">
            <BrandMark size={31} />
            CohereSpace
          </Link>
          {children}
        </div>
      </main>
    </div>
  );
}

function AnalysisDemo() {
  return (
    <div className="pair-demo" aria-hidden="true">
      <article className="pair-card pair-a">
        <header>
          <span className="row-key">REQ-014</span>
          <Badge tone="approved">Approved v2</Badge>
        </header>
        <p>
          A signed-in session shall stay open for <mark>30 minutes</mark> without activity.
        </p>
      </article>
      <div className="pair-link">
        <span className="pair-verdict">
          <Badge tone="conflict">Conflicting</Badge>
          <span className="pair-by">Found by AI analysis</span>
        </span>
      </div>
      <article className="pair-card pair-b">
        <header>
          <span className="row-key">REQ-031</span>
          <Badge tone="proposed">Proposed</Badge>
        </header>
        <p>
          The banking app shall sign the user out after <mark>5 minutes</mark> of inactivity.
        </p>
      </article>
    </div>
  );
}

/** "Sign in | Create account | Join with a code" switch shared by the account screens (links,
 *  not ARIA tabs: each is its own page with its own URL). "Create account" appears only when the
 *  server has open sign-up on. */
export function AuthSwitch() {
  const openSignup = useOpenSignup();
  return (
    <nav className="tab-list auth-switch" aria-label="Account">
      <NavLink to="/login" className="tab">
        Sign in
      </NavLink>
      {openSignup && (
        <NavLink to="/register" className="tab">
          Create account
        </NavLink>
      )}
      <NavLink to="/signup" className="tab">
        Join with a code
      </NavLink>
    </nav>
  );
}
