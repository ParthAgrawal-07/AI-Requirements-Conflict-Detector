import { type RefObject, useRef, useState } from "react";
import { BeforeAfter } from "../../components/BeforeAfter";
import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";
import { WordDiff } from "../../components/WordDiff";
import type { ChangeRequest, InlineComment, Review } from "./api";

export interface Quote {
  start_offset: number;
  end_offset: number;
  text: string;
}

export interface DiffViewProps {
  change: Pick<ChangeRequest, "kind" | "base_version" | "base_body" | "current_body" | "proposed_body" | "requirement">;
  reviews?: Review[];
  /** Given when the viewer may review: selecting words of the proposal offers an inline comment. */
  onQuote?: (quote: Quote) => void;
}

/** Where the selection sits inside ``container``'s text, or null when it is empty or outside. */
function selectedRange(container: HTMLElement): Quote | null {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  if (!container.contains(range.startContainer) || !container.contains(range.endContainer)) return null;
  const before = document.createRange();
  before.selectNodeContents(container);
  before.setEnd(range.startContainer, range.startOffset);
  const start = before.toString().length;
  const text = range.toString();
  return text.trim() ? { start_offset: start, end_offset: start + text.length, text } : null;
}

/** A textarea shows CRLF (and a lone CR) as one LF, so its selection offsets count that way;
 *  this maps such an offset back to the original text, whose offsets the review stores. */
export function originalOffset(original: string, shown: number): number {
  let count = 0;
  for (let i = 0; i < original.length; i++) {
    if (count === shown) return i;
    if (original[i] === "\r" && original[i + 1] === "\n") continue; // the pair is one character there
    count++;
  }
  return original.length;
}

/** Select words with the mouse and press the button. From the keyboard (no selection), the button
 *  opens the proposal in a read-only text box: select any words there — a later repeat of the
 *  same words included — with Shift and the arrow keys, then quote the selection. */
function QuotePicker({
  proposed,
  container,
  onQuote,
}: {
  proposed: string;
  container: RefObject<HTMLParagraphElement | null>;
  onQuote: (quote: Quote) => void;
}) {
  const [keyboard, setKeyboard] = useState(false);
  const [empty, setEmpty] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);

  if (keyboard) {
    return (
      <div className="form-stack">
        <label>
          Select the words to quote
          <textarea ref={box} readOnly rows={3} value={proposed} autoFocus />
        </label>
        <div className="row-actions">
          <Button
            size="sm"
            onClick={() => {
              const start = originalOffset(proposed, box.current?.selectionStart ?? 0);
              const end = originalOffset(proposed, box.current?.selectionEnd ?? 0);
              const text = proposed.slice(start, end);
              if (!text.trim()) {
                setEmpty(true);
                return;
              }
              onQuote({ start_offset: start, end_offset: end, text });
              setKeyboard(false);
              setEmpty(false);
            }}
          >
            Quote the selection
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setKeyboard(false)}>
            Cancel
          </Button>
        </div>
        {empty && (
          <p className="field-error small" role="alert">
            Select some words first.
          </p>
        )}
      </div>
    );
  }
  return (
    <Button
      size="sm"
      variant="ghost"
      onMouseDown={(event) => event.preventDefault()} // keep the selection while clicking
      onClick={() => {
        const quote = container.current && selectedRange(container.current);
        if (quote) onQuote(quote);
        else setKeyboard(true); // keyboard users have no selection to give
      }}
    >
      <Icon name="comment" size={14} />
      Comment on the selected words
    </Button>
  );
}

/** What merged underneath a request written against an older version (needs update). */
function MovedBlock({ change }: { change: DiffViewProps["change"] }) {
  return (
    <div className="diff-block">
      <h3 className="mini-title">
        Changed underneath: v{change.base_version} → v{change.requirement.current_version}
      </h3>
      {change.base_body === change.current_body ? (
        <p className="muted small">The statement reads the same; the version still moved.</p>
      ) : (
        <BeforeAfter
          before={change.base_body}
          after={change.current_body}
          beforeTitle={`When this was written · v${change.base_version}`}
          afterTitle={`Now · v${change.requirement.current_version}`}
          label="Merged since this request was written"
        />
      )}
    </div>
  );
}

function quoted(body: string, comment: InlineComment): string | null {
  if (comment.start_offset === null || comment.end_offset === null) return null;
  return body.slice(comment.start_offset, comment.end_offset) || null;
}

/** What the request changes (interface design §7.2): the text now and the proposed text. When another
 *  request merged after this one was written ("needs update"), a three-way view — what changed
 *  underneath it, then what this request would change on top of the current text. */
export function DiffView({ change, reviews = [], onQuote }: DiffViewProps) {
  const proposalRef = useRef<HTMLParagraphElement>(null);
  const label = change.requirement.label ?? "The requirement";
  // By version, not text: a later version can restore the same words and still be a new base.
  const moved = change.base_version !== change.requirement.current_version;
  // Offsets of a dismissed review point into an earlier proposal text: no quote for those.
  const comments = reviews.flatMap((review) =>
    review.comments.map((comment) => ({
      comment,
      review,
      quote: review.dismissed || change.proposed_body === null ? null : quoted(change.proposed_body, comment),
    })),
  );

  if (change.kind === "deprecate" || change.proposed_body === null) {
    return (
      <section className="diff-view" aria-label="What changes">
        {moved && <MovedBlock change={change} />}
        <p>
          <strong>Deprecate {label}</strong> — it leaves the baseline. Its text stays in the version history.
        </p>
        <WordDiff before={change.current_body} after="" label="Text removed" />
      </section>
    );
  }

  const proposed = change.proposed_body;
  return (
    <section className="diff-view" aria-label="What changes">
      {moved && <MovedBlock change={change} />}
      <BeforeAfter
        before={moved ? change.current_body : change.base_body}
        after={proposed}
        beforeTitle={`Now · v${moved ? change.requirement.current_version : change.base_version}`}
        afterTitle="Proposed"
        label="Proposed changes"
        afterRef={proposalRef}
      >
        {onQuote && <QuotePicker proposed={proposed} container={proposalRef} onQuote={onQuote} />}
      </BeforeAfter>
      {comments.length > 0 && (
        <div className="diff-block">
          <h3 className="mini-title">Comments on the wording</h3>
          <ul className="comment-list">
            {comments.map(({ comment, review, quote }, index) => (
              <li key={`${review.id}-${index}`} className={review.dismissed ? "comment dismissed" : "comment"}>
                <p className="muted small">
                  <strong>{review.reviewer?.full_name ?? "A former member"}</strong> · revision {review.proposal_revision}
                  {review.dismissed && " · earlier revision"}
                </p>
                {quote && <q className="small">{quote}</q>}
                <p>{comment.body}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
