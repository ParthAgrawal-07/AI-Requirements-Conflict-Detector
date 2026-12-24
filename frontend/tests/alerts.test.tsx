// Alerts to other apps (FR-69, ADR-53).
import { afterEach, describe, expect, it, vi } from "vitest";
import { AlertsTab } from "../src/features/members/AlertsTab";
import { EVENT_GROUPS, USUAL_EVENTS, type Alert, type AlertMessage } from "../src/features/members/alerts";
import { mockApi, renderWithProviders, screen, waitFor, within } from "./test-utils";

afterEach(() => vi.unstubAllGlobals());

const at = "2026-12-24T10:00:00Z";
const message = (fields: Partial<AlertMessage> = {}): AlertMessage => ({
  id: "m1",
  event: "issue.opened",
  title: "Riya opened ISS-1",
  status: "delivered",
  attempts: 1,
  response_status: 200,
  error: null,
  created_at: at,
  finished_at: at,
  next_attempt_at: null,
  ...fields,
});
const alert = (fields: Partial<Alert> = {}): Alert => ({
  id: "w1",
  name: "Team chat",
  kind: "slack",
  host: "hooks.slack.com",
  events: ["issue.opened"],
  active: true,
  paused_reason: null,
  created_at: at,
  last_delivery: null,
  ...fields,
});

function setup(alerts: Alert[], more: Record<string, unknown> = {}) {
  const api = mockApi({ "GET /api/v1/projects/p1/webhooks": alerts, ...more });
  const sent = (method: string): unknown =>
    JSON.parse(String(api.calls.find((call) => call.method === method)?.body ?? "null"));
  return { ...renderWithProviders(<AlertsTab projectId="p1" />), ...api, sent };
}

describe("AlertsTab", () => {
  it("adds an app with the usual events, and shows a signing secret once", async () => {
    const created = { ...alert({ name: "Tracker", kind: "json" }), secret: "whsec_abc" };
    const { user, sent } = setup([], { "POST /api/v1/projects/p1/webhooks": [201, created] });
    expect(await screen.findByText("No app gets alerts yet.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add an app" }));
    const form = within(screen.getByRole("form", { name: "Add an app" }));
    await user.selectOptions(form.getByLabelText("App"), "json");
    await user.type(form.getByLabelText("Name"), "Tracker");
    await user.type(form.getByLabelText(/^Address/), "https://tracker.example.com/in");
    await user.click(form.getByRole("checkbox", { name: "A baseline is frozen" }));
    await user.click(form.getByRole("button", { name: "Add" }));

    expect(await screen.findByLabelText("Signing secret of Tracker")).toHaveValue("whsec_abc");
    expect(sent("POST")).toEqual({
      name: "Tracker",
      kind: "json",
      url: "https://tracker.example.com/in",
      events: USUAL_EVENTS.filter((id) => id !== "baseline.frozen"),
    });
    await user.click(screen.getByRole("button", { name: "I have copied it" }));
    expect(screen.queryByLabelText("Signing secret of Tracker")).not.toBeInTheDocument();
  });

  it("keeps the form and says why when the address is refused", async () => {
    const refusal = { error: { code: "bad_address", message: "The address must start with https://" } };
    const { user } = setup([], { "POST /api/v1/projects/p1/webhooks": [400, refusal] });
    await user.click(await screen.findByRole("button", { name: "Add an app" }));
    await user.type(screen.getByLabelText("Name"), "Chat");
    await user.type(screen.getByLabelText(/^Address/), "http://chat.example.com");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("The address must start with https://")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("Chat");
  });

  it("needs at least one event", async () => {
    const { user } = setup([alert()]);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("form", { name: "Edit Team chat" }));
    await user.click(form.getByRole("checkbox", { name: "Opened, also by the analysis" }));
    expect(form.getByRole("alert")).toHaveTextContent("Choose at least one.");
    expect(form.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("keeps the address unless a new one is typed", async () => {
    const { user, sent } = setup([alert()], { "PATCH /api/v1/webhooks/w1": alert() });
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    expect(screen.queryByRole("button", { name: /signing secret/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent("PATCH")).toEqual({ name: "Team chat", events: ["issue.opened"] }));
  });

  it("says why it was switched off, and switches it on", async () => {
    const reason = "Switched off after 5 messages in a row did not arrive.";
    const off = alert({ active: false, paused_reason: reason, last_delivery: message({ status: "failed", error: "Gone." }) });
    const { user, sent } = setup([off], { "PATCH /api/v1/webhooks/w1": alert() });
    expect(await screen.findByRole("alert")).toHaveTextContent(reason);
    expect(screen.getByText("Not delivered")).toBeInTheDocument();
    expect(screen.getByText(/Gone\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Switch on" }));
    await waitFor(() => expect(sent("PATCH")).toEqual({ active: true }));
  });

  it("tells whether a test arrived", async () => {
    const failed = message({ status: "failed", error: "The other app did not answer in time." });
    const { user } = setup([alert()], { "POST /api/v1/webhooks/w1/test": failed });
    await user.click(await screen.findByRole("button", { name: "Send a test to Team chat" }));
    expect(await screen.findByText("The other app did not answer in time.")).toBeInTheDocument();
  });

  it("lists the messages and sends one again", async () => {
    const rows = [
      message({ id: "m2", title: "Riya closed ISS-1", status: "pending", attempts: 2, next_attempt_at: at, error: "Busy." }),
      message({ status: "failed", error: "Gone." }),
    ];
    const { user, calls } = setup([alert()], {
      "GET /api/v1/webhooks/w1/deliveries": rows,
      "POST /api/v1/webhooks/w1/deliveries/m1/resend": [202, message({ status: "pending" })],
    });
    await user.click(await screen.findByRole("button", { name: "Messages" }));
    const items = within(await screen.findByRole("list", { name: "Messages to Team chat" })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent(/Trying again.*Riya closed ISS-1.*Busy\. Next try/);
    expect(within(items[0]).queryByRole("button")).not.toBeInTheDocument();
    await user.click(within(items[1]).getByRole("button", { name: "Send again: Riya opened ISS-1" }));
    await waitFor(() => expect(calls.some((call) => call.path.endsWith("/m1/resend"))).toBe(true));
  });

  it("asks before removing", async () => {
    const { user, calls } = setup([alert()], { "DELETE /api/v1/webhooks/w1": [204, null] });
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    expect(calls.some((call) => call.method === "DELETE")).toBe(false);
    await user.click(screen.getByRole("button", { name: "Remove Team chat" }));
    await waitFor(() => expect(calls.some((call) => call.method === "DELETE")).toBe(true));
  });

  it("offers every event the server knows, once", () => {
    const ids = EVENT_GROUPS.flatMap((group) => group.events.map((event) => event.id));
    expect(new Set(ids).size).toBe(ids.length);
    expect(USUAL_EVENTS.every((id) => ids.includes(id))).toBe(true);
  });
});
