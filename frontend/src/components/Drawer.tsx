import { useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";
import { Icon } from "./Icon";

export interface DrawerProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  /** "center" for something quick over the page, such as Go to; a side panel otherwise. */
  placement?: "side" | "center";
}

// Drawers can open another dialog. Only the top one owns Escape and Tab.
const openPanels: HTMLElement[] = [];

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** A side panel used as a modal dialog: focus moves in, Escape and the backdrop close it,
 *  focus is trapped inside the panel, and focus returns to whatever opened it. */
export function Drawer({ open, title, onClose, children, footer, placement = "side" }: DrawerProps) {
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);

  const onCloseRef = useRef(onClose);
  // keep the latest onClose in the ref without triggering the effect
  onCloseRef.current = onClose;

  useEffect(() => {
    const current = panel.current;
    if (!open || !current) return;
    openPanels.push(current);
    const opener = document.activeElement as HTMLElement | null;
    current.focus();

    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || openPanels[openPanels.length - 1] !== current) return;
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (event.key === "Tab" && panel.current) {
        const focusable = Array.from(
          panel.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        );
        if (focusable.length === 0) {
          event.preventDefault();
          panel.current.focus();
          return;
        }
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey) {
          if (
            document.activeElement === current ||
            document.activeElement === first ||
            !panel.current.contains(document.activeElement)
          ) {
            event.preventDefault();
            last.focus();
          }
        } else {
          if (document.activeElement === last || !current.contains(document.activeElement)) {
            event.preventDefault();
            first.focus();
          }
        }
      }
    };

    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      const wasTop = openPanels[openPanels.length - 1] === current;
      openPanels.splice(openPanels.indexOf(current), 1);
      if (wasTop) opener?.focus();
    };
  }, [open]);

  if (!open) return null;
  return (
    <div className="drawer-backdrop" data-placement={placement} onMouseDown={onClose}>
      <div
        ref={panel}
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header className="drawer-header">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            <Icon name="close" size={14} />
            Close
          </button>
        </header>
        <div className="drawer-body">{children}</div>
        {footer && <footer className="drawer-footer">{footer}</footer>}
      </div>
    </div>
  );
}
