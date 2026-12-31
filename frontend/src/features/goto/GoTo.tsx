import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { Drawer } from "../../components/Drawer";
import { Icon, type IconName } from "../../components/Icon";
import { SearchPicker, type SearchOption } from "../../components/SearchPicker";
import { useRequirementSearch } from "../requirements/RequirementPicker";

const PROJECT_PAGES: [path: string, name: string, icon: IconName][] = [
  ["", "Home", "home"],
  ["/map", "Map", "map"],
  ["/requirements", "Requirements", "list"],
  ["/requirements/new", "New requirement", "plus"],
  ["/findings", "Findings", "findings"],
  ["/review", "Review Center", "review"],
  ["/issues", "Issues", "issues"],
  ["/changes", "Change requests", "changes"],
  ["/baselines", "Baselines", "baselines"],
  ["/baselines/srs", "Updated SRS", "file"],
  ["/traceability", "Traceability", "trace"],
  ["/insights", "Insights", "insights"],
  ["/settings", "Project settings", "settings"],
];
const SEARCH_FROM = 2; // letters: one letter matches nearly every requirement

/** "Go to…" (Ctrl+K, or ⌘K on a Mac): a page by its name, or a requirement of this project by its
 *  ID or its words, without the mouse. */
export function GoTo({ workspaceId, projectId }: { workspaceId?: string; projectId?: string }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
      // Leaving a dialog this way could drop what was typed in it.
      if (document.querySelector('[role="dialog"][aria-modal="true"]')) return;
      event.preventDefault(); // the browser's own search bar
      setOpen(true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  return (
    <>
      <button
        type="button"
        className="btn goto-trigger"
        aria-label="Go to…"
        aria-keyshortcuts="Control+K Meta+K"
        title="Go to a page or a requirement (Ctrl+K)"
        onClick={() => setOpen(true)}
      >
        <Icon name="search" />
        <span className="goto-label">Go to…</span>
        <kbd aria-hidden="true">Ctrl K</kbd>
      </button>
      {open &&
        createPortal( // outside the top bar, which is a landmark of its own
          <Drawer open onClose={() => setOpen(false)} title="Go to" placement="center">
            <Finder workspaceId={workspaceId} projectId={projectId} onDone={() => setOpen(false)} />
          </Drawer>,
          document.body,
        )}
    </>
  );
}

function Finder({ workspaceId, projectId = "", onDone }: { workspaceId?: string; projectId?: string; onDone: () => void }) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const typed = query.trim().toLowerCase();
  const searching = Boolean(projectId) && typed.length >= SEARCH_FROM;
  const found = useRequirementSearch(projectId, query, searching);
  const base = `/w/${workspaceId}/p/${projectId}`;

  // The dialog takes focus itself when it opens; the field is what people came for.
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const frame = requestAnimationFrame(() => box.current?.querySelector("input")?.focus());
    return () => cancelAnimationFrame(frame);
  }, []);

  const pages: SearchOption[] = [
    ...(projectId ? PROJECT_PAGES.map(([path, label, icon]) => ({ id: base + path, label, icon })) : []),
    ...(workspaceId
      ? [
          { id: `/w/${workspaceId}`, label: "Projects", icon: "projects" as const },
          { id: `/w/${workspaceId}/members`, label: "Members and roles", icon: "members" as const },
        ]
      : []),
    { id: "/inbox", label: "Inbox", icon: "inbox" as const },
    { id: "/account", label: "Your account", icon: "user" as const },
    { id: "/help", label: "Help", icon: "help" as const },
  ].filter((page) => page.label.toLowerCase().includes(typed)).map((page) => ({ ...page, group: "Pages" }));
  // Not while the list still answers earlier words: Enter would open the wrong requirement.
  const requirements = searching && found.settled
    ? found.options.map((option) => ({ id: `${base}/map?focus=${option.id}`, label: option.label, icon: "list" as const, group: "Requirements" }))
    : [];

  return (
    <div ref={box} className="goto">
      <SearchPicker
        label={projectId ? "Page or requirement" : "Page"}
        placeholder={projectId ? "A page, REQ-014, or words…" : "A page…"}
        value={null}
        onPick={(option) => {
          if (!option) return;
          onDone();
          navigate(option.id);
        }}
        query={query}
        onQuery={setQuery}
        options={[...pages, ...requirements]}
        total={pages.length + (searching ? found.total : 0)}
        loading={searching && found.loading}
        failed={searching && found.failed}
        onMore={searching ? found.more : undefined}
      />
      <p className="goto-keys">
        <span><kbd>↑</kbd> <kbd>↓</kbd> move</span>
        <span><kbd>Enter</kbd> open</span>
        <span>A requirement opens on the map.</span>
      </p>
    </div>
  );
}
