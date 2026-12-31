import type { ComponentType, ReactNode } from "react";
import { lazy, Suspense } from "react";
import { Link, Navigate, Outlet, useLocation } from "react-router-dom";
import type { RouteObject } from "react-router-dom";
import { Button } from "../components/Button";
import { Loading } from "../components/Loading";
import { CreateAccountPage } from "../features/auth/CreateAccountPage";
import { LoginPage } from "../features/auth/LoginPage";
import { ForgotPasswordPage, ResetPasswordPage } from "../features/auth/PasswordResetPages";
import { SignupWithCodePage } from "../features/auth/SignupWithCodePage";
import { VerifyEmailPage } from "../features/auth/VerifyEmailPage";
import { legalReady } from "../features/legal/site";
import { lastProject, useProject, useWorkspaces } from "../features/projects/api";
import { prototypeRoutes } from "../features/prototypes/routes";
import { ProjectSetupLayout } from "../features/setup/SetupBanner";
import { AppShell } from "./AppShell";
import { useAuth } from "./auth";
import { CrashPage } from "./CrashPage";

// Every page is its own chunk, fetched the first time its route is visited, so signing in never
// downloads the map's graph library, the prototypes or screens the user does not open. Layouts
// and the sign-in pages stay in the main bundle: they are on the way to everything else.
function page<M>(load: () => Promise<M>, pick: (module: M) => ComponentType) {
  return async () => ({ Component: pick(await load()) });
}

/** A page that crashes leaves the menu around it standing (ADR-68). */
function insideShell(pages: RouteObject[]): RouteObject[] {
  return [{ errorElement: <CrashPage />, children: pages }];
}

/** Routes behind sign-in; a signed-out visitor goes to /login and comes back afterwards. */
export function RequireAuth({ children }: { children?: ReactNode }) {
  const { token, loading, restoring } = useAuth();
  const location = useLocation();
  if (restoring) return <div className="page"><Loading /></div>;
  if (!token) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  if (loading) return <div className="page"><Loading /></div>;
  return <>{children ?? <Outlet />}</>;
}

const LandingPage = lazy(() => import("../features/landing/LandingPage"));

/** Wait for cookie restoration before deciding which home to show (US-19, US-24). */
function HomeEntry() {
  const { token, restoring } = useAuth();
  if (restoring) return <div className="page"><Loading /></div>;
  if (token) return <RequireAuth><AppShell /></RequireAuth>;
  return (
    <Suspense fallback={<div className="page"><Loading /></div>}>
      <LandingPage />
    </Suspense>
  );
}

/** A member opens the last-used project (US-24), else the only workspace. With none, a platform
 *  admin (who may create one) goes straight to creating it; anyone else sees how to join. */
export function RootRedirect() {
  const { user } = useAuth();
  const workspaces = useWorkspaces();
  const last = lastProject();
  const project = useProject(last?.projectId ?? undefined);

  if (workspaces.isLoading || (Boolean(last?.projectId) && project.isLoading)) {
    return <div className="page"><Loading /></div>;
  }

  if (workspaces.isError) {
    return (
      <div className="page" role="alert">
        <h1>Could not load workspaces</h1>
        <p className="field-error">
          {workspaces.error instanceof Error ? workspaces.error.message : "Failed to load workspaces."}
        </p>
        <Button onClick={() => void workspaces.refetch()}>Try again</Button>
      </div>
    );
  }

  const list = workspaces.data ?? [];
  if (last && list.some((workspace) => workspace.id === last.workspaceId)) {
    const open = project.data?.workspace_id === last.workspaceId && project.data.status !== "archived";
    const target = open
      ? `/w/${last.workspaceId}/p/${last.projectId}`
      : `/w/${last.workspaceId}`;
    return <Navigate to={target} replace />;
  }
  if (list.length > 0) return <Navigate to={`/w/${list[0].id}`} replace />;
  if (user?.platform_role === "platform_admin") return <Navigate to="/workspaces/new" replace />;
  return <NoWorkspace />;
}

export function NoWorkspace() {
  return (
    <div className="page page-narrow">
      <h1>You are not in a workspace yet</h1>
      <p className="page-sub">
        Ask your project manager for a join code. If you are waiting for approval, your workspace
        appears here once a manager approves your request.
      </p>
      <p>
        <Link className="btn btn-primary" to="/join">I have a join code</Link>
      </p>
    </div>
  );
}

export const routes: RouteObject[] = [
  { path: "/", element: <HomeEntry />, children: [{ index: true, element: <RootRedirect /> }] },
  { path: "/login", element: <LoginPage /> },
  { path: "/forgot-password", element: <ForgotPasswordPage /> },
  { path: "/reset-password", element: <ResetPasswordPage /> },
  { path: "/signup", element: <SignupWithCodePage /> },
  { path: "/register", element: <CreateAccountPage /> },
  { path: "/verify-email", element: <VerifyEmailPage /> },
  // Texts nobody approved yet are for the team only (features/legal/site.ts).
  ...(legalReady() || import.meta.env.DEV
    ? [
        {
          path: "/privacy",
          lazy: page(
            () => import("../features/legal/LegalPages"),
            (m) => m.PrivacyPage,
          ),
        },
        {
          path: "/terms",
          lazy: page(
            () => import("../features/legal/LegalPages"),
            (m) => m.TermsPage,
          ),
        },
      ]
    : []),
  {
    path: "/join",
    lazy: page(
      () => import("../features/members/JoinPage"),
      (m) => m.JoinPage,
    ),
  },
  {
    path: "/join/:code",
    lazy: page(
      () => import("../features/members/JoinPage"),
      (m) => m.JoinPage,
    ),
  },
  // For the team: the component kit and early design prototypes. Not in the built site, where
  // anybody could open them without signing in.
  ...(import.meta.env.DEV
    ? [
        {
          path: "/kit",
          lazy: page(
            () => import("../features/kit/KitPage"),
            (m) => m.KitPage,
          ),
        },
        ...prototypeRoutes,
      ]
    : []),
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppShell />,
        children: insideShell([
          {
            path: "/workspaces/new",
            lazy: page(
              () => import("../features/members/WorkspaceCreate"),
              (m) => m.WorkspaceCreate,
            ),
          },
          {
            path: "/inbox",
            lazy: page(
              () => import("../features/notifications/Inbox"),
              (m) => m.Inbox,
            ),
          },
          {
            path: "/account",
            lazy: page(
              () => import("../features/auth/AccountPage"),
              (m) => m.AccountPage,
            ),
          },
          {
            path: "/admin/features",
            lazy: page(
              () => import("../features/admin/FlagsPage"),
              (m) => m.FlagsPage,
            ),
          },
          {
            path: "/help",
            lazy: page(
              () => import("../features/help/HelpPage"),
              (m) => m.HelpPage,
            ),
          },
          {
            path: "/w/:workspaceId",
            lazy: async () => {
              const [home, actions] = await Promise.all([
                import("../features/projects/WorkspaceHomePage"),
                import("../features/setup/WorkspaceActions"),
              ]);
              return { element: <home.WorkspaceHomePage actions={<actions.WorkspaceActions />} /> };
            },
          },
          {
            path: "/w/:workspaceId/members",
            lazy: page(
              () => import("../features/members/MembersPage"),
              (m) => m.MembersPage,
            ),
          },
          {
            path: "/w/:workspaceId/projects/new",
            lazy: page(
              () => import("../features/setup/ProjectCreatePage"),
              (m) => m.ProjectCreatePage,
            ),
          },
          {
            path: "/w/:workspaceId/p/:projectId",
            element: <ProjectSetupLayout />,
            children: [
              {
                index: true,
                lazy: page(
                  () => import("../features/projects/ProjectHomePage"),
                  (m) => m.ProjectHomePage,
                ),
              },
              {
                path: "setup",
                lazy: page(
                  () => import("../features/setup/SetupWizard"),
                  (m) => m.SetupWizard,
                ),
              },
              {
                path: "requirements",
                lazy: page(
                  () => import("../features/requirements/RequirementsPage"),
                  (m) => m.RequirementsPage,
                ),
              },
              {
                path: "requirements/new",
                lazy: page(
                  () => import("../features/composer/ComposerPage"),
                  (m) => m.ComposerPage,
                ),
              },
              {
                path: "channels/:channelId",
                lazy: page(
                  () => import("../features/channels/ChannelView"),
                  (m) => m.ChannelView,
                ),
              },
              {
                path: "findings",
                lazy: page(
                  () => import("../features/findings/FindingsPage"),
                  (m) => m.FindingsPage,
                ),
              },
              {
                path: "review",
                lazy: page(
                  () => import("../features/review/ReviewCenterPage"),
                  (m) => m.ReviewCenterPage,
                ),
              },
              {
                path: "map",
                lazy: page(
                  () => import("../features/map/MapPage"),
                  (m) => m.MapPage,
                ),
              },
              {
                path: "issues",
                lazy: page(
                  () => import("../features/issues/IssueList"),
                  (m) => m.IssueList,
                ),
              },
              {
                path: "issues/:issueId",
                lazy: page(
                  () => import("../features/issues/IssuePage"),
                  (m) => m.IssuePage,
                ),
              },
              {
                path: "changes",
                lazy: page(
                  () => import("../features/changes/ChangeRequestList"),
                  (m) => m.ChangeRequestList,
                ),
              },
              {
                path: "changes/new",
                lazy: page(
                  () => import("../features/changes/ChangeEditor"),
                  (m) => m.ChangeEditor,
                ),
              },
              {
                path: "changes/:changeRequestId",
                lazy: page(
                  () => import("../features/changes/ChangeRequestPage"),
                  (m) => m.ChangeRequestPage,
                ),
              },
              {
                path: "insights",
                lazy: page(
                  () => import("../features/dashboard/DashboardPage"),
                  (m) => m.DashboardPage,
                ),
              },
              {
                path: "insights/ai-feedback",
                lazy: page(
                  () => import("../features/feedback/AiFeedbackPage"),
                  (m) => m.AiFeedbackPage,
                ),
              },
              {
                path: "compliance",
                lazy: page(
                  () => import("../features/compliance/ComplianceQueue"),
                  (m) => m.ComplianceQueue,
                ),
              },
              {
                path: "baselines",
                lazy: page(
                  () => import("../features/baselines/BaselineList"),
                  (m) => m.BaselineList,
                ),
              },
              {
                path: "traceability",
                lazy: page(
                  () => import("../features/traceability/TraceabilityPage"),
                  (m) => m.TraceabilityPage,
                ),
              },
              {
                path: "baselines/srs",
                lazy: page(
                  () => import("../features/srs/SrsPage"),
                  (m) => m.SrsPage,
                ),
              },
              {
                path: "settings",
                lazy: page(
                  () => import("../features/members/ProjectSettings"),
                  (m) => m.ProjectSettings,
                ),
              },
              {
                path: "settings/decision-rules",
                lazy: async () => {
                  const { ProjectSettings } = await import("../features/members/ProjectSettings");
                  return { element: <ProjectSettings tab="decision-rules" /> };
                },
              },
            ],
          },
        ]),
      },
    ],
  },
  { path: "*", element: <Navigate to="/" replace /> },
];
