import { Badge, type BadgeTone } from "../../components/Badge";
import { CATEGORY_ICONS, type FindingCategory } from "./api";

const TONE: Record<FindingCategory, BadgeTone> = {
  Conflicting: "conflict",
  Duplicate: "duplicate",
  Ambiguous: "proposed",
  Incomplete: "proposed",
  Dependent: "neutral",
};

/** What kind of problem it is: the same word, icon and colour on every screen. */
export function CategoryBadge({ category }: { category: FindingCategory }) {
  return (
    <Badge tone={TONE[category]} icon={CATEGORY_ICONS[category]}>
      {category}
    </Badge>
  );
}
