import { useState } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createBrowserRouter } from "react-router-dom";
import { ToastProvider } from "../components/Toast";
import { AuthProvider, useAuth } from "./auth";
import { CrashBoundary } from "./CrashPage";
import { routePattern, startCrashReports } from "./crashReports";
import { createQueryClient } from "./queryClient";
import { withLoadingFallback } from "./loadingFallback";
import { pageTitle } from "./pageTitle";
import { routes } from "./routes";
import { RealtimeProvider } from "./socket";

const router = createBrowserRouter(withLoadingFallback(routes));

const showTitle = (pathname: string) => {
  document.title = pageTitle(pathname);
};
showTitle(router.state.location.pathname);
router.subscribe((state) => showTitle(state.location.pathname));

if (import.meta.env.PROD) {
  startCrashReports(() => routePattern(routes, router.state.location.pathname));
}

function WithRealtime() {
  const { token } = useAuth();
  return (
    <RealtimeProvider token={token}>
      <RouterProvider router={router} />
    </RealtimeProvider>
  );
}

export default function App() {
  const [queryClient] = useState(createQueryClient);
  return (
    <CrashBoundary>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <AuthProvider>
            <WithRealtime />
          </AuthProvider>
        </ToastProvider>
      </QueryClientProvider>
    </CrashBoundary>
  );
}
