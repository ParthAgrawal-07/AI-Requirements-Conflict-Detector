import { useState } from "react";
import type { FormEvent } from "react";
import { useDensity } from "../../app/density";
import { Button } from "../../components/Button";
import { Drawer } from "../../components/Drawer";
import { COLUMNS, MAX_VIEWS, PAGE_SIZES } from "./views";
import type { useRequirementViews } from "./views";

/** Which columns and how many rows the table shows, and the member's saved views. */
export function ViewOptions({
  open,
  onClose,
  views,
  query,
}: {
  open: boolean;
  onClose: () => void;
  views: ReturnType<typeof useRequirementViews>;
  query: string; // the filters a new view keeps
}) {
  const [name, setName] = useState("");
  const [density, setDensity] = useDensity();
  const { layout } = views;
  const trimmed = name.trim();
  const exists = views.views.some((view) => view.name === trimmed);
  const full = views.views.length >= MAX_VIEWS && !exists;

  function save(event: FormEvent) {
    event.preventDefault();
    if (!trimmed || full) return;
    views.save(trimmed, query);
    setName("");
  }

  return (
    <Drawer open={open} onClose={onClose} title="View options">
      <div className="view-options">
        <fieldset>
          <legend>Columns</legend>
          <p className="muted">ID and statement always show.</p>
          {COLUMNS.map((column) => (
            <label key={column.id} className="checkbox">
              <input
                type="checkbox"
                checked={layout.columns.includes(column.id)}
                onChange={(event) =>
                  views.setLayout({
                    ...layout,
                    columns: event.target.checked
                      ? [...layout.columns, column.id]
                      : layout.columns.filter((id) => id !== column.id),
                  })
                }
              />
              {column.label}
            </label>
          ))}
        </fieldset>

        <label>
          Rows per page
          <select
            className="select"
            value={layout.pageSize}
            onChange={(event) => views.setLayout({ ...layout, pageSize: Number(event.target.value) })}
          >
            {PAGE_SIZES.map((size) => (
              <option key={size}>{size}</option>
            ))}
          </select>
        </label>

        <fieldset>
          <legend>Density</legend>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={density === "compact"}
              onChange={(event) => setDensity(event.target.checked ? "compact" : "comfortable")}
            />
            Compact: more rows on the screen, on every page
          </label>
        </fieldset>

        <section aria-labelledby="saved-views">
          <h3 id="saved-views">Saved views</h3>
          <p className="muted">
            A view keeps the filters, the search, the columns and the rows per page. Your views stay in this
            browser. To share the filters, send the address of the page.
          </p>
          <form onSubmit={save} className="view-save">
            <label>
              Name
              <input
                className="input"
                value={name}
                maxLength={60}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
            <Button type="submit" size="sm" disabled={!trimmed || full}>
              {exists ? "Replace view" : "Save view"}
            </Button>
          </form>
          {full && <p role="status">You have {MAX_VIEWS} views. Remove one to save another.</p>}
          <ul className="view-list">
            {views.views.map((view) => (
              <li key={view.name}>
                <span>{view.name}</span>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Remove the view ${view.name}`}
                  onClick={() => views.remove(view.name)}
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </Drawer>
  );
}
