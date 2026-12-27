import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiFetch, problemInWords } from "../src/api/client";
import { problemOf, startFormMessages } from "../src/app/formMessages";
import { Field } from "../src/features/auth/Field";
import { mockApi, render, screen, userEvent, waitFor } from "./test-utils";

let stop = () => {};
beforeEach(() => (stop = startFormMessages()));
afterEach(() => {
  stop();
  vi.unstubAllGlobals();
});

function Form({ onSend }: { onSend: () => void }) {
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onSend();
      }}
    >
      <label>
        Title
        <input required minLength={3} />
      </label>
      <label htmlFor="mail">E-mail</label>
      <input id="mail" type="email" required aria-describedby="hint" />
      <span id="hint">Your work address</span>
      <label>
        Kind
        <select required defaultValue="">
          <option value="">Choose…</option>
          <option>Bug</option>
        </select>
      </label>
      <label>
        Days
        <input type="number" min={2} max={9} defaultValue={1} />
      </label>
      <button>Send</button>
      <button type="reset">Start again</button>
    </form>
  );
}

describe("what is wrong with a field", () => {
  it("is said next to every field at once, and goes away when it is right", async () => {
    const onSend = vi.fn();
    render(<Form onSend={onSend} />);
    const send = screen.getByRole("button", { name: "Send" });
    await userEvent.click(send);

    const title = screen.getByRole("textbox", { name: "Title" }); // the message is not part of its name
    const mail = screen.getByRole("textbox", { name: "E-mail" });
    expect(title).toHaveFocus();
    expect(title).toHaveAccessibleDescription("Fill this in.");
    expect(title).toBeInvalid();
    expect(mail).toHaveAccessibleDescription("Your work address Fill this in.");
    expect(screen.getByRole("combobox")).toHaveAccessibleDescription("Choose one.");
    expect(screen.getByRole("spinbutton")).toHaveAccessibleDescription("Enter 2 or more.");

    await userEvent.type(title, "abc");
    expect(title).not.toHaveAttribute("aria-invalid");
    expect(title).not.toHaveAccessibleDescription();

    await userEvent.type(mail, "someone");
    expect(mail).toHaveAccessibleDescription("Your work address Enter an e-mail address, like name@example.com.");
    await userEvent.type(mail, "@example.com");
    expect(mail).toHaveAccessibleDescription("Your work address");

    await userEvent.selectOptions(screen.getByRole("combobox"), "Bug");
    await userEvent.clear(screen.getByRole("spinbutton"));
    expect(document.querySelectorAll(".field-problem")).toHaveLength(0);
    expect(onSend).not.toHaveBeenCalled();
    await userEvent.click(send);
    expect(onSend).toHaveBeenCalledOnce();
  });

  it("counts the characters", () => {
    const input = Object.assign(document.createElement("input"), { minLength: 3, value: "ab" });
    Object.defineProperty(input, "validity", { value: { tooShort: true } }); // jsdom never says so
    expect(problemOf(input)).toBe("Use at least 3 characters; this has 2.");
  });

  it("goes away with a reset", async () => {
    render(<Form onSend={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(document.querySelectorAll(".field-problem")).toHaveLength(4);
    await userEvent.click(screen.getByRole("button", { name: "Start again" }));
    expect(document.querySelectorAll(".field-problem")).toHaveLength(0);
  });

  it("comes from the server in words, with the name of the field", async () => {
    mockApi({
      "POST /api/v1/things": [
        422,
        {
          error: {
            code: "validation_error",
            message: "Request validation failed",
            details: [
              { field: "workspace_name", message: "String should have at least 2 characters", type: "string_too_short" },
              { field: "rows.0.owner_id", message: "Field required", type: "missing" },
            ],
          },
        },
      ],
    });
    const error = await apiFetch("/things", { json: {} }).catch((caught: unknown) => caught as ApiError);
    expect(error).toMatchObject({
      message: "Workspace name: Use at least 2 characters. Owner id: Fill this in.",
      fieldErrors: { workspace_name: "Use at least 2 characters." },
    });
  });

  it.each([
    ["Value error, Use a key that starts with gsk_", "Use a key that starts with gsk_"],
    ["value is not a valid email address: no @", "Enter an e-mail address, like name@example.com."],
    ["Input should be less than or equal to 1000", "Enter 1000 or less."],
    ["Something new", "Something new"],
  ])("puts %s in words", (said, words) => expect(problemInWords(said)).toBe(words));

  it("marks the first field the server refused and goes there", async () => {
    const form = (error?: string) => (
      <>
        <Field id="a" label="Name"><input id="a" /></Field>
        <Field id="b" label="Code" error={error}><input id="b" /></Field>
        <Field id="c" label="Password" error={error}><input id="c" /></Field>
      </>
    );
    const { rerender } = render(form());
    rerender(form("Not this one"));
    const code = screen.getByRole("textbox", { name: "Code" });
    await waitFor(() => expect(code).toHaveFocus());
    expect(code).toBeInvalid();
    expect(code).toHaveAccessibleDescription("Not this one");
    rerender(form());
    expect(code).toBeValid();
  });
});
