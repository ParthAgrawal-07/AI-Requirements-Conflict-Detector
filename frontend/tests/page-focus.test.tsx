import { act, fireEvent, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { pageTitle } from "../src/app/pageTitle";
import { usePageFocus } from "../src/app/usePageFocus";
import { routes } from "../src/app/routes";
import { ToastProvider, useToast } from "../src/components/Toast";
import type { RouteObject } from "react-router-dom";

const paths = (list: RouteObject[], base = ""): string[] =>
  list.flatMap((route) => {
    const path = route.path?.startsWith("/") ? route.path : [base, route.path].filter(Boolean).join("/");
    return [...(route.path || route.index ? [path] : []), ...paths(route.children ?? [], path)];
  });

describe("page titles (WCAG 2.4.2)", () => {
  it("names every page a member can open", () => {
    const untitled = paths(routes)
      .filter((path) => path !== "/" && path !== "*" && !/prototype|spike|kit/.test(path))
      .filter((path) => pageTitle(path.replace(/:\w+/g, "x")) === "CohereSpace");
    expect(untitled).toEqual([]);
  });

  it("prefers the most specific page and says nothing about its content", () => {
    expect(pageTitle("/w/1/p/2/changes/new")).toBe("New change request · CohereSpace");
    expect(pageTitle("/w/1/p/2/changes/9")).toBe("Change request · CohereSpace");
    expect(pageTitle("/w/1/p/2")).toBe("Project home · CohereSpace");
    expect(pageTitle("/nowhere")).toBe("CohereSpace");
  });
});

function Shell() {
  const content = useRef<HTMLElement>(null);
  usePageFocus(content);
  return (
    <>
      <Link to="/a?tab=2">Tab</Link>
      <Link to="/b">B</Link>
      <Link to="/c">C</Link>
      <main ref={content} tabIndex={-1}>
        <Routes>
          <Route path="/a" element={<p>A</p>} />
          <Route path="/b" element={<p>B page</p>} />
          <Route path="/c" element={<input aria-label="Name" autoFocus />} />
        </Routes>
      </main>
    </>
  );
}

describe("focus after moving to another page (WCAG 2.4.3)", () => {
  const go = (name: string) => {
    const link = screen.getByRole("link", { name });
    link.focus();
    fireEvent.click(link);
    return link;
  };

  it("moves to the content, but not on first load or when only a tab changes", () => {
    render(<MemoryRouter initialEntries={["/a"]}><Shell /></MemoryRouter>);
    expect(document.body).toHaveFocus();
    expect(go("Tab")).toHaveFocus();
    go("B");
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("leaves focus on the field a page chose", () => {
    render(<MemoryRouter initialEntries={["/a"]}><Shell /></MemoryRouter>);
    go("C");
    expect(screen.getByLabelText("Name")).toHaveFocus();
  });
});

describe("messages (WCAG 2.2.1)", () => {
  afterEach(() => vi.useRealTimers());

  it("keeps an error until it is dismissed", () => {
    vi.useFakeTimers();
    function Trigger() {
      const notify = useToast();
      return <button type="button" onClick={() => notify("Not saved", "error")}>Go</button>;
    }
    render(<ToastProvider><Trigger /></ToastProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Go" }));
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(screen.getByText("Not saved")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Not saved")).not.toBeInTheDocument();
  });
});
