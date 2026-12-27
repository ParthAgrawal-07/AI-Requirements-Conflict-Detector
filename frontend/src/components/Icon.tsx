// Inline stroke icons for the shell and lists. Drawn here rather than pulled from an icon package so
// the kit adds no dependency; every icon is decorative and hidden from assistive technology.

export type IconName =
  | "panel"
  | "menu"
  | "help"
  | "exit"
  | "next"
  | "hash"
  | "lock"
  | "review"
  | "trace"
  | "check"
  | "home"
  | "map"
  | "list"
  | "findings"
  | "issues"
  | "changes"
  | "baselines"
  | "insights"
  | "projects"
  | "members"
  | "plus"
  | "file"
  | "search"
  | "upload"
  | "shield"
  | "settings"
  | "bell"
  | "inbox"
  | "user"
  | "at"
  | "eye"
  | "warning"
  | "clock"
  | "spark"
  | "flag"
  | "copy"
  | "info"
  | "question"
  | "gap"
  | "arrow"
  | "back"
  | "close"
  | "up"
  | "down"
  | "dot"
  | "minus"
  | "pause"
  | "bulb"
  | "scales"
  | "rule"
  | "swap"
  | "refresh"
  | "filter"
  | "download"
  | "expand"
  | "comment"
  | "link"
  | "edit"
  | "send"
  | "reply"
  | "sun"
  | "moon"
  | "undo";

const PATHS: Record<IconName, string> = {
  panel: "M3 2.5h10a1.5 1.5 0 0 1 1.5 1.5v8a1.5 1.5 0 0 1-1.5 1.5H3A1.5 1.5 0 0 1 1.5 12V4A1.5 1.5 0 0 1 3 2.5zM6 2.5v11",
  menu: "M2 3.5h12M2 8h12M2 12.5h12",
  help: "M14.5 8a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0zM6.3 6a1.8 1.8 0 1 1 2.6 1.6Q8 8.1 8 9m0 2.3v.1",
  exit: "M7 2H3a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h4M6 8h8m-3-3 3 3-3 3",
  next: "m6 3.5 4.5 4.5L6 12.5",
  hash: "M6.5 2 4 14M12 2 9.5 14M2.5 6h12m-13 4h12",
  lock: "M4 7h8a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1zM5 7V5a3 3 0 0 1 6 0v2M8 10v1",
  review: "M14 8a6 6 0 1 1-12 0 6 6 0 1 1 12 0zM5.4 8l1.8 1.9L11 6",
  trace: "M2 2h4v4H2zM10 10h4v4h-4zM4 6v4q0 2 2 2h4M6 4h4q2 0 2 2v4",
  check: "m3 8 3.2 3.1L13 4.5",
  home: "M3 7.5 8 3.5l5 4V13H9.5V9.5h-3V13H3z",
  map: "M2.5 4.5 6 3l4 1.5 3.5-1.5v8.5L10 13 6 11.5 2.5 13zM6 3v8.5M10 4.5V13",
  list: "M6 4.5h7.5M6 8h7.5M6 11.5h7.5M2.5 4.5h1M2.5 8h1M2.5 11.5h1",
  findings: "M4.5 6a2 2 0 1 0 0-.01M11.5 12a2 2 0 1 0 0-.01M6 7.3l4 3.4",
  issues: "M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 5.2v3.3M8 10.7v.1",
  changes: "M4.5 2.5v11M4.5 13.5a1.5 1.5 0 1 0 0-.01M11.5 4.5a1.5 1.5 0 1 0 0-.01M11.5 6v2.5a2 2 0 0 1-2 2h-5",
  baselines: "M8 2.5 13.5 5.5 8 8.5 2.5 5.5zM2.5 8.5 8 11.5l5.5-3M2.5 11 8 14l5.5-3",
  insights: "M2.5 13.5h11M4.5 11V8M8 11V4.5M11.5 11V6.5",
  projects: "M2.5 4.5a1 1 0 0 1 1-1h3l1.5 1.5h4.5a1 1 0 0 1 1 1v6.5a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1z",
  members: "M6 7.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM1.5 13.5c.5-2.4 2.2-3.8 4.5-3.8s4 1.4 4.5 3.8M10.5 3a2.3 2.3 0 0 1 0 4.4M12 9.9c1.3.5 2.2 1.7 2.5 3.6",
  plus: "M8 3v10M3 8h10",
  file: "M4 2.5h5L12.5 6v7.5H4zM9 2.5V6h3.5M6 9h4.5M6 11.5h3",
  search: "M7 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM13.5 13.5 10.6 10.6",
  upload: "M8 10.5V3M5 6l3-3 3 3M3 10.5v2a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-2",
  shield: "M8 2 13 4v4c0 3-2.2 5.1-5 6-2.8-.9-5-3-5-6V4zM5.8 8l1.6 1.6L10.4 6.6",
  inbox: "M2.5 9 4.2 3.5h7.6L13.5 9v3.5a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1zM2.5 9h3l1 1.5h3l1-1.5h3",
  user: "M8 7.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM3 13.5c.6-2.6 2.6-4 5-4s4.4 1.4 5 4",
  at: "M10.5 8a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM10.5 8v1.3a1.7 1.7 0 0 0 3.4 0V8a5.9 5.9 0 1 0-2.4 4.8",
  eye: "M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8zM8 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  warning: "M8 2.6 14.2 13H1.8zM8 6.7v2.8M8 11.2v.1",
  clock: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2zM8 5v3.2l2.2 1.4",
  spark: "M8 2l1.5 4.5L14 8l-4.5 1.5L8 14l-1.5-4.5L2 8l4.5-1.5z",
  flag: "M4 14V2.5M4 3h7.5L10 5.8l1.5 2.7H4",
  copy: "M6 6h7v7H6zM10 6V3H3v7h3",
  info: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2zM8 7.3v3.5M8 5.1v.1",
  question: "M5.6 5.6a2.4 2.4 0 1 1 3.5 2.2Q8 8.4 8 9.8M8 12.4v.1",
  gap: "M3 5.5V3h2.5M10.5 3H13v2.5M13 10.5V13h-2.5M5.5 13H3v-2.5",
  arrow: "M2.5 8h10M9 4.5 12.5 8 9 11.5",
  back: "M13.5 8h-10M7 4.5 3.5 8 7 11.5",
  close: "m4 4 8 8M12 4l-8 8",
  up: "M8 13V3M4 7l4-4 4 4",
  down: "M8 3v10M4 9l4 4 4-4",
  dot: "M8 5.7a2.3 2.3 0 1 0 0 4.6 2.3 2.3 0 0 0 0-4.6z",
  minus: "M3.5 8h9",
  pause: "M5.5 3.5v9M10.5 3.5v9",
  bulb: "M6 11.5h4M6.5 14h3M5.2 9.3a4 4 0 1 1 5.6 0Q10 10.2 10 11.5H6q0-1.3-.8-2.2z",
  scales: "M8 2.5v11M5 13.5h6M3 5h10M3 5 1.5 9.2a1.6 1.6 0 0 0 3 0zM13 5l-1.5 4.2a1.6 1.6 0 0 0 3 0z",
  rule: "M3 2.5h10v11H3zM5.5 5.5h5M5.5 8h5M5.5 10.5h3",
  swap: "M3 5.5h9M9.5 3 12 5.5 9.5 8M13 10.5H4M6.5 8 4 10.5 6.5 13",
  refresh: "M13 8a5 5 0 1 1-1.5-3.6M13 2.5v2.8h-2.8",
  filter: "M2.5 4h11M4.5 8h7M6.5 12h3",
  download: "M8 3v7.5M5 7.5l3 3 3-3M3 10.5v2a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-2",
  expand: "M9.5 2.5h4v4M6.5 13.5h-4v-4M13.5 2.5l-4 4M2.5 13.5l4-4",
  comment: "M2.5 3.5h11V11H8l-3 2.5V11H2.5z",
  link: "M6.3 9.7l3.4-3.4M7 4.6l1-1a2.8 2.8 0 0 1 4 4l-1 1M9 11.4l-1 1a2.8 2.8 0 0 1-4-4l1-1",
  edit: "M3 13l.7-3 6.8-6.8a1.2 1.2 0 0 1 1.7 0l.6.6a1.2 1.2 0 0 1 0 1.7L6 12.3z",
  send: "M14 2 7.2 8.8M14 2 9.6 14 7.2 8.8 2 6.4z",
  reply: "M6 4 2.5 7.5 6 11M2.5 7.5H9a4.5 4.5 0 0 1 4.5 4.5v1",
  sun: "M8 5.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6zM8 1.5v1.3M8 13.2v1.3M1.5 8h1.3M13.2 8h1.3M3.4 3.4l.9.9M11.7 11.7l.9.9M3.4 12.6l.9-.9M11.7 4.3l.9-.9",
  moon: "M13.2 9.6A5.6 5.6 0 0 1 6.4 2.8a5.6 5.6 0 1 0 6.8 6.8z",
  undo: "M5.5 3 2.5 6l3 3M2.5 6H10a3.5 3.5 0 0 1 0 7H6",
  bell: "M4 11V7a4 4 0 1 1 8 0v4l1.2 1.5H2.8zM6.5 14h3",
  settings: "M8 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM8 1.8v1.7M8 12.5v1.7M1.8 8h1.7M12.5 8h1.7M3.6 3.6l1.2 1.2M11.2 11.2l1.2 1.2M3.6 12.4l1.2-1.2M11.2 4.8l1.2-1.2",
};

export interface IconProps {
  name: IconName;
  size?: number;
}

export function Icon({ name, size = 16 }: IconProps) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
