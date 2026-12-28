import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/api/client";
import { LoadError } from "../src/components/LoadError";

const failed = (status: number) => ({
  refetch: vi.fn(),
  isFetching: false,
  error: new ApiError(status, "code", "message"),
});

describe("LoadError", () => {
  it("asks again on a click, and shows that it is asking", async () => {
    const query = failed(503);
    const { rerender } = render(<LoadError query={query}>The issues could not be loaded.</LoadError>);
    expect(screen.getByRole("alert")).toHaveTextContent("The issues could not be loaded.");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(query.refetch).toHaveBeenCalledTimes(1);
    rerender(<LoadError query={{ ...query, isFetching: true }}>The issues could not be loaded.</LoadError>);
    expect(screen.getByRole("button", { name: "Try again" })).toBeDisabled();
  });

  it.each([403, 404])("offers no second try when it cannot help (%i)", (status) => {
    render(<LoadError query={failed(status)}>This issue could not be loaded.</LoadError>);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
