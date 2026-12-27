// The one HTTP client (Pranshu). Every request goes through apiFetch so the token, the error
// shape and the "session expired" handling are the same everywhere. Feature folders wrap it in
// TanStack Query hooks (features/<area>/api.ts); components never call fetch directly.

import type { ApiErrorBody, TokenResponse } from "./types";

/**
 * Where the API lives. An explicit VITE_API_BASE_URL wins (the API is on another host). Otherwise a
 * production build calls the origin that served it (Caddy proxies /api and /ws), so the same image
 * runs on staging and production; the dev server falls back to the local API.
 */
export function resolveApiBaseUrl(
  configured: string | undefined,
  production: boolean,
  origin: string,
): string {
  return configured || (production ? origin : "http://localhost:8000");
}

export const API_BASE_URL: string = resolveApiBaseUrl(
  import.meta.env.VITE_API_BASE_URL,
  import.meta.env.PROD,
  window.location.origin,
);
const API_PREFIX = "/api/v1";

/** A failed request, with the backend's machine-readable code (e.g. "signup_refused"). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly fieldErrors: Record<string, string> = {},
    readonly details: { code?: string; message: string }[] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// US-19: the token lives in memory only (never localStorage), set by the AuthProvider. The
// long-lived credential is the refresh cookie: HttpOnly, so no script (and no XSS) can read it.
let accessToken: string | null = null;
let onUnauthorized: (() => void) | null = null;
let refreshing: Promise<string | null> | null = null;

// The routes that set or read the refresh cookie. They send credentials, and a 401 from them is
// an answer, not an expired token to refresh.
const COOKIE_ROUTES = [
  "/auth/login",
  "/auth/signup",
  "/auth/register/verify",
  "/auth/refresh",
  "/auth/logout",
];
// A custom header forces a CORS preflight, so another site cannot fire refresh/logout with a
// plain form post (backend app/api/auth.py).
export const CSRF_HEADERS: Readonly<Record<string, string>> = { "X-Requested-With": "rcd" };

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

/** Called once by the AuthProvider: what to do when the server says the token is no good. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

export function triggerUnauthorized(): void {
  onUnauthorized?.();
}

/**
 * Trade the refresh cookie for a new access token (silent re-login). Concurrent callers share
 * one request — the cookie is single-use, so parallel refreshes would race. Resolves to `null`
 * when there is no usable session; the caller decides whether that means "sign in again".
 */
export function refreshAccessToken(): Promise<string | null> {
  refreshing ??= (async () => {
    try {
      const response = await fetch(apiUrl("/auth/refresh"), {
        method: "POST",
        credentials: "include",
        headers: { ...CSRF_HEADERS },
      });
      if (!response.ok) return null;
      const body = (await response.json()) as TokenResponse;
      accessToken = body.access_token;
      return body.access_token;
    } catch {
      return null;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

// ── A repeated request creates its thing once (backend app/core/idempotency.py, ADR-59) ──────────
// Every POST carries a key. When no answer came, nobody knows whether the server did the work, so the
// same request, sent again, carries the same key and gets the first answer instead of a second issue.
const RETRY_WINDOW_MS = 10 * 60_000; // the server remembers for an hour
const unanswered = new Map<string, { key: string; since: number }>();

function newKey(): string {
  // randomUUID exists on https and localhost only.
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function fingerprint(path: string, options: RequestOptions): string {
  const form = options.form
    ? Array.from(options.form.entries(), ([name, value]) =>
        typeof value === "string" ? [name, value] : [name, value.name, value.size, value.lastModified],
      )
    : null;
  return JSON.stringify([apiUrl(path, options.query), options.json ?? null, form]);
}

/** How long to wait for an answer. A read is quick or something is wrong; a POST may wait for the AI;
 *  a file takes as long as the connection needs. */
export const TIMEOUT_MS = { read: 30_000, write: 150_000, download: 120_000 };

function timeoutOf(options: RequestOptions): number | null {
  if (options.form instanceof FormData) return null;
  return options.timeoutMs ?? (methodOf(options) === "GET" ? TIMEOUT_MS.read : TIMEOUT_MS.write);
}

function methodOf(options: RequestOptions): string {
  return options.method ?? (options.json !== undefined || options.form ? "POST" : "GET");
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  json?: unknown;
  form?: FormData | URLSearchParams;
  query?: Record<string, string | number | boolean | null | undefined>;
  signal?: AbortSignal;
  timeoutMs?: number;
}

export function apiUrl(path: string, query?: RequestOptions["query"]): string {
  const url = new URL(`${API_PREFIX}${path}`, API_BASE_URL);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== null && value !== undefined && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

// How the server's checks (Pydantic) put it, and how a person would.
const IN_WORDS: [RegExp, string][] = [
  [/^field required$/i, "Fill this in."],
  [/should have at least 1 (?:character|item)\b/, "Fill this in."],
  [/should have at least (\d+) characters?/, "Use at least $1 characters."],
  [/should have at most (\d+) characters?/, "Use at most $1 characters."],
  [/should have at least (\d+) items?/, "Choose at least $1."],
  [/should have at most (\d+) items?/, "Choose at most $1."],
  [/should be greater than or equal to ([\d.-]+)/, "Enter $1 or more."],
  [/should be less than or equal to ([\d.-]+)/, "Enter $1 or less."],
  [/should be a valid (?:integer|number|decimal)/, "Enter a number."],
  [/should be a valid (?:date|datetime)/, "Enter a date."],
  [/is not a valid email address/, "Enter an e-mail address, like name@example.com."],
];

export function problemInWords(message: string): string {
  for (const [pattern, words] of IN_WORDS) {
    const found = pattern.exec(message);
    if (found) return words.replace("$1", found[1] ?? "");
  }
  return message.replace(/^Value error, /, "");
}

/** "workspace_name" → "Workspace name"; of a path only the last name, and no list numbers. */
function fieldLabel(field: string): string {
  const name = field.split(".").filter((part) => !/^\d+$/.test(part)).pop() ?? "";
  return (name.charAt(0).toUpperCase() + name.slice(1)).replace(/_/g, " ");
}

async function toError(response: Response): Promise<ApiError> {
  try {
    const { error } = (await response.json()) as ApiErrorBody;
    const details = error.details ?? [];
    const fields: Record<string, string> = {};
    for (const detail of details) {
      if (detail.field) fields[detail.field] = problemInWords(detail.message);
    }
    // This one helps nobody: say which field and what about it.
    const vague = error.message === "Request validation failed";
    const listed = Object.entries(fields).slice(0, 3).map(([field, problem]) => `${fieldLabel(field)}: ${problem}`);
    const message = vague && listed.length > 0 ? listed.join(" ") : error.message;
    return new ApiError(response.status, error.code, message, fields, details);
  } catch {
    return new ApiError(response.status, "http_error", response.statusText || "Request failed");
  }
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  if (methodOf(options) !== "POST" || COOKIE_ROUTES.includes(path)) return request<T>(path, options);
  const what = fingerprint(path, options);
  const earlier = unanswered.get(what);
  const key = earlier && Date.now() - earlier.since < RETRY_WINDOW_MS ? earlier.key : newKey();
  try {
    const answer = await request<T>(path, options, key);
    unanswered.delete(what);
    return answer;
  } catch (error) {
    const open = !(error instanceof ApiError) || error.status === 0 || error.code === "request_in_progress";
    if (open) unanswered.set(what, { key, since: Date.now() });
    else unanswered.delete(what);
    throw error;
  }
}

async function request<T>(path: string, options: RequestOptions, idempotencyKey?: string): Promise<T> {
  const cookieRoute = COOKIE_ROUTES.includes(path);
  const sentToken = accessToken;
  let response = await send(path, options, sentToken, cookieRoute, idempotencyKey);

  if (response.status === 401 && sentToken && !cookieRoute) {
    // Another call may have refreshed while this one was in flight: then just use its token.
    const token = accessToken !== sentToken ? accessToken : await refreshAccessToken();
    if (token) {
      response = await send(path, options, token, cookieRoute, idempotencyKey);
    }
    if (response.status === 401) {
      onUnauthorized?.();
    }
  }

  if (!response.ok) {
    throw await toError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  // A queued action may answer 202 with no body (POST /change-requests/{id}/checks/rerun).
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export async function apiDownload(
  path: string,
  filename: string,
  query?: RequestOptions["query"],
): Promise<void> {
  const options: RequestOptions = { query, timeoutMs: TIMEOUT_MS.download };
  const cookieRoute = COOKIE_ROUTES.includes(path);
  const sentToken = accessToken;
  let response = await send(path, options, sentToken, cookieRoute);

  if (response.status === 401 && sentToken && !cookieRoute) {
    const token = accessToken !== sentToken ? accessToken : await refreshAccessToken();
    if (token) {
      response = await send(path, options, token, cookieRoute);
    }
    if (response.status === 401) {
      onUnauthorized?.();
    }
  }

  if (!response.ok) {
    throw await toError(response);
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");

  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function send(
  path: string,
  options: RequestOptions,
  token: string | null,
  cookieRoute: boolean,
  idempotencyKey?: string,
): Promise<Response> {
  const headers: Record<string, string> = cookieRoute ? { ...CSRF_HEADERS } : {};
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  let body: BodyInit | undefined;
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.json);
  } else if (options.form) {
    body = options.form; // the browser sets the multipart / urlencoded content type
  }

  const limit = timeoutOf(options);
  const controller = new AbortController();
  const stop = () => controller.abort(options.signal?.reason);
  if (options.signal?.aborted) stop();
  options.signal?.addEventListener("abort", stop, { once: true });
  let timedOut = false;
  const timer =
    limit === null
      ? undefined
      : window.setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, limit);

  try {
    return await fetch(apiUrl(path, options.query), {
      method: methodOf(options),
      headers,
      body,
      signal: controller.signal,
      // Cross-origin, the browser stores and sends the refresh cookie only with "include".
      ...(cookieRoute ? { credentials: "include" as const } : {}),
    });
  } catch (error) {
    if (timedOut) {
      throw new ApiError(0, "timeout", "The server took too long to answer. Try again in a moment.");
    }
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection.");
  } finally {
    window.clearTimeout(timer);
  }
}
