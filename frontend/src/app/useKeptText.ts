import { useCallback, useState } from "react";

// ADR-74: what somebody is typing, kept in this browser until it is sent. A closed tab, a crash or a
// session that ran out then costs nothing. Never for passwords, codes or keys.
const PREFIX = "rcd.typed.";
const KEEP_MS = 14 * 24 * 60 * 60 * 1000;

let owner: string | null = null; // whose text it is; set by the AuthProvider

interface Kept {
  at: number;
  text: string;
}

function read(key: string): Kept | null {
  try {
    const kept = JSON.parse(localStorage.getItem(key) ?? "null") as Kept | null;
    return typeof kept?.text === "string" && Date.now() - kept.at < KEEP_MS ? kept : null;
  } catch {
    return null; // damaged, or the browser allows no storage
  }
}

function forgetWhere(gone: (key: string) => boolean): void {
  try {
    Object.keys(localStorage)
      .filter((key) => key.startsWith(PREFIX) && gone(key))
      .forEach((key) => localStorage.removeItem(key));
  } catch {
    // no storage: nothing was kept
  }
}

/** Somebody signed in: what another person left on this device goes, and so does what is too old. */
export function setTypedOwner(userId: string): void {
  owner = userId;
  forgetWhere((key) => !key.startsWith(`${PREFIX}${userId}.`) || read(key) === null);
}

/** Signing out on purpose leaves nothing behind. A session that only ran out keeps the text. */
export function forgetTyped(): void {
  forgetWhere(() => true);
}

/** `useState` for a text field that survives a reload. `place` names the field and what it is about,
 *  e.g. `comment.<issue id>`; another place has its own text, `null` keeps nothing. Setting the
 *  text back to `initial` (sent, or thrown away) removes the copy. */
export function useKeptText(place: string | null, initial = ""): [string, (text: string) => void] {
  const key = place && owner ? `${PREFIX}${owner}.${place}` : null;
  const load = () => (key ? (read(key)?.text ?? initial) : initial);
  const [state, setState] = useState(() => ({ key, text: load() }));
  let text = state.text;
  if (state.key !== key) {
    text = load(); // the same form, now about something else
    setState({ key, text });
  }
  const set = useCallback(
    (next: string) => {
      setState({ key, text: next });
      if (!key) return;
      try {
        if (next === initial) localStorage.removeItem(key);
        else localStorage.setItem(key, JSON.stringify({ at: Date.now(), text: next } satisfies Kept));
      } catch {
        // full, or not allowed: the text is still in the form
      }
    },
    [key, initial],
  );
  return [text, set];
}
