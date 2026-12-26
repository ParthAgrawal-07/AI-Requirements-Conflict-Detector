import { afterEach, describe, expect, it, vi } from "vitest";
import type { InfiniteData, QueryClient } from "@tanstack/react-query";
import { upsertMessage, type Message, type MessagePage } from "../src/features/channels/api";
import { ChannelView } from "../src/features/channels/ChannelView";
import { VoteTally } from "../src/features/discussion/VoteTally";
import { WatchButton } from "../src/features/discussion/WatchButton";
import { withVote, type Tally } from "../src/features/discussion/api";
import { countsAfter, useMarkRead, useNotificationCounts, type Counts } from "../src/features/notifications/api";
import { act, renderWithProviders, screen, waitFor } from "./test-utils";

vi.mock("../src/app/auth", async (original) => ({
  ...(await original<typeof import("../src/app/auth")>()),
  useAuth: () => ({ user: { id: "u-me", full_name: "Me" }, token: "t", loading: false }),
}));
afterEach(() => vi.unstubAllGlobals());

const permissions = {
  workspace_id: "w1",
  project_id: "p1",
  role: { id: "r", name: "Developer", is_default: true },
  permissions: ["view", "message.post", "req.vote"],
  protected_only: [],
};

/** Reads are answered at once. A write waits until the test answers it. */
function server(reads: Record<string, unknown>) {
  const writes: { path: string; answer: (status: number, body?: unknown) => void }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: string, init?: RequestInit) => {
      const path = new URL(input).pathname.replace("/api/v1", "");
      const reply = (status: number, body: unknown) =>
        new Response(status === 204 ? null : JSON.stringify(body ?? {}), { status });
      if ((init?.method ?? "GET") === "GET") {
        return Promise.resolve(path in reads ? reply(200, reads[path]) : reply(404, { error: { code: "x", message: "x" } }));
      }
      if (path.endsWith("/read") && path.startsWith("/channels")) return Promise.resolve(reply(204, null));
      return new Promise<Response>((resolve) =>
        writes.push({ path, answer: (status, body) => resolve(reply(status, body)) }),
      );
    }),
  );
  return writes;
}
const failure = { error: { code: "server_error", message: "It did not work" } };
const tally = (mine: Tally["mine"], support: number, oppose: number): Tally => ({ mine, support, oppose, votes: [], decides: false });

describe("votes", () => {
  it("counts a vote, a change of mind and a withdrawal", () => {
    expect(withVote(tally(null, 1, 1), "support")).toMatchObject({ mine: "support", support: 2, oppose: 1 });
    expect(withVote(tally("support", 2, 1), "oppose")).toMatchObject({ mine: "oppose", support: 1, oppose: 2 });
    expect(withVote(tally("oppose", 1, 2), null)).toMatchObject({ mine: null, support: 1, oppose: 1 });
    expect(withVote(tally("support", 2, 1), "support")).toMatchObject({ support: 2, oppose: 1 });
  });

  it("shows a vote before the server has it, and takes it back when it was not saved", async () => {
    const reads = { "/change-requests/x1/votes": tally(null, 1, 0), "/me/permissions": permissions };
    const writes = server(reads);
    const { user } = renderWithProviders(<VoteTally changeRequestId="x1" />, { route: "/p/p1", path: "/p/:projectId" });
    await user.click(await screen.findByRole("button", { name: "Support" }));
    expect(await screen.findByText(/2 support, 0 oppose/)).toBeInTheDocument();
    expect(writes).toHaveLength(1);
    writes[0].answer(500, failure);
    expect(await screen.findByText(/1 support, 0 oppose/)).toBeInTheDocument();
    expect(screen.getByText("It did not work")).toBeInTheDocument();
  });

  it("two quick clicks are saved in order and end at the last one", async () => {
    const reads: Record<string, unknown> = { "/change-requests/x1/votes": tally(null, 0, 0), "/me/permissions": permissions };
    const writes = server(reads);
    const { user } = renderWithProviders(<VoteTally changeRequestId="x1" />, { route: "/p/p1", path: "/p/:projectId" });
    await user.click(await screen.findByRole("button", { name: "Support" }));
    await user.click(screen.getByRole("button", { name: "Oppose" }));
    expect(await screen.findByText(/0 support, 1 oppose/)).toBeInTheDocument();
    expect(writes).toHaveLength(1); // the second waits for the first
    await act(async () => writes[0].answer(200, tally("support", 1, 0)));
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(screen.getByText(/0 support, 1 oppose/)).toBeInTheDocument(); // no jump back
    reads["/change-requests/x1/votes"] = tally("oppose", 0, 1);
    await act(async () => writes[1].answer(200, tally("oppose", 0, 1)));
    expect(screen.getByText(/0 support, 1 oppose/)).toBeInTheDocument();
  });
});

it("watching shows at once and goes back when it was not saved", async () => {
  const writes = server({ "/issues/i1/watch": { watching: false, watchers: 2 } });
  const { user } = renderWithProviders(<WatchButton subject="issues" id="i1" />);
  await screen.findByText(/2/);
  await user.click(screen.getByRole("button", { name: /Watch/ }));
  expect(await screen.findByRole("button", { name: /Watching · 3/ })).toHaveAttribute("aria-pressed", "true");
  writes[0].answer(500, failure);
  expect(await screen.findByRole("button", { name: /Watch · 2/ })).toHaveAttribute("aria-pressed", "false");
});

describe("notifications", () => {
  const counts: Counts = { review: 2, assigned: 0, mentioned: 1, watching: 0, results: 0, join_requests: 0, total: 3 };

  it("counts down by group and never below zero", () => {
    expect(countsAfter(counts, ["review", "mentioned"])).toMatchObject({ review: 1, mentioned: 0, total: 1 });
    expect(countsAfter(counts, ["assigned"])).toMatchObject({ assigned: 0 });
    expect(countsAfter(counts, "all")).toMatchObject({ review: 0, total: 0 });
  });

  it("the badge goes down with the click and comes back when it was not saved", async () => {
    const writes = server({ "/notifications/counts": counts });
    function Badge() {
      const total = useNotificationCounts().data?.total;
      const read = useMarkRead();
      return <button onClick={() => read.mutate("all")}>{total ?? "…"}</button>;
    }
    const { user } = renderWithProviders(<Badge />);
    await user.click(await screen.findByRole("button", { name: "3" }));
    expect(await screen.findByRole("button", { name: "0" })).toBeInTheDocument();
    writes[0].answer(500, failure);
    expect(await screen.findByRole("button", { name: "3" })).toBeInTheDocument();
  });
});

describe("a chat message", () => {
  const sent = (body: string): Message => ({
    id: "m9", channel_id: "c1", parent_id: null, kind: "chat", body, author: { id: "u-me", full_name: "Me", is_member: true },
    mentions: [], created_at: "2026-10-24T10:42:00Z", edited_at: null, deleted: false, reply_count: 0, last_reply_at: null, cursor: "c",
  });
  const reads = () => ({
    "/channels/c1": { id: "c1", project_id: "p1", name: "general", topic: null, is_private: false, is_default: true, archived_at: null,
      created_by: null, created_at: "2026-10-01T00:00:00Z", unread_count: 0, last_message_at: null },
    "/workspaces/w1/members": [],
    "/channels/c1/messages": { items: [], next_cursor: null },
    "/me/permissions": permissions,
  });
  const open = async () => {
    const writes = server(reads());
    const view = renderWithProviders(<ChannelView />, {
      route: "/w/w1/p/p1/channels/c1", path: "/w/:workspaceId/p/:projectId/channels/:channelId",
    });
    const box = await screen.findByRole("combobox", { name: "Message #general" });
    await screen.findByText("No messages yet. Say hello.");
    return { ...view, writes, box };
  };
  const shown = (queryClient: QueryClient) =>
    queryClient.getQueryData<InfiniteData<MessagePage>>(["messages", "c1"])!.pages[0].items.map((item) => item.id);

  it("is in the list while it is being sent, and once when it was", async () => {
    const { user, box, writes, queryClient } = await open();
    await user.type(box, "Hello team{Enter}");
    expect(await screen.findByText(/sending…/)).toBeInTheDocument();
    expect(box).toHaveValue("");
    await act(async () => writes[0].answer(201, sent("Hello team")));
    await waitFor(() => expect(screen.queryByText(/sending…/)).not.toBeInTheDocument());
    expect(shown(queryClient)).toEqual(["m9"]);
  });

  it("never shows twice when the live event is faster than the answer", async () => {
    const { user, box, writes, queryClient } = await open();
    await user.type(box, "Hello team{Enter}");
    await screen.findByText(/sending…/);
    act(() => upsertMessage(queryClient, sent("Hello team")));
    expect(shown(queryClient)).toEqual(["m9"]);
    await act(async () => writes[0].answer(201, sent("Hello team")));
    expect(shown(queryClient)).toEqual(["m9"]);
  });

  it("leaves the list and comes back into the box when it was not sent", async () => {
    const { user, box, writes, queryClient } = await open();
    await user.type(box, "Hello team{Enter}");
    await screen.findByText(/sending…/);
    await user.type(box, "next");
    writes[0].answer(500, failure);
    expect(await screen.findByRole("alert")).toHaveTextContent("It did not work");
    expect(box).toHaveValue("Hello team\nnext");
    expect(shown(queryClient)).toEqual([]);
  });
});
