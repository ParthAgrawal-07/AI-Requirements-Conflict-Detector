// What people type survives a reload, on their own terms (ADR-74).
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { forgetTyped, setTypedOwner, useKeptText } from "../src/app/useKeptText";

const type = (place: string | null, text: string, initial?: string) => {
  const { result } = renderHook(() => useKeptText(place, initial));
  act(() => result.current[1](text));
  return result;
};
const reopened = (place: string | null, initial?: string) =>
  renderHook(() => useKeptText(place, initial)).result.current[0];

beforeEach(() => setTypedOwner("ana"));
afterEach(() => {
  vi.useRealTimers();
  localStorage.clear();
});

describe("useKeptText", () => {
  it("brings the text back, until it is sent", () => {
    const field = type("comment.1", "Half a thought");
    expect(reopened("comment.1")).toBe("Half a thought");
    expect(reopened("comment.2")).toBe("");
    act(() => field.current[1](""));
    expect(localStorage).toHaveLength(0);
  });

  it("keeps nothing for a text that is as it was, or for a field without a place", () => {
    type("change.1", "The system shall log in.", "The system shall log in.");
    type(null, "secret");
    expect(localStorage).toHaveLength(0);
    expect(reopened(null, "start")).toBe("start");
  });

  it("follows the form to another subject", () => {
    type("comment.2", "Second");
    const { result, rerender } = renderHook(({ place }) => useKeptText(place), {
      initialProps: { place: "comment.1" },
    });
    act(() => result.current[1]("First"));
    rerender({ place: "comment.2" });
    expect(result.current[0]).toBe("Second");
    rerender({ place: "comment.1" });
    expect(result.current[0]).toBe("First");
  });

  it("goes when the person signs out, somebody else signs in, or two weeks pass", () => {
    type("comment.1", "Mine");
    setTypedOwner("ana"); // the session ran out, and she is back
    expect(reopened("comment.1")).toBe("Mine");
    setTypedOwner("ben");
    expect(localStorage).toHaveLength(0);

    type("comment.1", "Ben's");
    localStorage.setItem("rcd.theme", "dark");
    forgetTyped();
    expect(Object.keys(localStorage)).toEqual(["rcd.theme"]);

    vi.useFakeTimers();
    type("comment.1", "Old");
    vi.advanceTimersByTime(15 * 24 * 60 * 60 * 1000);
    expect(reopened("comment.1")).toBe("");
  });

  it("still works in a browser that keeps nothing", () => {
    const refuse = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full");
    });
    expect(type("comment.1", "Typed").current[0]).toBe("Typed");
    refuse.mockRestore();
    localStorage.setItem("rcd.typed.ana.comment.1", "{damaged");
    expect(reopened("comment.1")).toBe("");
  });
});
