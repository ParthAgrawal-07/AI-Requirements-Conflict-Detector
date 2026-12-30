import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { BrandMark } from "../../components/BrandMark";
import { Icon } from "../../components/Icon";
import { useOpenSignup } from "../auth/AuthLayout";
import { LegalLinks } from "../legal/LegalLinks";
import { ReviewDemo } from "./ReviewDemo";
import { SymbolIcon } from "./SymbolIcon";
import "./landing.css";

const sections = [
  ["demo", "Product"],
  ["workflow", "How it works"],
  ["teams", "For teams"],
  ["faq", "FAQ"],
];

function Wordmark() {
  return <a className="home-logo" href="#top"><BrandMark size={34} />CohereSpace</a>;
}

function Header({ signup }: { signup: string }) {
  const [expanded, setExpanded] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  return (
    <header className="home-header"
      onKeyDown={(event) => {
        if (expanded && event.key === "Escape") {
          setExpanded(false);
          toggle.current?.focus();
        }
      }}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setExpanded(false);
      }}>
      <div className="home-wrap">
        <Wordmark />
        <button ref={toggle} className="home-toggle" aria-label="Menu" aria-expanded={expanded}
          aria-controls="home-menu" onClick={() => setExpanded(!expanded)}>
          <SymbolIcon name={expanded ? "close" : "menu"} size={24} />
        </button>
        <nav id="home-menu" aria-label="Product navigation" data-expanded={expanded}>
          {sections.map(([id, label]) => (
            <a href={`#${id}`} key={id} onClick={() => setExpanded(false)}>{label}</a>
          ))}
          <Link className="home-mobile-signup" to={signup}>
            {signup === "/register" ? "Create account" : "Join with a code"}
          </Link>
        </nav>
        <div className="home-account">
          <Link to="/login">Sign in</Link>
          <Link className="home-cta" to={signup}>Get started <SymbolIcon name="arrow" /></Link>
        </div>
      </div>
    </header>
  );
}

const steps = [
  ["upload", "Bring in your specs", "Upload a PDF or Word document, or write requirements together with guided templates and live wording tips."],
  ["findings", "Spot problems early", "Check each proposal against existing requirements. See the reason, severity and confidence behind each finding."],
  ["changes", "Review the change", "Assign an issue to the owners. Compare the wording side by side and review the impact before approving a fix."],
  ["baselines", "Publish the decision", "Save an approved version your team can compare later. Export the specification as PDF, DOCX or Markdown."],
] as const;

function Workflow() {
  return (
    <section className="home-workflow home-content" id="workflow">
      <h2>From first draft to <em>sign-off.</em></h2>
      <ol>
        {steps.map(([icon, title, description]) => (
          <li key={icon}>
            <span><Icon name={icon} size={28} /></span>
            <h3>{title}</h3>
            <p>{description}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Teams() {
  return (
    <section className="home-teams" id="teams">
      <div className="home-content">
        <div>
          <h2>One change affects <em>more than one team.</em></h2>
          <h3>Product managers</h3>
          <p>See which teams a new request affects, assign the decision and track who still needs to approve it.</p>
          <h3>Business analysts</h3>
          <p>Turn vague language into testable requirements. Ask owners for missing details and keep the discussion with the spec.</p>
          <h3>Engineering teams</h3>
          <p>Trace dependencies on a live map before you change a rule. Check earlier versions to see why the team agreed on it.</p>
        </div>
        <figure className="home-impact">
          <figcaption><Icon name="map" size={22} /> Change impact</figcaption>
          <div className="home-source"><Icon name="changes" size={22} />Shorten session timeout</div>
          <ul>
            <li><Icon name="shield" size={22} />Reauthentication policy <span>Security</span></li>
            <li><Icon name="bell" size={22} />Inactivity warning <span>Product</span></li>
            <li><Icon name="file" size={22} />Save draft before logout <span>Engineering</span></li>
          </ul>
          <p>Example dependencies in Atlas Banking</p>
        </figure>
      </div>
    </section>
  );
}

function Questions({ openSignup }: { openSignup: boolean | undefined }) {
  const questions = [
    ["What can CohereSpace find?", "It checks for conflicting rules, duplicates, ambiguous language, missing details and dependencies. Try the five examples above to see how each one looks in a review."],
    ["Can we use our existing specifications?", "Yes. Upload a PDF or DOCX specification and review the extracted requirements with their original IDs. Start with proposals or import an agreed set as your baseline."],
    ["Does AI decide which requirement wins?", "Your reviewers decide. AI can flag a problem, ask a clarification question or suggest wording. Your team can edit or reject the suggestion and review the change before it takes effect."],
    ["How do we control who can approve changes?", "Set roles and permissions for your project. You can define decision rules and require compliance sign-off for protected requirements."],
    ["How do I start with my team?", openSignup
      ? "Create an account with your work email and verify your address to start a workspace. If your team already has one, ask your project manager for a join code."
      : "Ask your project manager for a join code. Use it to create an account and request access to your team’s workspace. You can try the example above without an account."],
  ];
  return (
    <section className="home-faq home-content" id="faq">
      <h2>Frequently asked <em>questions.</em></h2>
      <div>
        {questions.map(([question, answer]) => (
          <details key={question}>
            <summary>{question}<Icon name="plus" size={22} /></summary>
            <p>{answer}</p>
          </details>
        ))}
      </div>
    </section>
  );
}

export default function LandingPage() {
  const openSignup = useOpenSignup();
  const signup = openSignup ? "/register" : "/signup";
  useEffect(() => {
    const previous = document.title;
    document.title = "CohereSpace | AI requirements analysis for software teams";
    // A shared fragment URL can load before the public page chunk arrives.
    if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    return () => { document.title = previous; };
  }, []);

  return (
    <div className="landing" id="top">
      <a className="home-skip" href="#main">Skip to content</a>
      <Header signup={signup} />
      <main id="main">
        <div className="home-hero">
          <div className="home-intro">
            <h1>Catch requirement conflicts <em>before you build.</em></h1>
            <p>CohereSpace uses AI to find contradictions, duplicates and gaps in your requirements so your team can resolve them together.</p>
            <div className="home-links">
              <a className="home-cta" href="#demo"><SymbolIcon name="play" size={21} />Try interactive demo</a>
              <a className="home-cta home-secondary" href="#workflow">How it works<SymbolIcon name="down" /></a>
            </div>
          </div>
          <ReviewDemo signup={signup} />
        </div>
        <Workflow />
        <Teams />
        <Questions openSignup={openSignup} />
        <section className="home-closing">
          <h2>Ready to review <em>your specs?</em></h2>
          <Link className="home-cta" to={signup}>
            {openSignup ? "Create account" : "Join with a code"} <SymbolIcon name="arrow" />
          </Link>
          {openSignup && <Link className="home-join" to="/signup">Have a join code?</Link>}
        </section>
      </main>
      <footer className="home-wrap">
        <Wordmark />
        <a href="#demo">Interactive demo</a>
        <a href="#faq">FAQ</a>
        <LegalLinks />
        <Link to="/login">Sign in</Link>
      </footer>
    </div>
  );
}
