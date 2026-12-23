// The Review Center (US-10, ADR-46). Every key starts with ["findings", projectId], so a decision,
// an analysis or somebody else's map delta refreshes the queue and the progress together.

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import type { Page, UUID } from "../../api/types";
import type { Finding, FindingFilters } from "../findings/api";

const PAGE = 50;
/** The server's limit for one batch. */
export const MAX_BATCH = 50;

export function labelsOf(finding: Finding): string {
  return finding.requirements.map((r) => r.label ?? "Unnumbered").join(" ↔ ");
}

export type QueueFilters = Pick<FindingFilters, "category" | "severity" | "reviewer" | "overdue" | "q" | "sort">;

/** Findings nobody has decided yet, loaded in pages as the reviewer moves on. */
export function useReviewQueue(projectId: string, filters: QueueFilters) {
  return useInfiniteQuery({
    queryKey: ["findings", projectId, "queue", filters],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      apiFetch<Page<Finding>>(`/projects/${projectId}/findings`, {
        query: { ...filters, status: "flagged", limit: PAGE, offset: pageParam },
        signal,
      }),
    getNextPageParam: (last) => {
      const next = last.offset + last.items.length;
      return last.items.length > 0 && next < last.total ? next : undefined;
    },
  });
}

export interface ReviewProgress {
  total: number;
  waiting: number;
  waiting_for_me: number;
  overdue: number;
}

export function useReviewProgress(projectId: string) {
  return useQuery({
    queryKey: ["findings", projectId, "progress"],
    queryFn: ({ signal }) =>
      apiFetch<ReviewProgress>(`/projects/${projectId}/findings/review-progress`, { signal }),
  });
}

export interface DismissedSeveral {
  dismissed: UUID[];
  skipped: { finding_id: UUID; code: string; message: string }[];
}

export function useDismissSeveral(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { finding_ids: UUID[]; reason: string }) =>
      apiFetch<DismissedSeveral>(`/projects/${projectId}/findings/dismiss`, { method: "POST", json: input }),
    onSuccess: (result) => {
      for (const id of result.dismissed) void queryClient.invalidateQueries({ queryKey: ["finding", id] });
      void queryClient.invalidateQueries({ queryKey: ["findings", projectId] });
    },
  });
}

export function useAssignReviewer(projectId: string, findingId: UUID) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { reviewer_id: UUID | null; due_on: string | null }) =>
      apiFetch<Finding>(`/findings/${findingId}/assignment`, { method: "PUT", json: input }),
    onSuccess: (finding) => {
      queryClient.setQueryData(["finding", finding.id], finding);
      void queryClient.invalidateQueries({ queryKey: ["findings", projectId] });
    },
  });
}

/** Ask for the finding's clarification question (US-09); it arrives when the AI has written it. */
export function useAskClarification() {
  return useMutation({
    mutationFn: (findingId: UUID) =>
      apiFetch<void>(`/findings/${findingId}/clarification`, { method: "POST" }),
  });
}
