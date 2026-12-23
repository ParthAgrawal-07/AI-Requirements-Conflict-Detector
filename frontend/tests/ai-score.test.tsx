import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AiScore, AiScoreNote } from "../src/features/findings/AiScore";

const finding = {
  source: "AI" as const,
  category: "Duplicate" as const,
  ai_category: "Dependent" as const,
  confidence_percent: 96,
  reliability: { right: 8, findings: 16, percent: 50, low_percent: 28, high_percent: 72, dataset: "benchmark v2" },
};

describe("AiScore (US-07, ADR-43)", () => {
  it("names the number as the AI's score and puts the measured share beside it", () => {
    render(<AiScore finding={finding} />);
    expect(screen.getByText("AI score 96%")).toBeInTheDocument();
    expect(screen.getByText(/right 8 of 16 times in tests/)).toBeInTheDocument();
  });

  it("explains it for the category the AI chose, also after a reviewer changed it", () => {
    const { container } = render(<AiScoreNote finding={finding} />);
    expect(container).toHaveTextContent("In tests, 8 of 16 dependent findings were right.");
    expect(container).toHaveTextContent("expect between 28% and 72%");
  });

  it("says when a model was never measured", () => {
    const { container } = render(
      <>
        <AiScore finding={{ ...finding, reliability: null }} />
        <AiScoreNote finding={{ ...finding, reliability: null }} />
      </>,
    );
    expect(container).toHaveTextContent("has not been measured for this AI model");
    expect(container).not.toHaveTextContent("in tests");
  });

  it("gives a rule check or a person's concern no score", () => {
    const { container } = render(
      <>
        <AiScore finding={{ ...finding, source: "Rule" }} />
        <AiScoreNote finding={{ ...finding, source: "Person" }} />
      </>,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("says when a rule check found the same conflict", () => {
    const agreed = { ...finding, category: "Conflicting" as const, ai_category: null, rules_agreeing: ["Different limits for the same measure"] };
    const { container } = render(
      <>
        <AiScore finding={agreed} />
        <AiScoreNote finding={agreed} />
      </>,
    );
    expect(screen.getByText("A rule check agrees")).toBeInTheDocument();
    expect(container).toHaveTextContent("A rule check found the same conflict: different limits for the same measure.");
    expect(container).toHaveTextContent("8 of 16 conflicting findings with that agreement were right");
  });
});
