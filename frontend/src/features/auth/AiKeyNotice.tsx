import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { clock, useGroqKey } from "./groqKey";

/** Says why AI is off for the reader and where to change that, on a screen where AI work starts
 *  (ADR-57). Nothing while their key works. `children`: what still works here without it. */
export function AiKeyNotice({ children }: { children?: ReactNode }) {
  const { data } = useGroqKey();
  if (!data || data.state === "ready") return null;
  return (
    <div className="banner banner-warning" role="status">
      <p>
        {data.message}
        {data.limited_until && ` Groq takes calls again at ${clock(data.limited_until)}.`}
        {children && <> {children}</>}
      </p>
      {data.state !== "limited" && (
        <Link className="btn btn-secondary btn-sm" to="/account#groq-key">
          {data.state === "missing" ? "Add your Groq key" : "Check your Groq key"}
        </Link>
      )}
    </div>
  );
}
