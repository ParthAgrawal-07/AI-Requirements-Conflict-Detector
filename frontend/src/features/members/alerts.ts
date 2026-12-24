import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";

// API by Parth (ADR-53): /projects/{p}/webhooks and /webhooks/{w}, all project.manage.
// Keys: ["webhooks", projectId], ["webhook-deliveries", webhookId].

export type AlertKind = "slack" | "teams" | "discord" | "json";

export interface AlertMessage {
  id: string;
  event: string;
  title: string;
  status: "pending" | "delivered" | "failed";
  attempts: number;
  response_status: number | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  next_attempt_at: string | null;
}

export interface Alert {
  id: string;
  name: string;
  kind: AlertKind;
  host: string;
  events: string[];
  active: boolean;
  paused_reason: string | null;
  created_at: string;
  last_delivery: AlertMessage | null;
}

export interface AlertInput {
  name: string;
  kind: AlertKind;
  url: string;
  events: string[];
}

export const KINDS: { id: AlertKind; label: string; where: string }[] = [
  { id: "slack", label: "Slack", where: "In Slack, add the app Incoming Webhooks to a channel and copy its webhook URL." },
  {
    id: "teams",
    label: "Microsoft Teams",
    where: "In Teams, open the channel's Workflows, choose the one that posts when a webhook request is received, and copy its URL.",
  },
  { id: "discord", label: "Discord", where: "In Discord, open the channel's settings, Integrations, Webhooks, and copy the webhook URL." },
  { id: "json", label: "Another app", where: "An https address that accepts a JSON message. Each one is signed, so the app can check that it comes from here." },
];

export const EVENT_GROUPS: { title: string; events: { id: string; label: string }[] }[] = [
  {
    title: "Change requests",
    events: [
      { id: "change_request.opened", label: "Opened" },
      { id: "change_request.reviewed", label: "Approved, or changes asked for" },
      { id: "change_request.merged", label: "Merged" },
      { id: "change_request.closed", label: "Closed or withdrawn" },
    ],
  },
  {
    title: "Analysis and documents",
    events: [
      { id: "analysis.finished", label: "An analysis is finished" },
      { id: "document.failed", label: "A document could not be read" },
    ],
  },
  {
    title: "Findings",
    events: [
      { id: "finding.confirmed", label: "Confirmed" },
      { id: "finding.dismissed", label: "Dismissed" },
      { id: "finding.escalated", label: "Escalated" },
      { id: "finding.reopened", label: "Reopened" },
    ],
  },
  {
    title: "Issues",
    events: [
      { id: "issue.opened", label: "Opened, also by the analysis" },
      { id: "issue.closed", label: "Closed" },
      { id: "issue.reopened", label: "Reopened" },
    ],
  },
  {
    title: "Milestones",
    events: [
      { id: "baseline.frozen", label: "A baseline is frozen" },
      { id: "srs.published", label: "An SRS version is published" },
    ],
  },
];

/** What a team usually wants to hear. Issues and decisions on findings come by the dozen. */
export const USUAL_EVENTS = [
  "change_request.opened",
  "change_request.reviewed",
  "change_request.merged",
  "analysis.finished",
  "document.failed",
  "finding.escalated",
  "baseline.frozen",
  "srs.published",
];

export function useAlerts(projectId: string) {
  return useQuery({
    queryKey: ["webhooks", projectId],
    queryFn: () => apiFetch<Alert[]>(`/projects/${projectId}/webhooks`),
  });
}

export function useAlertMessages(alertId: string) {
  return useQuery({
    queryKey: ["webhook-deliveries", alertId],
    queryFn: () => apiFetch<AlertMessage[]>(`/webhooks/${alertId}/deliveries`),
    // A message on its way settles by itself.
    refetchInterval: (query) => (query.state.data?.some((row) => row.status === "pending") ? 10_000 : false),
  });
}

/** Every change here is followed by the list as the server has it, also after a failure. */
function useAlertChange<Input, Output>(projectId: string, mutationFn: (input: Input) => Promise<Output>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["webhooks", projectId] }),
        queryClient.invalidateQueries({ queryKey: ["webhook-deliveries"] }),
      ]),
  });
}

export function useAddAlert(projectId: string) {
  return useAlertChange(projectId, (json: AlertInput) =>
    apiFetch<Alert & { secret: string | null }>(`/projects/${projectId}/webhooks`, { method: "POST", json }),
  );
}

export function useEditAlert(projectId: string, alertId: string) {
  return useAlertChange(projectId, (json: Partial<Omit<AlertInput, "kind">> & { active?: boolean }) =>
    apiFetch<Alert>(`/webhooks/${alertId}`, { method: "PATCH", json }),
  );
}

export function useRemoveAlert(projectId: string, alertId: string) {
  return useAlertChange(projectId, () => apiFetch<void>(`/webhooks/${alertId}`, { method: "DELETE" }));
}

export function useTestAlert(projectId: string, alertId: string) {
  return useAlertChange(projectId, () => apiFetch<AlertMessage>(`/webhooks/${alertId}/test`, { method: "POST" }));
}

export function useNewSecret(projectId: string, alertId: string) {
  return useAlertChange(projectId, () =>
    apiFetch<{ secret: string }>(`/webhooks/${alertId}/secret`, { method: "POST" }),
  );
}

export function useResend(projectId: string, alertId: string) {
  return useAlertChange(projectId, (messageId: string) =>
    apiFetch<AlertMessage>(`/webhooks/${alertId}/deliveries/${messageId}/resend`, { method: "POST" }),
  );
}
