import { matchPath } from "react-router-dom";

const PROJECT = "/w/:workspaceId/p/:projectId";

// The most specific path comes first; the first match wins.
const TITLES: [path: string, title: string][] = [
  ["/privacy", "Privacy"],
  ["/terms", "Terms of service"],
  ["/login", "Sign in"],
  ["/signup", "Join your team"],
  ["/register", "Create an account"],
  ["/verify-email", "Verify your email"],
  ["/forgot-password", "Forgot your password?"],
  ["/reset-password", "Set a new password"],
  ["/join/:code", "Join your team"],
  ["/join", "Join your team"],
  ["/inbox", "Inbox"],
  ["/account", "Your account"],
  ["/admin/features", "Feature switches"],
  ["/help", "Help"],
  ["/workspaces/new", "New workspace"],
  ["/w/:workspaceId/members", "Members and roles"],
  ["/w/:workspaceId/projects/new", "New project"],
  ["/w/:workspaceId", "Projects"],
  [`${PROJECT}/setup`, "Project setup"],
  [`${PROJECT}/map`, "Map"],
  [`${PROJECT}/requirements/new`, "New requirement"],
  [`${PROJECT}/requirements`, "Requirements"],
  [`${PROJECT}/channels/:channelId`, "Channel"],
  [`${PROJECT}/findings`, "Findings"],
  [`${PROJECT}/review`, "Review Center"],
  [`${PROJECT}/issues/:issueId`, "Issue"],
  [`${PROJECT}/issues`, "Issues"],
  [`${PROJECT}/changes/new`, "New change request"],
  [`${PROJECT}/changes/:changeRequestId`, "Change request"],
  [`${PROJECT}/changes`, "Change requests"],
  [`${PROJECT}/traceability`, "Traceability"],
  [`${PROJECT}/baselines/srs`, "Updated SRS"],
  [`${PROJECT}/baselines`, "Baselines"],
  [`${PROJECT}/insights/ai-feedback`, "AI feedback"],
  [`${PROJECT}/insights`, "Insights"],
  [`${PROJECT}/compliance`, "Compliance"],
  [`${PROJECT}/settings/decision-rules`, "Decision rules"],
  [`${PROJECT}/settings`, "Project settings"],
  [PROJECT, "Project home"],
];

/** What the browser tab says, so tabs, history and screen readers can tell pages apart
 *  (WCAG 2.4.2). Never a requirement, an issue or a person's name: titles end up in history. */
export function pageTitle(pathname: string): string {
  const found = TITLES.find(([path]) => matchPath(path, pathname));
  return found ? `${found[1]} · CohereSpace` : "CohereSpace";
}
