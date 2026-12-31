import { Icon } from "../../components/Icon";

/** The marker of a finding the AI itself was unsure of (US-07). */
export function LowConfidence() {
  return (
    <p className="low-confidence icon-line" role="note">
      <Icon name="warning" size={14} />
      Low confidence — recommend manual review
    </p>
  );
}
