// The menu and the density of the page (NFR-29, ADR-77).
import { beforeEach, describe, expect, it, vi } from "vitest";
import { startDensity, useDensity } from "../src/app/density";
import { Menu } from "../src/components/Menu";
import { SearchPicker } from "../src/components/SearchPicker";
import { fireEvent, render, screen, userEvent } from "./test-utils";

describe("Menu", () => {
  it("names its popover on the button, closes it and runs the action", async () => {
    const onSelect = vi.fn();
    render(<Menu label="More" items={[{ label: "Escalate", icon: "flag", onSelect }, { label: "Remove", danger: true, onSelect: vi.fn() }]} />);
    const button = screen.getByRole("button", { name: "More" });
    const list = document.getElementById(button.getAttribute("popovertarget")!)!;
    expect(list).toHaveAttribute("popover", "auto");
    const hide = vi.fn();
    list.hidePopover = hide; // jsdom has none
    await userEvent.setup().click(screen.getByRole("button", { name: "Escalate" }));
    expect(hide).toHaveBeenCalledOnce();
    expect(onSelect).toHaveBeenCalledOnce();
  });
});

function Switch() {
  const [density, choose] = useDensity();
  return <button onClick={() => choose(density === "compact" ? "comfortable" : "compact")}>{density}</button>;
}

describe("density", () => {
  beforeEach(() => localStorage.clear());

  it("applies at once, and again after a reload", () => {
    startDensity();
    expect(document.documentElement.dataset.density).toBe("comfortable");
    render(<Switch />);
    fireEvent.click(screen.getByRole("button", { name: "comfortable" }));
    expect(document.documentElement.dataset.density).toBe("compact");
    document.documentElement.dataset.density = "";
    startDensity();
    expect(document.documentElement.dataset.density).toBe("compact");
  });

  it("still works while storage is off", () => {
    const off = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("off"); });
    const read = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("off"); });
    render(<Switch />);
    fireEvent.click(screen.getByRole("button", { name: "comfortable" }));
    expect(document.documentElement.dataset.density).toBe("compact");
    off.mockRestore();
    read.mockRestore();
  });
});

it("heads each group of matches once, and the arrow keys pass over the headings", async () => {
  const onPick = vi.fn();
  render(
    <SearchPicker label="Find" value={null} onPick={onPick} query="" onQuery={vi.fn()} total={3} loading={false}
      options={[{ id: "a", label: "Map", group: "Pages" }, { id: "b", label: "Issues", group: "Pages" }, { id: "c", label: "REQ-1", group: "Requirements" }]} />,
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole("combobox"));
  expect(screen.getAllByText("Pages")).toHaveLength(1);
  expect(screen.getAllByRole("option")).toHaveLength(3);
  await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{Enter}");
  expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: "c" }));
});
