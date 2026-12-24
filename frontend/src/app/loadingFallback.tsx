import type { RouteObject } from "react-router-dom";
import { Loading } from "../components/Loading";

function Fallback() {
  return (
    <div className="page">
      <Loading />
    </div>
  );
}

/** What a visitor sees while the first page's chunk loads (routes are lazy, see routes.tsx).
 *  React Router 7 takes it from the matched top-level route instead of from the provider. */
export function withLoadingFallback(routes: RouteObject[]): RouteObject[] {
  return routes.map((route) => ({ ...route, HydrateFallback: Fallback }));
}
