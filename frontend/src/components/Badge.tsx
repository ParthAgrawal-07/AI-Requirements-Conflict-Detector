import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

// Every badge says its state in words; the icon and the colour only repeat it (design rule, NFR-29).
export type BadgeTone = "approved" | "proposed" | "conflict" | "duplicate" | "neutral" | "ai" | "info";

const ICONS: Record<BadgeTone, IconName | null> = {
  approved: "check",
  proposed: "clock",
  conflict: "warning",
  duplicate: "copy",
  neutral: null,
  ai: "spark",
  info: "info",
};

export interface BadgeProps {
  tone?: BadgeTone;
  children: ReactNode;
  /** Another icon than the tone's own (e.g. "flag" for protected); null for none. */
  icon?: IconName | null;
  title?: string;
}

export function Badge({ tone = "neutral", children, icon = ICONS[tone], title }: BadgeProps) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {icon && <Icon name={icon} size={13} />}
      {children}
    </span>
  );
}
