import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BarChart, ShareBar } from "../src/components/Charts";
import { FilterFold } from "../src/components/FilterFold";
import { Loading } from "../src/components/Loading";
import { Mark } from "../src/components/Mark";
import { Tie } from "../src/features/findings/Tie";
import type { Finding, FindingRequirement } from "../src/features/findings/api";

const requirement = (id: string, label: string | null, body: string) =>
  ({ id, label, body, is_protected: false }) as FindingRequirement;

const finding = (requirements: FindingRequirement[], category: Finding["category"] = "Conflicting") => ({
  category,
  requirements,
  evidence_spans: [{ requirement_id: "r14", start: 31, end: 41, source: "ai" }] as unknown as Finding["evidence_spans"],
});

const PAIR = [
  requirement("r14", "REQ-014", "A signed-in session stays open 30 minutes."),
  requirement("r31", "REQ-031", "The app signs the user out after 5 minutes."),
];

describe("Tie", () => {
  it("puts two requirements side by side, with the clashing words marked and the tie left to the eye", () => {
    const { container } = render(<Tie finding={finding(PAIR)} />);
    expect(screen.getByText("REQ-014")).toBeInTheDocument();
    expect(screen.getByText("REQ-031")).toBeInTheDocument();
    expect(container.querySelector("mark")).toHaveTextContent("30 minutes");
    // The category is said in words beside it; the mark on the line is decoration.
    expect(container.querySelector(".tie-mark")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector(".tie")).toHaveAttribute("data-category", "Conflicting");
  });

  it("has nothing to tie on one requirement, and gives headings where asked", () => {
    const { container } = render(
      <Tie finding={finding([requirement("r9", null, "Be fast.")], "Ambiguous")} headings under={() => <p>Page 3</p>} />,
    );
    expect(container.querySelector(".tie-mark")).toBeNull();
    expect(screen.getByRole("heading", { name: "Unnumbered" })).toBeInTheDocument();
    expect(screen.getByText("Page 3")).toBeInTheDocument();
  });
});

describe("Mark", () => {
  it("says its state in words, and stays quiet where the line already says it", () => {
    const { container } = render(
      <ul>
        <li><Mark state="no" />Sign-off</li>
        <li><Mark state="ok" words="" />Every requirement appears once</li>
      </ul>,
    );
    const [first, second] = within(container).getAllByRole("listitem");
    expect(first).toHaveTextContent(/^Not met: Sign-off$/);
    expect(second).toHaveTextContent(/^Every requirement appears once$/);
  });
});

describe("Loading", () => {
  it("draws the coming rows and tells screen readers what is loading", () => {
    const { container } = render(<Loading label="Loading findings…" lines={3} />);
    expect(screen.getByText("Loading findings…")).toBeInTheDocument();
    expect(container.querySelectorAll(".skeleton span")).toHaveLength(3);
  });
});

describe("Charts", () => {
  it("draws no bar for zero and prints every value", () => {
    const { container } = render(
      <BarChart data={[{ key: "a", label: "High", value: 4 }, { key: "b", label: "Low", value: 0 }]} />,
    );
    expect(container.querySelectorAll(".bar-fill")).toHaveLength(1);
    expect(screen.getByText("Low").closest("li")).toHaveTextContent("0");
  });

  it("names every part of a share bar in words, with its count and share", () => {
    render(
      <ShareBar
        title="Findings by review"
        data={[
          { key: "o", label: "Open", value: 3, tone: "var(--mark-conflict)" },
          { key: "d", label: "Dismissed", value: 1, tone: "var(--mark-quiet)" },
        ]}
      />,
    );
    expect(screen.getByRole("img", { name: "Findings by review: Open 3, Dismissed 1" })).toBeInTheDocument();
    expect(screen.getByText("Open").closest("li")).toHaveTextContent(/3.*75%/);
  });
});

describe("FilterFold", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("stays open on a wide screen", () => {
    vi.stubGlobal("innerWidth", 1280);
    render(<FilterFold active={0}><label>Severity<select /></label></FilterFold>);
    expect(screen.getByRole("group")).toHaveAttribute("open");
  });

  it("folds on a phone, says how many filters are on, and opens", async () => {
    vi.stubGlobal("innerWidth", 390);
    render(<FilterFold active={2}><label>Severity<select /></label></FilterFold>);
    const fold = screen.getByRole("group");
    expect(fold).not.toHaveAttribute("open");
    expect(fold).toHaveTextContent("2 on");
    await userEvent.setup().click(screen.getByText("Filters"));
    expect(fold).toHaveAttribute("open");
  });
});
