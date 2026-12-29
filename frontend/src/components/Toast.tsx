import { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export type ToastTone = "info" | "success" | "error";

const ICON: Record<ToastTone, IconName> = { info: "info", success: "check", error: "warning" };

export interface ToastAction {
  label: string;
  run: () => void;
}

interface ToastItem {
  id: number;
  tone: ToastTone;
  message: string;
  action?: ToastAction;
}

type Notify = (message: string, tone?: ToastTone, action?: ToastAction) => void;

const ToastContext = createContext<Notify | null>(null);
const DURATION_MS = 5000;
const WITH_ACTION_MS = 12_000; // time to read it, decide and get there

/** Short status messages in a polite live region (errors are assertive). An error stays until it
 *  is dismissed: nobody should have to read what went wrong against a clock (WCAG 2.2.1). The clock
 *  of the others stops while the pointer or the focus is on them. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const timers = useRef(new Map<number, number>());

  const hold = useCallback((id: number) => {
    window.clearTimeout(timers.current.get(id));
    timers.current.delete(id);
  }, []);
  const dismiss = useCallback((id: number) => {
    hold(id);
    setItems((current) => current.filter((item) => item.id !== id));
  }, [hold]);
  const start = useCallback((item: ToastItem) => {
    hold(item.id);
    if (item.tone === "error") return;
    const wait = item.action ? WITH_ACTION_MS : DURATION_MS;
    timers.current.set(item.id, window.setTimeout(() => dismiss(item.id), wait));
  }, [dismiss, hold]);

  const notify = useCallback<Notify>(
    (message, tone = "info", action) => {
      const item = { id: Date.now() + Math.random(), tone, message, action };
      setItems((current) => [...current, item]);
      start(item);
    },
    [start],
  );

  const value = useMemo(() => notify, [notify]);
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toasts" aria-live="polite">
        {items.map((item) => (
          <div
            key={item.id}
            className={`toast toast-${item.tone}`}
            role={item.tone === "error" ? "alert" : "status"}
            onMouseEnter={() => hold(item.id)}
            onMouseLeave={() => start(item)}
            onFocus={() => hold(item.id)}
            onBlur={() => start(item)}
          >
            <Icon name={ICON[item.tone]} />
            <span>{item.message}</span>
            {item.action && (
              <button
                type="button"
                className="btn btn-ghost btn-sm toast-action"
                onClick={() => {
                  dismiss(item.id);
                  item.action?.run();
                }}
              >
                {item.action.label}
              </button>
            )}
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-label="Dismiss" title="Dismiss"
              onClick={() => dismiss(item.id)}
            >
              <Icon name="close" size={14} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): Notify {
  const notify = useContext(ToastContext);
  if (!notify) throw new Error("useToast must be used inside <ToastProvider>");
  return notify;
}
