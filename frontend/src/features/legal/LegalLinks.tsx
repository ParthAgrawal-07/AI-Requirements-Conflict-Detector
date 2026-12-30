import { Link } from "react-router-dom";
import { legalReady, site } from "./site";

/** Privacy, terms and contact, for the foot of the public pages. Nothing until they are approved. */
export function LegalLinks() {
  if (!legalReady()) return null;
  return (
    <>
      <Link to="/privacy">Privacy</Link>
      <Link to="/terms">Terms</Link>
      <a href={`mailto:${site.contactEmail}`}>Contact</a>
    </>
  );
}

/** Under a form that creates an account. */
export function LegalConsent() {
  if (!legalReady()) return null;
  return (
    <p className="muted auth-footnote">
      Creating an account means you accept the <Link to="/terms">terms</Link>. The{" "}
      <Link to="/privacy">privacy page</Link> says what happens to your data.
    </p>
  );
}
