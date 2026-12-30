// Workspace, project and document queries (Pranshu — US-01, US-03, US-24).
// Query keys are shared with app/socket.ts, which invalidates ["documents", projectId] on
// analysis.progress events.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import { fetchAllPages } from "../../api/pages";
import type {
  DocumentRead,
  ImportMode,
  Page,
  Project,
  WorkspaceMembership,
} from "../../api/types";

export function useWorkspaces() {
  return useQuery({
    queryKey: ["workspaces"],
    queryFn: () => apiFetch<WorkspaceMembership[]>("/workspaces"),
  });
}

export function useProjects(workspaceId: string | undefined) {
  return useQuery({
    queryKey: ["projects", workspaceId],
    enabled: Boolean(workspaceId),
    queryFn: ({ signal }) => fetchAllPages<Project>(`/workspaces/${workspaceId}/projects`, {}, signal),
  });
}

export function useProject(projectId: string | undefined) {
  return useQuery({
    queryKey: ["project", projectId],
    enabled: Boolean(projectId),
    queryFn: () => apiFetch<Project>(`/projects/${projectId}`),
  });
}

const ACTIVE: DocumentRead["status"][] = ["queued", "processing"];

/** The project's documents. Polls every 3 s while one is still processing — the fallback for
 *  when the socket is down (US-03); with the socket up, events refresh it sooner. */
export function useDocuments(projectId: string | undefined) {
  const queryClient = useQueryClient();
  return useQuery({
    queryKey: ["documents", projectId],
    enabled: Boolean(projectId),
    queryFn: async ({ queryKey, signal }) => {
      const previous = queryClient.getQueryData<Page<DocumentRead>>(queryKey);
      const page = await fetchAllPages<DocumentRead>(`/projects/${projectId}/documents`, {}, signal);
      // US-03: polling may be the only completion signal when realtime is off.
      if (previous) {
        const completed = new Set(previous.items.filter((d) => d.status === "done").map((d) => d.document_id));
        if (page.items.some((d) => d.status === "done" && !completed.has(d.document_id))) {
          void queryClient.invalidateQueries({ queryKey: ["requirements", projectId] });
        }
      }
      return page;
    },
    refetchInterval: (query) =>
      query.state.data?.items.some((doc) => ACTIVE.includes(doc.status)) ? 3000 : false,
  });
}

export interface UploadInput {
  file: File;
  importMode: ImportMode;
  stakeholderGroup?: string;
}

export function useUploadDocument(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ file, importMode, stakeholderGroup }: UploadInput) => {
      const form = new FormData();
      form.append("file", file);
      form.append("import_mode", importMode);
      if (stakeholderGroup?.trim()) form.append("stakeholder_group", stakeholderGroup.trim());
      return apiFetch<DocumentRead>(`/projects/${projectId}/documents`, {
        method: "POST",
        form,
      });
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["documents", projectId] }),
  });
}

/** Process a failed SRS again from the file the server already has (no new upload). */
export function useRetryDocument(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) =>
      apiFetch<DocumentRead>(`/documents/${documentId}/retry`, { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["documents", projectId] }),
  });
}

/** Remove an uploaded SRS from the list (the requirements it produced stay). */
export function useArchiveDocument(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) => apiFetch<void>(`/documents/${documentId}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["documents", projectId] }),
  });
}

const LAST_KEY = "rcd.lastProject";

/** The last workspace/project opened in this browser (US-24: it opens by default). Not auth
 *  state, so browser storage is fine; nothing breaks when storage is unavailable. */
export function rememberLastProject(workspaceId: string, projectId?: string): void {
  try {
    localStorage.setItem(LAST_KEY, JSON.stringify({ workspaceId, projectId }));
  } catch {
    /* private mode or blocked storage */
  }
}

/** What was open last is deleted. */
export function forgetLastProject(): void {
  try {
    localStorage.removeItem(LAST_KEY);
  } catch {
    /* private mode or blocked storage */
  }
}

export function lastProject(): { workspaceId: string; projectId?: string } | null {
  try {
    const raw = localStorage.getItem(LAST_KEY);
    return raw ? (JSON.parse(raw) as { workspaceId: string; projectId?: string }) : null;
  } catch {
    return null;
  }
}
