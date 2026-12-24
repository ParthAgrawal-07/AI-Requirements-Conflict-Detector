import { useState, type ReactNode } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import type { Page, RequirementRead } from "../../api/types";
import { SearchPicker, type SearchOption } from "../../components/SearchPicker";
import { useDebounced } from "../../hooks/useDebounced";
import { statement } from "./statement";
import { useRequirement } from "../map/api";

const PAGE = 20;
const SEARCH_DEBOUNCE_MS = 250;

export function requirementLabel(requirement: { source_req_id: string | null; body: string }, length = 60): string {
  const { source_req_id: id } = requirement;
  const body = statement(requirement);
  return `${id ?? "Unnumbered"} — ${body.length > length ? `${body.slice(0, length - 1)}…` : body}`;
}

/** GET /projects/{p}/requirements?sort=match, a page at a time. The key starts with
 *  ["requirements", projectId], so a finished extraction refreshes it; a search that is no longer
 *  wanted is cancelled (its signal aborts the request). */
export function useRequirementSearch(projectId: string, typed: string, enabled = true) {
  const q = useDebounced(typed.trim(), SEARCH_DEBOUNCE_MS);
  const settled = q === typed.trim();
  const search = useInfiniteQuery({
    queryKey: ["requirements", projectId, "search", q],
    initialPageParam: 0,
    enabled: enabled && settled, // never for the words of a moment ago
    queryFn: ({ pageParam, signal }) =>
      apiFetch<Page<RequirementRead>>(`/projects/${projectId}/requirements`, {
        query: { q, sort: "match", limit: PAGE, offset: pageParam },
        signal,
      }),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((count, page) => count + page.items.length, 0);
      return last.items.length > 0 && loaded < last.total ? loaded : undefined;
    },
  });
  const pages = search.data?.pages ?? [];
  const rows = pages.flatMap((page) => page.items);
  const labels = rows.map((row) => requirementLabel(row));
  const counts = new Map<string, number>();
  for (const label of labels) counts.set(label, (counts.get(label) ?? 0) + 1);
  return {
    // Different uploads can repeat a printed ID and even the entire statement.
    // Keep every match selectable, including from Ctrl+K and the map.
    options: rows.map((row, i) => {
      const label = labels[i];
      const context = row.section_heading || row.owner_name;
      const suffix = [context, row.requirement_id.slice(0, 8)].filter(Boolean).join(" · ");
      return { id: row.requirement_id, label: counts.get(label) === 1 ? label : `${label} · ${suffix}` };
    }),
    total: pages[0]?.total ?? 0,
    loading: search.isFetching || !settled,
    /** The options answer what is typed now, not what was typed a moment ago. */
    settled,
    failed: search.isError,
    more: search.hasNextPage ? () => void search.fetchNextPage() : undefined,
  };
}

export interface RequirementPickerProps {
  projectId: string;
  label: ReactNode;
  value: string;
  onChange: (requirementId: string) => void;
  /** Requirements that cannot be chosen here, e.g. the other one of a pair. */
  exclude?: readonly string[];
  /** On a page where few people use it: ask for the list only once the field is entered. */
  lazy?: boolean;
}

/** Choose one requirement of a project, however many there are, by its ID or its words. */
export function RequirementPicker({ projectId, label, value, onChange, exclude = [], lazy = false }: RequirementPickerProps) {
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<SearchOption | null>(null);
  const [entered, setEntered] = useState(!lazy);
  const search = useRequirementSearch(projectId, query, entered);
  // Preselected by whoever opened the form: only its id is known, so its text is fetched.
  const known = picked?.id === value ? picked : search.options.find((option) => option.id === value);
  const given = useRequirement(value && !known ? value : null);
  const chosen = value ? (known ?? { id: value, label: given.data ? requirementLabel(given.data) : "…" }) : null;
  const hidden = search.options.filter((option) => exclude.includes(option.id)).length;
  return (
    <SearchPicker
      label={label}
      placeholder="Search by ID or words…"
      value={chosen}
      onPick={(option) => {
        setPicked(option);
        onChange(option?.id ?? "");
      }}
      query={query}
      onQuery={setQuery}
      options={search.options.filter((option) => !exclude.includes(option.id))}
      total={search.total - hidden}
      loading={search.loading}
      failed={search.failed}
      onMore={search.more}
      onOpen={() => setEntered(true)}
    />
  );
}

export interface RequirementsPickerProps {
  projectId: string;
  label: string;
  value: readonly string[];
  onChange: (requirementIds: string[]) => void;
}

/** Choose several: each choice becomes a line that can be removed again. */
export function RequirementsPicker({ projectId, label, value, onChange }: RequirementsPickerProps) {
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [query, setQuery] = useState("");
  const search = useRequirementSearch(projectId, query);
  const hidden = search.options.filter((option) => value.includes(option.id)).length;
  return (
    <div className="form-stack">
      <SearchPicker
        label={label}
        placeholder="Search by ID or words, then add…"
        value={null}
        onPick={(option) => {
          if (!option) return;
          setLabels((known) => ({ ...known, [option.id]: option.label }));
          onChange([...value, option.id]);
        }}
        query={query}
        onQuery={setQuery}
        options={search.options.filter((option) => !value.includes(option.id))}
        total={search.total - hidden}
        loading={search.loading}
        failed={search.failed}
        onMore={search.more}
      />
      {value.length > 0 && (
        <ul className="picked-list" aria-label={`${label}: chosen`}>
          {value.map((id) => (
            <li key={id}>
              <span>{labels[id] ?? id}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                aria-label={`Remove ${labels[id] ?? id}`}
                onClick={() => onChange(value.filter((other) => other !== id))}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
