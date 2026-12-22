import { apiFetch, type RequestOptions } from "./client";
import type { Page } from "./types";

const PAGE_SIZE = 100;
const MAX_PAGES = 20;

/** Every item of a list that stays short enough to show whole (projects, an SRS list): one
 *  request for most workspaces, more only when there is more. `total` says when even this was not
 *  everything (over 2,000). Lists that grow without bound use a search instead (SearchPicker). */
export async function fetchAllPages<T>(
  path: string,
  query: NonNullable<RequestOptions["query"]>,
  signal?: AbortSignal,
): Promise<Page<T>> {
  const items: T[] = [];
  let total = 0;
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const next = await apiFetch<Page<T>>(path, {
      query: { ...query, limit: PAGE_SIZE, offset: page * PAGE_SIZE || undefined },
      signal,
    });
    items.push(...next.items);
    total = next.total;
    if (next.items.length < PAGE_SIZE || items.length >= total) break;
  }
  return { items, total, limit: items.length, offset: 0 };
}
