// Choosing from lists of any length (roadmap item 8): the server searches, the browser holds a page.
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchAllPages } from "../src/api/pages";
import { Drawer } from "../src/components/Drawer";
import { RequirementPicker } from "../src/features/requirements/RequirementPicker";
import { mockApi, pickMatch, renderWithProviders, screen, waitFor } from "./test-utils";

afterEach(() => vi.unstubAllGlobals());

const TOTAL = 5000;
const requirement = (n: number) => ({
  requirement_id: `r${n}`,
  source_req_id: `REQ-${n}`,
  body: `The system shall do thing ${n}.`,
});

/** A server with 5,000 requirements that answers like GET /projects/{p}/requirements. */
function server({ hold }: { hold?: string } = {}) {
  const asked: { q: string; signal?: AbortSignal | null; returned: number }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      const q = url.searchParams.get("q") ?? "";
      if (hold !== undefined && q === hold) {
        asked.push({ q, signal: init?.signal, returned: 0 });
        return new Promise<Response>((_, reject) =>
          init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))),
        );
      }
      const offset = Number(url.searchParams.get("offset") ?? 0);
      const limit = Number(url.searchParams.get("limit"));
      const matches = Array.from({ length: TOTAL }, (_, i) => requirement(i + 1)).filter((r) =>
        r.source_req_id.toLowerCase().includes(q.toLowerCase()),
      );
      const items = matches.slice(offset, offset + limit);
      asked.push({ q, returned: items.length });
      return new Response(JSON.stringify({ items, total: matches.length, limit, offset }));
    }),
  );
  return asked;
}

function Form({ onSubmit = () => undefined, onClose = () => undefined }: { onSubmit?: () => void; onClose?: () => void }) {
  const [value, setValue] = useState("");
  return (
    <Drawer open title="Form" onClose={onClose}>
      <form onSubmit={(event) => (event.preventDefault(), onSubmit())}>
        <RequirementPicker projectId="p1" label="Requirement" value={value} onChange={setValue} exclude={["r2"]} />
        <output>{value}</output>
      </form>
    </Drawer>
  );
}

describe("RequirementPicker", () => {
  it("distinguishes repeated imports in search without repeating the printed ID", async () => {
    const items = ["r31", "r32"].map((id) => ({
      requirement_id: id, source_req_id: "REQ-014", body: "REQ-014: End the session.", owner_name: "Asha",
    }));
    mockApi({ "GET /api/v1/projects/p1/requirements": { items, total: 2 } });
    const { user } = renderWithProviders(<Form />);
    await user.click(screen.getByLabelText("Requirement"));
    const matches = await screen.findAllByRole("option");
    expect(matches[0]).toHaveTextContent("REQ-014 — End the session. · Asha · r31");
    expect(matches[1]).toHaveTextContent("REQ-014 — End the session. · Asha · r32");
    await user.click(matches[1]);
    expect(screen.getByText("r32")).toBeInTheDocument();
  });

  it("finds requirement 5,000 without loading the others", async () => {
    const asked = server();
    const { user } = renderWithProviders(<Form />);
    await pickMatch(user, screen.getByLabelText("Requirement"), /^REQ-5000 /, "req-5000");
    expect(screen.getByText("r5000")).toBeInTheDocument();
    expect(asked.reduce((sum, call) => sum + call.returned, 0)).toBeLessThanOrEqual(60);
  });

  it("says how much there is and loads more on request", async () => {
    server();
    const { user } = renderWithProviders(<Form />);
    await user.click(screen.getByLabelText("Requirement"));
    expect(await screen.findByText(/19 of 4999 shown/)).toBeInTheDocument(); // one is excluded
    await user.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(39));
    expect(screen.queryByRole("option", { name: /^REQ-2 / })).not.toBeInTheDocument();
  });

  it("cancels a search nobody waits for any more", async () => {
    const asked = server({ hold: "req-9" });
    const { user } = renderWithProviders(<Form />);
    const field = screen.getByLabelText("Requirement");
    await user.type(field, "req-9");
    await waitFor(() => expect(asked.some((call) => call.q === "req-9")).toBe(true));
    await user.type(field, "99");
    expect(await screen.findByRole("option", { name: /^REQ-999 / })).toBeInTheDocument();
    expect(asked.find((call) => call.q === "req-9")?.signal?.aborted).toBe(true);
  });

  it("works from the keyboard; Escape closes the list and not the drawer, Enter does not submit", async () => {
    server();
    const onSubmit = vi.fn();
    const onClose = vi.fn();
    const { user } = renderWithProviders(<Form onSubmit={onSubmit} onClose={onClose} />);
    const field = screen.getByRole("combobox", { name: "Requirement" });
    await user.click(field);
    await screen.findByRole("option", { name: /^REQ-1 / });
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(field).toHaveAttribute("aria-activedescendant", screen.getByRole("option", { name: /^REQ-3 / }).id);
    await user.keyboard("{Enter}");
    expect(screen.getByText("r3")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-expanded", "false");
    await user.keyboard("{ArrowDown}{Escape}");
    expect(field).toHaveAttribute("aria-expanded", "false");
    expect(field).toHaveValue("REQ-3 — The system shall do thing 3.");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });

  it("says when nothing matches", async () => {
    server();
    const { user } = renderWithProviders(<Form />);
    await user.type(screen.getByLabelText("Requirement"), "zzz");
    expect(await screen.findByText("Nothing found.")).toBeInTheDocument();
  });
});

describe("fetchAllPages", () => {
  const serve = (count: number) => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const query = new URL(String(input)).searchParams;
      const offset = Number(query.get("offset") ?? 0);
      const size = Math.max(0, Math.min(100, count - offset));
      return new Response(JSON.stringify({ items: Array.from({ length: size }, (_, i) => offset + i), total: count }));
    });
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  };

  it.each([
    [0, 1],
    [100, 1],
    [101, 2],
    [250, 3],
  ])("reads all of %i items in %i requests", async (count, requests) => {
    const fetchMock = serve(count);
    const all = await fetchAllPages<number>("/x", {});
    expect(all.items).toEqual(Array.from({ length: count }, (_, i) => i));
    expect(fetchMock).toHaveBeenCalledTimes(requests);
  });

  it("stops at 2,000 and still tells the total", async () => {
    serve(5000);
    const all = await fetchAllPages<number>("/x", {});
    expect([all.items.length, all.total]).toEqual([2000, 5000]);
  });
});
