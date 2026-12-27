import { Component, useEffect, type ReactNode } from "react";
import { useRouteError } from "react-router-dom";
import { Button } from "../components/Button";
import { EmptyState } from "../components/EmptyState";
import { isMissingChunk, reportCrash } from "./crashReports";

function CrashMessage({ error }: { error: unknown }) {
  const missing = isMissingChunk(error);
  return (
    <div className="page" role="alert">
      <EmptyState
        icon="warning"
        title={missing ? "This page did not load" : "Something went wrong on this page"}
        action={
          <>
            <Button onClick={() => window.location.reload()}>Reload the page</Button>{" "}
            {/* A full load, not a link: what broke may be in memory. */}
            <a className="btn btn-secondary" href="/">Go to the start</a>
          </>
        }
      >
        {missing
          ? "There may be a new version, or the connection dropped. Reloading gets the current one."
          : "What you saved is safe. Text you had not sent yet may be lost."}
      </EmptyState>
    </div>
  );
}

/** Takes the place of a page that crashed (ADR-68). Inside the shell the menu keeps working. */
export function CrashPage() {
  const error = useRouteError();
  useEffect(() => reportCrash(error, "page"), [error]);
  return <CrashMessage error={error} />;
}

/** The last net, for a crash outside every route. */
export class CrashBoundary extends Component<{ children: ReactNode }, { error: unknown }> {
  state: { error: unknown } = { error: null };

  static getDerivedStateFromError(error: unknown) {
    return { error: error ?? new Error("empty") };
  }

  componentDidCatch(error: unknown) {
    reportCrash(error, "page");
  }

  render() {
    return this.state.error ? <CrashMessage error={this.state.error} /> : this.props.children;
  }
}
