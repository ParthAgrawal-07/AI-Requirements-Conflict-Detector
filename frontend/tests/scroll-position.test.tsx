import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { createMemoryRouter, Link, Outlet, RouterProvider } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { useScrollPosition } from "../src/app/useScrollPosition";

function Shell() {
  const content = useRef<HTMLElement>(null);
  useScrollPosition(content);
  return (
    <main ref={content}>
      <Link to="/issue">An issue</Link>
      <Link to="/list?page=2">Next page</Link>
      <Outlet />
    </main>
  );
}

function show() {
  const router = createMemoryRouter(
    [{ element: <Shell />, children: [{ path: "/list", element: <p>List</p> }, { path: "/issue", element: <p>Issue</p> }] }],
    { initialEntries: ["/list"] },
  );
  render(<RouterProvider router={router} />);
  const main = screen.getByRole("main");
  const scrollTo = (top: number) =>
    act(() => {
      main.scrollTop = top;
      main.dispatchEvent(new Event("scroll"));
    });
  return { router, main, scrollTo };
}

describe("the scroll position", () => {
  it("starts a new page at its top, and Back returns to where the reader was", async () => {
    const { router, main, scrollTo } = show();
    scrollTo(640);
    await userEvent.click(screen.getByRole("link", { name: "An issue" }));
    expect(await screen.findByText("Issue")).toBeInTheDocument();
    expect(main.scrollTop).toBe(0);

    scrollTo(120);
    await act(() => router.navigate(-1));
    expect(await screen.findByText("List")).toBeInTheDocument();
    expect(main.scrollTop).toBe(640);

    await act(() => router.navigate(1));
    expect(main.scrollTop).toBe(120);
  });

  it("stays where it is when only the filters or the page number change", async () => {
    const { main, scrollTo } = show();
    scrollTo(300);
    await userEvent.click(screen.getByRole("link", { name: "Next page" }));
    expect(main.scrollTop).toBe(300);
  });
});
