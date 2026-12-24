import { useCallback, useState } from "react";

/** The columns a member can hide. ID and statement always show: a row means nothing without them. */
export const COLUMNS = [
  { id: "state", label: "State" },
  { id: "owner", label: "Owner" },
  { id: "origin", label: "Origin" },
  { id: "group", label: "Group" },
  { id: "section", label: "Section" },
] as const;
export type ColumnId = (typeof COLUMNS)[number]["id"];

export const PAGE_SIZES = [25, 50, 100, 200] as const; // 200 is the API's largest page
export const MAX_VIEWS = 20;

export interface Layout {
  columns: ColumnId[];
  pageSize: number;
}
export interface SavedView extends Layout {
  name: string;
  query: string; // the filters, as the page's own address has them
}
interface Stored {
  layout: Layout;
  views: SavedView[];
}

const DEFAULT: Layout = { columns: ["state", "owner", "origin", "group"], pageSize: 50 };
const storeKey = (userId: string, projectId: string) => `rcd.requirement-views.${userId}.${projectId}`;

// What storage holds may be from an older release or edited by hand: keep only what is still valid.
function cleanLayout(raw: Partial<Layout> | undefined): Layout {
  const chosen = Array.isArray(raw?.columns) ? raw.columns : DEFAULT.columns;
  return {
    columns: COLUMNS.map((column) => column.id).filter((id) => chosen.includes(id)),
    pageSize: PAGE_SIZES.find((size) => size === raw?.pageSize) ?? DEFAULT.pageSize,
  };
}

function read(key: string): Stored {
  try {
    const raw = JSON.parse(localStorage.getItem(key) ?? "{}") as Partial<Stored>;
    const views = Array.isArray(raw.views) ? raw.views : [];
    return {
      layout: cleanLayout(raw.layout),
      views: views
        .filter((view) => typeof view?.name === "string" && typeof view.query === "string")
        .slice(0, MAX_VIEWS)
        .map((view) => ({ name: view.name, query: view.query, ...cleanLayout(view) })),
    };
  } catch {
    return { layout: DEFAULT, views: [] };
  }
}

/** Columns, rows per page and named views of one member in one project, kept in this browser. */
export function useRequirementViews(userId: string, projectId: string) {
  const key = storeKey(userId, projectId);
  const [state, setState] = useState(() => ({ key, stored: read(key) }));
  // Another project or account (the page stays mounted) starts from its own choices.
  const stored = state.key === key ? state.stored : read(key);
  if (state.key !== key) setState({ key, stored });

  const write = useCallback(
    (next: Stored) => {
      setState({ key, stored: next });
      try {
        localStorage.setItem(key, JSON.stringify(next));
      } catch {
        // Storage is full or blocked: the choice holds until the page closes.
      }
    },
    [key],
  );

  return {
    ...stored,
    setLayout: (layout: Layout) => write({ ...stored, layout: cleanLayout(layout) }),
    /** Saving under a name that exists replaces that view. */
    save: (name: string, query: string) =>
      write({
        ...stored,
        views: [...stored.views.filter((view) => view.name !== name), { name, query, ...stored.layout }].sort(
          (a, b) => a.name.localeCompare(b.name),
        ),
      }),
    remove: (name: string) =>
      write({ ...stored, views: stored.views.filter((view) => view.name !== name) }),
  };
}
