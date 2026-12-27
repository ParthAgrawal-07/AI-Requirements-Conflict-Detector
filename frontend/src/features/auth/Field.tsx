import { useEffect, type ReactNode } from "react";

/** A labelled form field with an optional hint and the server's error for it. */
export function Field({
  id,
  label,
  hint,
  error,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  children: ReactNode;
}) {
  // The field itself is a child, sometimes inside another component: it is found by its id.
  useEffect(() => {
    const control = document.getElementById(id);
    if (!control || !error) return;
    control.setAttribute("aria-invalid", "true");
    control.setAttribute("aria-describedby", `${id}-error`);
    // With several errors, the first field on the page.
    if (document.querySelector("[aria-invalid='true']") === control) control.focus();
    return () => {
      control.removeAttribute("aria-invalid");
      control.removeAttribute("aria-describedby");
    };
  }, [id, error]);

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
      {error && <span className="field-error" id={`${id}-error`}>{error}</span>}
    </div>
  );
}
