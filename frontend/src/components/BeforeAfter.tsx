import { useMemo, type ReactNode, type Ref } from "react";
import { wordDiff } from "./WordDiff";

export interface BeforeAfterProps {
  before: string;
  after: string;
  beforeTitle: ReactNode;
  afterTitle: ReactNode;
  /** Names the pair for screen readers, e.g. "Changes to REQ-014". */
  label: string;
  /** The paragraph of the new text. Its characters are exactly ``after``: a review quotes it by offset. */
  afterRef?: Ref<HTMLParagraphElement>;
  /** Marks something inside the text, e.g. a value still to fill in. Must keep the characters. */
  decorate?: (text: string) => ReactNode;
  /** Below the new text, e.g. the button that comments on it. */
  children?: ReactNode;
}

/** The words marked, the space after them not. */
function Marked({ as: Tag, text, decorate }: { as: "del" | "ins"; text: string; decorate?: (text: string) => ReactNode }) {
  const words = text.trimEnd();
  return (
    <>
      <Tag>{decorate ? decorate(words) : words}</Tag>
      {text.slice(words.length)}
    </>
  );
}

/** One of the two texts on its own, with only its own words marked. */
export function DiffSide({ before, after, side }: { before: string; after: string; side: "before" | "after" }) {
  const parts = useMemo(() => wordDiff(before, after), [before, after]);
  const [other, own] = side === "before" ? (["added", "del"] as const) : (["removed", "ins"] as const);
  return (
    <>
      {parts.map((part, index) =>
        part.kind === other ? null : part.kind === "same" ? (
          <span key={index}>{part.text}</span>
        ) : (
          <Marked key={index} as={own} text={part.text} />
        ),
      )}
    </>
  );
}

/** Two texts side by side, each readable from start to end: what left is marked in the old one, what
 *  came in the new one. One text with both struck and added words in it has to be untangled first. */
export function BeforeAfter({
  before, after, beforeTitle, afterTitle, label, afterRef, decorate = (text) => text, children,
}: BeforeAfterProps) {
  const parts = useMemo(() => wordDiff(before, after), [before, after]);
  const lead = after.slice(0, after.length - after.trimStart().length); // not part of any word
  return (
    <div className="before-after" role="group" aria-label={label}>
      <div className="ba-pane">
        <p className="ba-title">{beforeTitle}</p>
        <p className="ba-text">
          <DiffSide before={before} after={after} side="before" />
        </p>
      </div>
      <div className="ba-pane ba-new">
        <p className="ba-title">{afterTitle}</p>
        <p className="ba-text" ref={afterRef}>
          {lead}
          {parts.map((part, index) =>
            part.kind === "removed" ? null : part.kind === "added" ? (
              <Marked key={index} as="ins" text={part.text} decorate={decorate} />
            ) : (
              <span key={index}>{decorate(part.text)}</span>
            ),
          )}
        </p>
        {children}
      </div>
    </div>
  );
}

/** "REQ-014: The system shall…" without its own ID, where the ID already stands beside it. */
export function withoutLabel(body: string, label: string | null): string {
  return label && body.startsWith(`${label}:`) ? body.slice(label.length + 1).trimStart() : body;
}
