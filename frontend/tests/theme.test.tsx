import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "@testing-library/react";
import indexHtml from "../index.html?raw";
import { AppearanceCard, ThemeToggle } from "../src/app/ThemeControls";
import { startTheme } from "../src/app/theme";
import { render, screen, userEvent } from "./test-utils";

let deviceIsDark = false;
let deviceChanged = () => {};
let stop = () => {};
const shown = () => document.documentElement.dataset.theme;

beforeEach(() => {
  localStorage.clear();
  deviceIsDark = false;
  vi.stubGlobal("matchMedia", () => ({
    get matches() {
      return deviceIsDark;
    },
    addEventListener: (_: string, listener: () => void) => (deviceChanged = listener),
    removeEventListener: () => undefined,
  }));
  stop = startTheme();
});
afterEach(() => {
  stop();
  vi.unstubAllGlobals();
  delete document.documentElement.dataset.theme;
});

describe("light and dark", () => {
  it("follows the device until somebody chooses", async () => {
    render(<AppearanceCard />);
    expect(shown()).toBe("light");
    expect(screen.getByRole("radio", { name: "Same as this device" })).toBeChecked();

    deviceIsDark = true;
    act(() => deviceChanged());
    expect(shown()).toBe("dark");

    await userEvent.click(screen.getByRole("radio", { name: "Light" }));
    expect(shown()).toBe("light");
    act(() => deviceChanged());
    expect(shown()).toBe("light");

    await userEvent.click(screen.getByRole("radio", { name: "Same as this device" }));
    expect(shown()).toBe("dark");
    expect(localStorage).toHaveLength(0);
  });

  it("changes with one click in the top bar, and stays after a reload", async () => {
    render(<ThemeToggle />);
    await userEvent.click(screen.getByRole("button", { name: "Use dark colours" }));
    expect(shown()).toBe("dark");
    expect(screen.getByRole("button", { name: "Use light colours" })).toBeInTheDocument();

    delete document.documentElement.dataset.theme;
    stop();
    stop = startTheme();
    expect(shown()).toBe("dark");
  });

  it("still changes when the browser keeps nothing", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("full");
    });
    render(<ThemeToggle />);
    await userEvent.click(screen.getByRole("button", { name: "Use dark colours" }));
    expect(shown()).toBe("dark");
    vi.restoreAllMocks();
  });

  it("is set before the first paint by index.html, from the same place", () => {
    const script = /<script>([\s\S]*?)<\/script>/.exec(indexHtml)?.[1] ?? "";
    const run = () => new Function(script)() as void;
    deviceIsDark = true;
    run();
    expect(shown()).toBe("dark");
    localStorage.setItem("rcd.theme", "light");
    run();
    expect(shown()).toBe("light");
  });
});
