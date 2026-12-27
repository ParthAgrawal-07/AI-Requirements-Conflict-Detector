// The web app tells our server that it crashed (Parth — NFR-08, NFR-14, ADR-68).
//
// Only where in our own code it happened: the type of the error, the stack and the route as
// routes.tsx names it. Never the message or the address, which can hold what people wrote.

import { matchRoutes, type RouteObject } from "react-router-dom";
import { ApiError, apiFetch } from "../api/client";

export type CrashKind = "page" | "error" | "promise";

interface Frame {
  file: string;
  function: string;
  line: number;
  column: number;
}

const MOST = 10; // per page load: a crash that repeats says nothing new
// "at draw (https://host/assets/a.js:1:2)" in Chrome and Edge, "draw@https://…" in Firefox and Safari
const FRAME = /(?:at\s+(?:async\s+)?(\S+)\s+\(|^\s*([^\s@]*)@|at\s+)https?:\/\/[^/\s]+(\/assets\/[\w.-]+\.js):(\d+):(\d+)/;

let sent = new Set<string>();
let currentPage: () => string = () => "/";

export function framesOf(stack: string | undefined): Frame[] {
  return (stack ?? "")
    .split("\n")
    .flatMap((text) => {
      const found = FRAME.exec(text);
      if (!found) return [];
      const name = found[1] ?? found[2] ?? "";
      return [
        {
          file: found[3],
          function: /^[\w$.<>]{1,80}$/.test(name) ? name : "",
          line: Number(found[4]),
          column: Number(found[5]),
        },
      ];
    })
    .slice(0, 30);
}

/** "/w/:workspaceId/members", not the address somebody is at. */
export function routePattern(routes: RouteObject[], pathname: string): string {
  let path = "";
  for (const { route } of matchRoutes(routes, pathname) ?? []) {
    if (route.path) path = route.path.startsWith("/") ? route.path : `${path}/${route.path}`;
  }
  return path || "/";
}

/** A page's file that is gone after a release, or did not arrive: reloading helps, no bug. */
export function isMissingChunk(error: unknown): boolean {
  return (
    error instanceof Error &&
    /dynamically imported module|importing a module script|unable to preload/i.test(error.message)
  );
}

export function reportCrash(error: unknown, kind: CrashKind): void {
  const expected =
    error instanceof ApiError || (error instanceof DOMException && error.name === "AbortError");
  if (expected || isMissingChunk(error)) return;
  const name = error instanceof Error ? error.name : "";
  const report = {
    type: /^[A-Za-z_$][\w$]{0,60}$/.test(name) ? name : "Unknown",
    kind,
    page: currentPage(),
    frames: framesOf(error instanceof Error ? error.stack : undefined),
  };
  // From an extension or a script somebody pasted in: not ours.
  if (kind !== "page" && report.frames.length === 0) return;
  const same = JSON.stringify([report.type, report.frames[0]]);
  if (sent.has(same) || sent.size >= MOST) return;
  sent.add(same);
  // Nobody to tell when this fails too; an older server answers 404.
  apiFetch("/client-errors", { json: report }).catch(() => undefined);
}

/** Listen for what nothing caught. Returns how to stop. */
export function startCrashReports(page: () => string): () => void {
  currentPage = page;
  sent = new Set();
  const onError = (event: ErrorEvent) => reportCrash(event.error, "error");
  const onRejection = (event: PromiseRejectionEvent) => reportCrash(event.reason, "promise");
  window.addEventListener("error", onError);
  window.addEventListener("unhandledrejection", onRejection);
  return () => {
    window.removeEventListener("error", onError);
    window.removeEventListener("unhandledrejection", onRejection);
  };
}
