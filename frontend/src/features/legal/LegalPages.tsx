import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { BrandMark } from "../../components/BrandMark";
import { legalReady, site } from "./site";
import "./legal.css";

// DRAFT TEXTS. Every sentence about data describes what the code does today; change it together with
// the code. A lawyer or the whole team has to approve both texts before `approvedOn` is filled in.

const operator = () => site.operator || "[who runs CohereSpace]";

function Contact() {
  return site.contactEmail
    ? <a href={`mailto:${site.contactEmail}`}>{site.contactEmail}</a>
    : <>[contact address]</>;
}

function LegalPage({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="legal-page">
      <header>
        <Link to="/"><BrandMark size={30} />CohereSpace</Link>
      </header>
      <main>
        <h1>{title}</h1>
        {legalReady() ? (
          <p className="muted">Approved on {site.approvedOn}</p>
        ) : (
          <p className="banner banner-warning" role="note">
            Draft. A lawyer or the whole team still has to review this text. It is not in force.
          </p>
        )}
        {children}
      </main>
    </div>
  );
}

export function PrivacyPage() {
  return (
    <LegalPage title="Privacy">
      <p>{operator()} runs CohereSpace. Questions and requests about your data go to <Contact />.</p>

      <h2>What we store</h2>
      <ul>
        <li><strong>Your account:</strong> name, work email and a one-way hash of your password. If you use them: your two-step sign-in secret and your Groq key, both encrypted.</li>
        <li><strong>Your team’s work:</strong> uploaded documents, requirements, findings, messages, comments, change requests and baselines, and a record of who decided what and when.</li>
        <li><strong>Where you are signed in:</strong> the kind of browser and device, and when it was last used. You can see and end these on your account page.</li>
      </ul>
      <p>We use no advertising and no analytics trackers.</p>

      <h2>Where it is stored</h2>
      <p>On one server at Microsoft Azure, in the India South Central region. Connections to it are encrypted.</p>

      <h2>What goes to the AI provider</h2>
      <p>
        AI features use Groq, a company in the United States. They run only after a member adds their own
        Groq key, and only for work that member starts. Groq then gets the requirement text the feature
        works on, related requirements and the project’s description, from that member’s Groq account and
        under their agreement with Groq.
      </p>
      <ul>
        <li>Email addresses, phone, card and bank account numbers and access keys are replaced before sending, unless a project manager switches this off. Names and other words are replaced only when listed in the project settings.</li>
        <li>A project manager can switch external AI off for a project. Then nothing is sent, and rules and a similarity model on our own server do the checks.</li>
      </ul>

      <h2>Who can see it</h2>
      <p>
        Members of your workspace, as far as their role allows. Other customers cannot. The people who run
        the server can reach the data and do so only to keep the service working or to help you. If your
        project manager connects another app, it gets the alerts chosen there.
      </p>

      <h2>How long we keep it, and deleting it</h2>
      <ul>
        <li>Removing a document deletes the file. The requirements taken from it stay. A project can also delete files by itself after a number of days.</li>
        <li>
          You can delete your account on your account page. Your name, e-mail address and keys go; what you wrote in a
          team’s workspace stays there as the work of “Deleted user”. The Owner of a workspace can delete a project or
          the whole workspace, files included.
        </li>
        <li>A record of who did what stays, with internal numbers in place of names. Backups keep deleted data until they expire.</li>
        <li>You can download your specification as Word, PDF or Markdown at any time.</li>
      </ul>

      <h2>Cookies</h2>
      <p>
        One cookie keeps you signed in. Your browser also keeps settings such as dark mode, and text you
        have not sent yet. Both stay on your device.
      </p>
    </LegalPage>
  );
}

export function TermsPage() {
  return (
    <LegalPage title="Terms of service">
      <p>These terms are between you, or the organisation you act for, and {operator()}, who runs CohereSpace.</p>

      <h2>Your content stays yours</h2>
      <p>
        What you upload or write belongs to you or your organisation. We use it only to run the service for
        you. You confirm that you may share it with us and, when you use AI features, with Groq.
      </p>

      <h2>CohereSpace stays ours</h2>
      <p>
        You may use the service for your own work. You get no right to its code, design or name. You may not
        copy it, resell it, take it apart to rebuild it, or use it to build a competing product.
      </p>

      <h2>Your account</h2>
      <p>
        Keep your password and keys to yourself. Do not try to reach other customers’ data, overload the
        service or upload anything unlawful. We may close an account that does.
      </p>

      <h2>AI can be wrong</h2>
      <p>
        Findings and suggestions can be wrong or incomplete. A person decides about every requirement, and
        you remain responsible for your specification.
      </p>

      <h2>An early service</h2>
      <p>
        CohereSpace is offered as it is, without a promised availability. Keep your own copy of important
        documents. We say so in the app or by email before a change that affects you, or before we stop.
      </p>

      <h2>For the lawyer to decide</h2>
      <p>[Limit of liability. Governing law and courts. Notice period. Age limit. Price, once there is one.]</p>

      <h2>Contact</h2>
      <p><Contact /></p>
    </LegalPage>
  );
}
