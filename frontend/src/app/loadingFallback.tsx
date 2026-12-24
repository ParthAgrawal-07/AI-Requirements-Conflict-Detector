import type { RouteObject } from "react-router-dom";

function Loading() {
  return <p className="page">Loading…</p>;
}

/** What a visitor sees while the first page's chunk loads (routes are lazy, see routes.tsx).
 *  React Router 7 takes it from the matched top-level route instead of from the provider. */
export function withLoadingFallback(routes: RouteObject[]): RouteObject[] {
  return routes.map((route) => ({ ...route, HydrateFallback: Loading }));
}
