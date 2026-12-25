import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";

// API by Parth (ADR-57): the signed-in person's own Groq key. The key itself is only ever sent, never read back.

export interface GroqKey {
  state: "ready" | "limited" | "missing" | "rejected" | "blocked" | "no_model" | "unreadable";
  /** What is wrong and where to put it right, for the owner of the key. */
  message: string;
  added_at: string | null;
  last_used_at: string | null;
  limited_until: string | null;
}

export const GROQ_KEY = ["groq-key"];

/** Read again on every mount: any AI call can be the one that finds out a key stopped working. */
export function useGroqKey() {
  return useQuery({
    queryKey: GROQ_KEY,
    queryFn: () => apiFetch<GroqKey>("/me/groq-key"),
    refetchOnMount: "always",
  });
}

export const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { timeStyle: "short" });
