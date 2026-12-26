import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiDownload, apiFetch, TIMEOUT_MS } from "../src/api/client";

const ok = () => new Response("{}", { status: 201 });
const refused = (status: number, code: string) =>
  new Response(JSON.stringify({ error: { code, message: "x" } }), { status });
const lost = () => Promise.reject(new TypeError("Failed to fetch"));

let answers: (() => Response | Promise<Response>)[] = [];
let inits: RequestInit[] = [];
const keyOf = (index: number) => (inits[index].headers as Record<string, string>)["Idempotency-Key"];

beforeEach(() => {
  answers = [];
  inits = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init: RequestInit) => {
      inits.push(init);
      return Promise.resolve().then(() => (answers.shift() ?? ok)());
    }),
  );
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const post = (body: string, path = "/issues/i1/comments") => apiFetch(path, { method: "POST", json: { body } });

describe("a request that creates something", () => {
  it("carries a key the server accepts, a new one each time", async () => {
    await post("one");
    await post("one");
    expect(keyOf(0)).toMatch(/^[A-Za-z0-9_-]{16,128}$/);
    expect(keyOf(1)).not.toBe(keyOf(0));
  });

  it("is repeated with the same key when no answer came, until one does", async () => {
    answers = [lost, () => refused(409, "request_in_progress"), ok, ok];
    await expect(post("two")).rejects.toMatchObject({ code: "network_error" });
    await expect(post("two")).rejects.toMatchObject({ code: "request_in_progress" });
    await post("two");
    await post("two");
    expect(new Set([0, 1, 2].map(keyOf)).size).toBe(1);
    expect(keyOf(3)).not.toBe(keyOf(0));
  });

  it("takes a new key for other content, another place, and after a refusal", async () => {
    answers = [lost, ok, ok, () => refused(422, "validation_error"), ok];
    await expect(post("three")).rejects.toBeTruthy();
    await post("other words");
    await post("three", "/issues/i2/comments");
    await expect(post("four")).rejects.toBeTruthy();
    await post("four");
    expect(new Set(inits.map((_, index) => keyOf(index))).size).toBe(5);
  });

  it("forgets a key after a while, so writing the same thing later writes it again", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    answers = [lost, ok];
    await expect(post("five")).rejects.toBeTruthy();
    vi.setSystemTime(Date.now() + 11 * 60_000);
    await post("five");
    expect(keyOf(1)).not.toBe(keyOf(0));
  });

  it("knows an upload by its file", async () => {
    const upload = (name: string) => {
      const form = new FormData();
      form.append("file", new File(["x"], name, { lastModified: 1 }));
      return apiFetch("/projects/p1/documents", { form });
    };
    answers = [lost, ok, ok];
    await expect(upload("a.docx")).rejects.toBeTruthy();
    await upload("b.docx");
    await upload("a.docx");
    expect(keyOf(1)).not.toBe(keyOf(0));
    expect(keyOf(2)).toBe(keyOf(0));
  });

  it("only a POST carries one, and never a sign-in", async () => {
    await apiFetch("/projects/p1");
    await apiFetch("/channels/c1", { method: "PATCH", json: {} });
    await apiFetch("/auth/login", { method: "POST", form: new URLSearchParams() });
    expect(inits.map((_, index) => keyOf(index))).toEqual([undefined, undefined, undefined]);
  });
});

describe("a request that gets no answer", () => {
  const hanging = () =>
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init: RequestInit) =>
          new Promise((_, reject) => {
            init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
          }),
      ),
    );

  it.each([
    ["a read", () => apiFetch("/projects/p1"), TIMEOUT_MS.read],
    ["a POST", () => post("slow"), TIMEOUT_MS.write],
    ["a download", () => apiDownload("/projects/p1/export", "x.pdf"), TIMEOUT_MS.download],
  ])("ends: %s", async (_name, ask, limit) => {
    vi.useFakeTimers();
    hanging();
    const settled = vi.fn();
    const outcome = ask().catch((error: unknown) => (settled(), error));
    await vi.advanceTimersByTimeAsync(limit - 1);
    expect(settled).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(await outcome).toMatchObject({ status: 0, code: "timeout" });
  });

  it("an upload has no limit, because a large file takes long on a slow line", async () => {
    vi.useFakeTimers();
    hanging();
    const settled = vi.fn();
    void apiFetch("/projects/p1/documents", { form: new FormData() }).catch(settled);
    await vi.advanceTimersByTimeAsync(60 * 60_000);
    expect(settled).not.toHaveBeenCalled();
  });

  it("still ends at once when the page is left", async () => {
    hanging();
    const leave = new AbortController();
    const outcome = apiFetch("/projects/p1", { signal: leave.signal }).catch((error: unknown) => error);
    leave.abort();
    expect(await outcome).toMatchObject({ name: "AbortError" });
  });
});
