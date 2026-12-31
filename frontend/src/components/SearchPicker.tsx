import { Fragment, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export interface SearchOption {
  id: string;
  /** What the field shows once it is chosen. */
  label: string;
  /** Drawn before the label, to tell kinds apart. */
  icon?: IconName;
  /** A heading over the first option of each group; options of a group stand together. */
  group?: string;
}

export interface SearchPickerProps {
  label: ReactNode;
  /** The chosen option, shown in the field; null while nothing is chosen. */
  value: SearchOption | null;
  onPick: (option: SearchOption | null) => void;
  /** The owner searches the server with this text and passes the matches back in `options`. */
  query: string;
  onQuery: (query: string) => void;
  options: SearchOption[];
  total: number;
  loading: boolean;
  failed?: boolean;
  onMore?: () => void;
  /** The field was entered: the first moment a list is needed. */
  onOpen?: () => void;
  placeholder?: string;
  disabled?: boolean;
}

/** A field that searches a list on the server (WAI-ARIA combobox): type, arrow keys, Enter; Escape
 *  closes the list and keeps the choice. Only the matches shown are ever in the browser, so it works
 *  the same for 20 records and for 20,000. */
export function SearchPicker({
  label,
  value,
  onPick,
  query,
  onQuery,
  options,
  total,
  loading,
  failed = false,
  onMore,
  onOpen,
  placeholder,
  disabled = false,
}: SearchPickerProps) {
  const id = useId();
  const list = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const current = active < options.length ? active : -1;
  const shown = open ? query : (value?.label ?? "");

  useEffect(() => setActive(-1), [query]);
  useEffect(() => {
    list.current?.querySelector("[data-active]")?.scrollIntoView?.({ block: "nearest" });
  }, [current]);

  const close = () => {
    setOpen(false);
    onQuery("");
  };
  const pick = (option: SearchOption) => {
    onPick(option);
    close();
  };

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) return setOpen(true);
      if (options.length === 0) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = current === -1 && step === -1 ? options.length - 1 : current + step;
      if (next >= options.length && onMore) onMore();
      setActive(Math.min(Math.max(next, 0), options.length - 1));
    } else if (event.key === "Enter" && open) {
      event.preventDefault(); // choose, do not submit the form around it
      if (current >= 0) pick(options[current]);
    } else if (event.key === "Escape" && open) {
      event.preventDefault(); // closes the list, not the drawer around it
      close();
    }
  };

  const status = failed
    ? "The search did not work. Try again."
    : loading
      ? "Searching…"
      : total === 0
        ? "Nothing found."
        : options.length < total
          ? `${options.length} of ${total} shown. Type to narrow it down.`
          : `${total} found.`;

  return (
    <div
      className="search-picker"
      onBlur={(event) => {
        if (open && !event.currentTarget.contains(event.relatedTarget)) close();
      }}
    >
      <label htmlFor={`${id}-input`}>{label}</label>
      <input
        id={`${id}-input`}
        className="input"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={open}
        aria-controls={`${id}-list`}
        aria-activedescendant={open && current >= 0 ? `${id}-${current}` : undefined}
        aria-describedby={open ? `${id}-status` : undefined}
        autoComplete="off"
        placeholder={open && value ? value.label : placeholder}
        disabled={disabled}
        maxLength={200}
        value={shown}
        onFocus={() => {
          setOpen(true);
          onOpen?.();
        }}
        onClick={() => setOpen(true)}
        onChange={(event) => {
          setOpen(true);
          onQuery(event.target.value);
        }}
        onKeyDown={onKeyDown}
      />
      {open && (
        <div className="search-picker-pop">
          <ul id={`${id}-list`} ref={list} role="listbox" aria-label="Matches">
            {options.map((option, index) => (
              <Fragment key={option.id}>
                {option.group && option.group !== options[index - 1]?.group && (
                  <li role="presentation" className="search-picker-group">{option.group}</li>
                )}
                <li
                  id={`${id}-${index}`}
                  role="option"
                  aria-selected={option.id === value?.id}
                  data-active={index === current || undefined}
                  // Keep focus in the field: a blur would close the list before the click lands.
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => pick(option)}
                >
                  {option.icon && <Icon name={option.icon} />}
                  {option.label}
                </li>
              </Fragment>
            ))}
          </ul>
          <p id={`${id}-status`} className="muted small" role="status">
            {status}
          </p>
          {onMore && !loading && options.length < total && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onMouseDown={(event) => event.preventDefault()}
              onClick={onMore}
            >
              Show more
            </button>
          )}
        </div>
      )}
    </div>
  );
}
