import { useState } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createBrowserRouter } from "react-router-dom";
import { ToastProvider } from "../components/Toast";
import { AuthProvider, useAuth } from "./auth";
import { createQueryClient } from "./queryClient";
import { withLoadingFallback } from "./loadingFallback";
import { routes } from "./routes";
import { RealtimeProvider } from "./socket";

const router = createBrowserRouter(withLoadingFallback(routes));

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
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <WithRealtime />
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}
