import { useState } from "react";
import { Link } from "react-router-dom";
import { BrandMark } from "../../components/BrandMark";
import { Icon } from "../../components/Icon";
import { SymbolIcon } from "./SymbolIcon";
import "./review-demo.css";

// Illustrative findings (US-05). Keep the example independent of customer data and AI services.
const examples = [
  {
    key: "conflict", label: "Conflicts", title: "Session timeout conflict", severity: "High",
    original: <>Keep the session active for <mark>30 minutes</mark> after the last user action.</>,
    proposal: <>Sign the user out after <mark>5 minutes</mark> of inactivity.</>,
    reason: "Both rules apply to the same session. After five minutes, one keeps the user signed in and the other signs them out.",
    change: "Sign the user out after 30 minutes of inactivity, matching the approved timeout.",
  },
  {
    key: "duplicate", label: "Duplicates", title: "Two alerts for one payment", severity: "Low",
    original: <>Email a <mark>payment receipt</mark> after each successful transfer.</>,
    proposal: <>Send an <mark>email confirmation</mark> for every completed transfer.</>,
    reason: "Both rules ask for an email after the same event. Implementing each separately could send customers two messages.",
    change: "Keep one rule. Send a single receipt by email when a transfer succeeds.",
  },
  {
    key: "ambiguous", label: "Ambiguity", title: "Unclear response time", severity: "Medium",
    original: <>Show the transfer status <mark>within 2 seconds</mark> of submission.</>,
    proposal: <>Display the transfer status <mark>quickly</mark> after submission.</>,
    reason: "“Quickly” gives testers no pass or fail threshold. The approved requirement already defines one.",
    change: "Use the two-second limit in the proposal so the team can test it.",
  },
  {
    key: "incomplete", label: "Gaps", title: "Missing failure case", severity: "High",
    original: <>Notify the sender when a transfer <mark>succeeds or fails</mark>.</>,
    proposal: <>Show a receipt when a transfer <mark>succeeds</mark>.</>,
    reason: "The proposed flow covers successful transfers only. What should a sender see if the transfer fails?",
    change: "If a transfer fails, show a failure message and tell the sender how to retry.",
  },
  {
    key: "dependent", label: "Dependencies", title: "Verification before transfer", severity: "Medium",
    original: <>Set the account status to <mark>verified</mark> after the identity check passes.</>,
    proposal: <>Allow transfers only from <mark>verified accounts</mark>.</>,
    reason: "Transfers depend on the identity check. Changing how an account becomes verified could block payments.",
    change: "Link the transfer rule to the identity check and ask both owners to review changes together.",
  },
] as const;

export function ReviewDemo({ signup }: { signup: string }) {
  const [selected, setSelected] = useState(0);
  const [reviewing, setReviewing] = useState(false);
  const item = examples[selected];

  return (
    <section className="review-demo" id="demo" aria-label="Interactive demo" tabIndex={-1}>
      <div className="demo-window">
        <div className="demo-bar">
          <span className="demo-wordmark"><BrandMark size={24} />CohereSpace</span>
          <span className="demo-project"><Icon name="projects" size={19} /> Atlas Banking
            <SymbolIcon name="next" size={14} /> <strong>Findings</strong>
          </span>
          <span className="demo-status">Interactive demo</span>
        </div>
        <div className="demo-layout">
          <div className="demo-filters" role="group" aria-label="Finding type">
            <strong>Findings</strong>
            {examples.map((example, index) => (
              <button key={example.key} aria-pressed={selected === index}
                onClick={() => { setSelected(index); setReviewing(false); }}>
                <span className={`demo-${example.key}`}><SymbolIcon name={example.key} /></span>
                {example.label}
              </button>
            ))}
          </div>
          <div className="demo-panel" data-finding={item.key}>
            <div aria-live="polite" aria-atomic="true">
              <div className="demo-heading">
                <h2>{item.title}</h2>
                <span data-severity={item.severity}>{item.severity} severity</span>
              </div>
              <div className="demo-pair" key={item.key}>
                <article>
                  <h3><Icon name="file" size={18} /> REQ-0{14 + selected} <span>Approved</span></h3>
                  <p>{item.original}</p>
                </article>
                <span className="demo-link"><SymbolIcon name={item.key} size={20} /></span>
                <article>
                  <h3><Icon name="file" size={18} /> REQ-0{31 + selected} <span>Proposed</span></h3>
                  <p>{item.proposal}</p>
                </article>
              </div>
              <div className="demo-analysis">
                <h3><SymbolIcon name={reviewing ? "check" : "sparkle"} />
                  {reviewing ? "Suggested change for your team to review" : "AI analysis"}
                </h3>
                <p>{reviewing ? item.change : item.reason}</p>
              </div>
            </div>
            <div className="demo-actions">
              <button type="button" onClick={() => setReviewing(!reviewing)}>
                {reviewing ? "Back to analysis" : "See suggested fix"}
                <SymbolIcon name="arrow" size={16} />
              </button>
              {reviewing && (
                <Link className="home-cta" to={signup}>
                  {signup === "/register" ? "Create account" : "Join with a code"}
                  <SymbolIcon name="arrow" />
                </Link>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
