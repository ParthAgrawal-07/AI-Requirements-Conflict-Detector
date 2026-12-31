import { Tour } from "../features/help/Tour";
import { useEffect, useRef, useState } from "react";
import { ProjectUsageNotice, UsageChip } from "../features/usage/UsagePanel";
import { NavLink, Outlet, useLocation, useNavigate, useParams } from "react-router-dom";
import { ChannelList } from "../features/channels/ChannelList";
import { GoTo } from "../features/goto/GoTo";
import { Bell } from "../features/notifications/Bell";
import { lastProject, rememberLastProject, useWorkspaces } from "../features/projects/api";
import { ProjectSwitcher } from "../features/projects/ProjectSwitcher";
import { initials } from "../components/Avatar";
import { BrandMark } from "../components/BrandMark";
import { Drawer } from "../components/Drawer";
import { Button } from "../components/Button";
import { Icon, type IconName } from "../components/Icon";
import { useAuth } from "./auth";
import { ThemeToggle } from "./ThemeControls";
import { usePageFocus } from "./usePageFocus";
import { useScrollPosition } from "./useScrollPosition";
import { usePermissions } from "./usePermissions";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
}

/** The project's pages by what people come to do: write requirements, review what the analysis
 *  found, and understand how they hang together. */
const PROJECT_NAV: { title: string; items: NavItem[] }[] = [
  {
    title: "Write",
    items: [
      { to: "requirements", label: "Requirements", icon: "list" },
      { to: "changes", label: "Change requests", icon: "changes" },
      { to: "baselines", label: "Baselines", icon: "baselines" },
    ],
  },
  {
    title: "Review",
    items: [
      { to: "review", label: "Review Center", icon: "review" },
      { to: "findings", label: "Findings", icon: "findings" },
      { to: "issues", label: "Issues", icon: "issues" },
    ],
  },
  {
    title: "Understand",
    items: [
      { to: "map", label: "Map", icon: "map" },
      { to: "traceability", label: "Traceability", icon: "trace" },
      { to: "insights", label: "Insights", icon: "insights" },
    ],
  },
];
const COMPLIANCE: NavItem = { to: "compliance", label: "Compliance", icon: "shield" };

/** The app shell of the Home board: top bar with the workspace/project switcher, the sidebar
 *  with the project's pages, its channels and the workspace, and the routed screen in the middle. */
export function AppShell() {
  const { workspaceId, projectId } = useParams();
  // Pages outside any workspace (inbox, account, help) keep the sidebar of the last project the member used,
  // so there is always a way back; only a workspace they still belong to counts.
  const workspaces = useWorkspaces();
  const remembered = workspaceId ? null : lastProject();
  const fallback =
    remembered && workspaces.data?.some((item) => item.id === remembered.workspaceId) ? remembered : null;
  const navWorkspaceId = workspaceId ?? fallback?.workspaceId;
  const navProjectId = workspaceId ? projectId : fallback?.projectId;

  // "Last used" (US-24) means last opened, however the member got there — not only the switcher.
  useEffect(() => {
    if (workspaceId) rememberLastProject(workspaceId, projectId);
  }, [workspaceId, projectId]);
  const content = useRef<HTMLElement>(null);
  usePageFocus(content);
  useScrollPosition(content);
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const { can } = usePermissions(navProjectId ? { projectId: navProjectId } : null);
  const projectBase =
    navWorkspaceId && navProjectId ? `/w/${navWorkspaceId}/p/${navProjectId}` : null;

  const seesCompliance = can("protected.signoff") || can("req.protect") || can("audit.export");

  const { key } = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  // Close in the same render as a route change. Otherwise the drawer restores focus
  // to the menu trigger after usePageFocus has moved it into the new page.
  const [menuAt, setMenuAt] = useState<string | null>(null);
  const menuOpen = menuAt === key;
  const [compact, setCompact] = useState(() => window.matchMedia?.("(max-width: 960px)").matches ?? false);
  useEffect(() => {
    const query = window.matchMedia?.("(max-width: 960px)");
    if (!query) return;
    const resize = () => {
      setCompact(query.matches);
      setMenuAt(null);
    };
    query.addEventListener("change", resize);
    return () => query.removeEventListener("change", resize);
  }, []);
  useEffect(() => setMenuAt(null), [key]);

  const navigation = (
    <nav className="sidebar" aria-label="Main">
      {projectBase && can("req.propose") && (
        <Button variant="accent" onClick={() => navigate(`${projectBase}/requirements/new`)}>
          <Icon name="plus" />
          New requirement
        </Button>
      )}

      {projectBase && (
        <>
          <div className="nav-group">
            <NavLink to={projectBase} end className="nav-link">
              <Icon name="home" />
              Home
            </NavLink>
          </div>
          {PROJECT_NAV.map(({ title, items }) => (
            <div key={title} className="nav-group">
              <div className="nav-title">{title}</div>
              {(title === "Review" && seesCompliance ? [...items, COMPLIANCE] : items).map((item) => (
                <NavLink key={item.to} to={`${projectBase}/${item.to}`} className="nav-link">
                  <Icon name={item.icon} />
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </>
      )}
      {navWorkspaceId && navProjectId && (
        <ChannelList workspaceId={navWorkspaceId} projectId={navProjectId} />
      )}
      <div className="nav-group">
        <div className="nav-title">Workspace</div>
        {projectBase && (
          <NavLink to={`${projectBase}/settings`} className="nav-link">
            <Icon name="settings" />
            Project settings
          </NavLink>
        )}
        {navWorkspaceId && (
          <>
            <NavLink to={`/w/${navWorkspaceId}`} end className="nav-link">
              <Icon name="projects" />
              Projects
            </NavLink>
            <NavLink to={`/w/${navWorkspaceId}/members`} className="nav-link">
              <Icon name="members" />
              Members &amp; roles
            </NavLink>
          </>
        )}
        <NavLink to="/inbox" className="nav-link"><Icon name="inbox" />Inbox</NavLink>
        <NavLink to="/help" className="nav-link"><Icon name="help" />Help</NavLink>
      </div>
    </nav>
  );
  const toggleLabel = compact ? "Open navigation" : collapsed ? "Show sidebar" : "Hide sidebar";

  return (
    <div className="shell" data-collapsed={collapsed || compact}>
      <a
        href="#main"
        className="skip-link"
        onClick={(event) => {
          event.preventDefault(); // focus only: the address stays the page's own
          content.current?.focus();
        }}
      >
        Skip to the page content
      </a>
      <header className="topbar">
        <NavLink to="/" className="logo" aria-label="CohereSpace home">
          <BrandMark size={31} />
          <span className="logo-text">CohereSpace</span>
        </NavLink>
        <button
          type="button"
          className="btn btn-ghost nav-toggle"
          aria-label={toggleLabel}
          aria-expanded={compact ? menuOpen : !collapsed}
          data-tip={toggleLabel}
          onClick={() => compact ? setMenuAt(menuOpen ? null : key) : setCollapsed(!collapsed)}
        >
          <Icon name={compact ? "menu" : "panel"} size={19} />
        </button>
        <ProjectSwitcher workspaceId={workspaceId} projectId={projectId} />
        <div className="topbar-spacer" />
        <GoTo workspaceId={navWorkspaceId} projectId={navProjectId} />
        <UsageChip workspaceId={workspaceId} projectId={projectId} />
        <NavLink to="/help" className="nav-link topbar-help" aria-label="Help and documentation" data-tip="Help and documentation">
          <Icon name="help" size={20} />
        </NavLink>
        <ThemeToggle />
        <Bell />
        <span className="topbar-user">{user?.full_name}</span>
        <NavLink
          to="/account"
          className="avatar"
          data-tip="Your account"
          data-tip-side="end"
          aria-label={`Your account, ${user?.full_name ?? ""}`}
        >
          <span aria-hidden="true">{initials(user?.full_name)}</span>
        </NavLink>
        <button
          type="button"
          className="btn btn-ghost sign-out"
          aria-label="Sign out"
          data-tip="Sign out"
          data-tip-side="end"
          onClick={() => {
            logout();
            navigate("/login");
          }}
        >
          <Icon name="exit" size={18} />
        </button>
      </header>

      {compact ? (
        <div className="mobile-navigation">
          <Drawer title="Navigation" open={menuOpen} onClose={() => setMenuAt(null)}>
            {navigation}
          </Drawer>
        </div>
      ) : !collapsed && navigation}

      <main className="main" id="main" ref={content} tabIndex={-1}>
        {workspaceId && projectId && <ProjectUsageNotice projectId={projectId} />}
        {/* Do not carry dialogs, drafts or previous query results into another project. */}
        <Outlet key={`${workspaceId}/${projectId}`} />
      </main>
      <Tour />
    </div>
  );
}
