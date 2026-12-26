// Inbox and notifications (Abhijeet — US-38 UI; API by Madhav: GET /notifications,
// GET /notifications/counts, POST /notifications/read). Keys: ["notifications", group, unread]
// and ["notification-counts"]; a notification.created event (sent to its recipient only)
// refreshes both (app/socket.ts).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import type { UUID } from "../../api/types";

export type InboxGroup = "review" | "assigned" | "mentioned" | "watching" | "results" | "join_requests";

export const GROUPS: { id: InboxGroup; label: string }[] = [
  { id: "review", label: "Review requested" },
  { id: "assigned", label: "Assigned" },
  { id: "mentioned", label: "Mentioned" },
  { id: "watching", label: "Watching" },
  { id: "results", label: "Results on my requirements" },
  { id: "join_requests", label: "Join requests" },
];

export interface Notification {
  id: UUID;
  kind: string;
  group: InboxGroup;
  workspace_id: UUID;
  project_id: UUID | null;
  subject_type: string;
  subject_id: UUID;
  actor_id: UUID | null;
  payload: { title: string; key: string; url: string };
  read: boolean;
  updated_at: string;
}

export type Counts = Record<InboxGroup, number> & { total: number };

export function useNotifications(group: InboxGroup | null, unread: boolean) {
  return useQuery({
    queryKey: ["notifications", group, unread],
    queryFn: () =>
      apiFetch<Notification[]>("/notifications", { query: { group: group ?? undefined, unread: unread || undefined } }),
  });
}

export function useNotificationCounts(enabled = true) {
  return useQuery({
    queryKey: ["notification-counts"],
    enabled,
    queryFn: () => apiFetch<Counts>("/notifications/counts"),
  });
}

/** The unread counts once these notifications are read. */
export function countsAfter(counts: Counts, read: InboxGroup[] | "all"): Counts {
  const next = { ...counts };
  if (read === "all") {
    for (const name of Object.keys(next) as (keyof Counts)[]) next[name] = 0;
    return next;
  }
  for (const group of read) {
    next[group] = Math.max(0, next[group] - 1);
    next.total = Math.max(0, next.total - 1);
  }
  return next;
}

export function useMarkRead() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (ids: UUID[] | "all") =>
      apiFetch<{ marked: number }>("/notifications/read", {
        method: "POST",
        json: ids === "all" ? { all: true } : { ids },
      }),
    // The badge goes down with the click. What the server says replaces it either way.
    onMutate: async (ids) => {
      await Promise.all([
        queryClient.cancelQueries({ queryKey: ["notifications"] }),
        queryClient.cancelQueries({ queryKey: ["notification-counts"] }),
      ]);
      const lists = queryClient.getQueriesData<Notification[]>({ queryKey: ["notifications"] });
      const counts = queryClient.getQueryData<Counts>(["notification-counts"]);
      const newlyRead = new Map(
        lists
          .flatMap(([, list]) => list ?? [])
          .filter((item) => !item.read && (ids === "all" || ids.includes(item.id)))
          .map((item) => [item.id, item.group]),
      );
      queryClient.setQueriesData<Notification[]>({ queryKey: ["notifications"] }, (list) =>
        list?.map((item) => (newlyRead.has(item.id) ? { ...item, read: true } : item)),
      );
      if (counts) queryClient.setQueryData(["notification-counts"], countsAfter(counts, ids === "all" ? "all" : [...newlyRead.values()]));
      return { lists, counts };
    },
    onError: (_error, _ids, before) => {
      for (const [key, list] of before?.lists ?? []) queryClient.setQueryData(key, list);
      if (before?.counts) queryClient.setQueryData(["notification-counts"], before.counts);
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications"] });
      void queryClient.invalidateQueries({ queryKey: ["notification-counts"] });
    },
  });
}
