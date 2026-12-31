import { Button } from "../../components/Button";
import { startTour } from "./Tour";
import { Link } from "react-router-dom";
import { Badge } from "../../components/Badge";
import { LegalLinks } from "../legal/LegalLinks";

interface Topic {
  id: string;
  title: string;
  body: React.ReactNode;
}

const TOPICS: Topic[] = [
  {
    id: "start",
    title: "Getting started",
    body: (
      <>
        <p>
          CohereSpace reads a Software Requirements Specification (SRS), pulls out every requirement, and checks the pairs for
          conflicts, duplicates, ambiguity, gaps and dependencies. Nothing is changed or deleted without a person
          deciding it.
        </p>
        <ol>
          <li>Open a project and choose <strong>Upload SRS</strong> (PDF or Word).</li>
          <li>Review the <strong>Findings</strong> the analysis reports; confirm or dismiss each. <strong>Review one by one</strong> takes you through the undecided ones.</li>
          <li>Fix real problems with a <strong>change request</strong>; reviewers approve it; it is merged.</li>
          <li>Freeze a <strong>baseline</strong> and publish the updated <strong>SRS</strong> under Baselines.</li>
        </ol>
        <p>
          Press <kbd>Ctrl</kbd>+<kbd>K</kbd> (<kbd>⌘</kbd>+<kbd>K</kbd> on a Mac) anywhere to go to a page, or to a requirement by its
          ID or its words.
        </p>
      </>
    ),
  },
  {
    id: "issue-vs-concern",
    title: "Issue or concern?",
    body: (
      <>
        <p>
          <strong>Issue</strong> — a thread to discuss and track one problem: who is on it, what was decided, when it
          closed. Conflicts between owners open one by themselves. You can open one for anything.
        </p>
        <p>
          <strong>Concern</strong> — you noticed a problem between requirements that the analysis did not report. It is
          recorded as a finding under your name (a Person badge) <em>and</em> opens an issue for the owners.
        </p>
        <p className="muted">
          Rule of thumb: “let’s talk about this” is an issue; “this is wrong, the tool missed it” is a concern.{" "}
          <strong>New issue</strong> asks which of the two it is.
        </p>
      </>
    ),
  },
  {
    id: "changes",
    title: "Change requests and reviews",
    body: (
      <>
        <p>
          A change request proposes new wording for one requirement, like a pull request. Start it from the{" "}
          <strong>Change requests</strong> tab with <strong>New change request</strong>, or from a requirement on the
          map or an issue.
        </p>
        <p>
          Reviewers are asked automatically (the owner, people whose requirements conflict, compliance for protected
          ones). When your review is needed, the request stands first in the list, under <strong>Waiting for your review</strong>, and
          in your inbox. Approve, request changes, or comment.
        </p>
        <p>
          The list is ordered by who has to act next: you, whoever merges the approved ones, or someone else.
        </p>
      </>
    ),
  },
  {
    id: "map",
    title: "Reading the map",
    body: (
      <>
        <p>
          Every card is one requirement: its ID, its state and what it says. Lines join the ones that are related, and
          the words on a line say how: conflicts with, may duplicate, depends on. Click a card for its details.
        </p>
        <ul>
          <li>A <strong className="text-conflict">red</strong> card has a conflict that nobody has settled yet. A dashed border means it is not approved yet.</li>
          <li>The key above the map counts each kind of line. Press one to hide or show it.</li>
          <li><strong>See one requirement and what it is related to</strong> leaves out everything else.</li>
          <li>Drag a card to move it. <strong>Tidy up</strong> lines all cards up again. Both change the map for everyone.</li>
        </ul>
      </>
    ),
  },
  {
    id: "permissions",
    title: "Roles and permissions",
    body: (
      <>
        <p>
          Everyone has a role (Owner, Admin, Project Manager, Developer, …). Owners and admins can fine-tune one person:
          Members → <strong>Permissions</strong> shows the role’s defaults and lets you give or take away single
          permissions. Changes are tagged <Badge tone="approved" icon="plus">Given</Badge>{" "}
          <Badge tone="conflict" icon="minus">Taken away</Badge>, audited, and apply on that person’s next request.
        </p>
        <p className="muted">You cannot change your own permissions, and Owner rights come only with the Owner role.</p>
      </>
    ),
  },
  {
    id: "srs",
    title: "Uploading and removing an SRS",
    body: (
      <>
        <p>
          Upload as <strong>Proposals</strong> (requirements start Proposed) or as a <strong>Baseline</strong> (already
          agreed). When a newer SRS replaces an old one, use <strong>Remove</strong> beside the old file on the project
          home. The file is deleted from the list; its requirements, findings and baselines stay, and the removal is
          audited.
        </p>
      </>
    ),
  },
  {
    id: "baselines",
    title: "Baselines and comparing",
    body: (
      <p>
        A baseline freezes the approved requirements at a moment. Under Baselines pick <strong>From</strong> and{" "}
        <strong>To</strong> (or use the buttons in the table) to see what was added, changed and removed. The two newest
        are compared when you arrive.
      </p>
    ),
  },
  {
    id: "inbox",
    title: "Inbox and notifications",
    body: (
      <p>
        The bell counts what is waiting for you. The Inbox groups it by reason; reviews waiting on you sit at the top,
        marked in orange. “Mark done” clears one; “Mark all read” clears the bell. Opening the inbox keeps you in your project.
      </p>
    ),
  },
];

/** Help and documentation: a short guide to the screens and the words CohereSpace uses. */
export function HelpPage() {
  return (
    <div className="page help-page">
      <header className="page-header">
        <h1>Help &amp; documentation</h1>
        <Button onClick={startTour}>Take the tour</Button>
      </header>
      <div className="help-layout">
        <nav aria-label="Help topics" className="help-toc">
          {TOPICS.map((topic) => (
            <a key={topic.id} href={`#${topic.id}`}>
              {topic.title}
            </a>
          ))}
          {import.meta.env.DEV && <Link to="/kit" className="muted small">Design kit</Link>}
        </nav>
        <div>
          {TOPICS.map((topic) => (
            <section key={topic.id} id={topic.id} aria-labelledby={`${topic.id}-h`} className="help-topic">
              <h2 id={`${topic.id}-h`}>{topic.title}</h2>
              {topic.body}
            </section>
          ))}
        </div>
      </div>
      <footer className="button-row muted small"><LegalLinks /></footer>
    </div>
  );
}
