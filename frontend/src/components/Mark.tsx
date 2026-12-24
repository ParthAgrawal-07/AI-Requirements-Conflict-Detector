import { Icon, type IconName } from "./Icon";

export type MarkState = "ok" | "no" | "warn" | "wait" | "info";

const MARKS: Record<MarkState, { icon: IconName; words: string }> = {
  ok: { icon: "check", words: "Done: " },
  no: { icon: "close", words: "Not met: " },
  warn: { icon: "warning", words: "Warning: " },
  wait: { icon: "clock", words: "Waiting: " },
  info: { icon: "info", words: "" },
};

/** The mark in front of a checklist line. The words are for screen readers; pass "" where the line
 *  itself already says how it stands. */
export function Mark({ state, words = MARKS[state].words }: { state: MarkState; words?: string }) {
  return (
    <span className={`mark mark-${state}`}>
      <Icon name={MARKS[state].icon} size={14} />
      {words && <span className="sr-only">{words}</span>}
    </span>
  );
}
