// "Undo" on the message that says what was done (Parth — NFR-29).
//
// Undoing is a second, ordinary change that puts the old value back: the server checks it like any
// other, and the history shows both. So it is offered only where such a change exists; what cannot
// be put back asks first instead.

import { useCallback } from "react";
import { ApiError } from "../api/client";
import { useToast } from "../components/Toast";

export function useUndo(): (message: string, undo: () => Promise<unknown>) => void {
  const notify = useToast();
  return useCallback(
    (message, undo) =>
      notify(message, "success", {
        label: "Undo",
        run: () => {
          undo().then(
            () => notify("Undone", "success"),
            (error: unknown) =>
              notify(error instanceof ApiError ? `Not undone: ${error.message}` : "Could not undo it", "error"),
          );
        },
      }),
    [notify],
  );
}
