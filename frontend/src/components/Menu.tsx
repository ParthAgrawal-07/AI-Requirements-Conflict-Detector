import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { Button, type ButtonProps } from "./Button";
import { Icon, type IconName } from "./Icon";

export interface MenuItem {
  label: string;
  icon?: IconName;
  onSelect: () => void;
  danger?: boolean;
}

export interface MenuProps extends Pick<ButtonProps, "size" | "variant" | "loading"> {
  /** What the button says. */
  label: ReactNode;
  items: MenuItem[];
}

// React 18 has no types for the popover attributes; it passes them on as they are.
const opens = (id: string): object => ({ popovertarget: id });
const POPOVER: object = { popover: "auto" };

/** The lesser actions of a thing, behind one button (NFR-29). A native popover: the browser places
 *  it, closes it on Escape or a click elsewhere and gives the focus back. The items are plain
 *  buttons, reached with Tab. A browser without popovers shows them in the row instead. */
export function Menu({ label, items, ...button }: MenuProps) {
  const id = useId();
  const list = useRef<HTMLDivElement>(null);
  // Escape closes the menu and nothing behind it: a page may have its own use for the key.
  const keepEscape = (event: KeyboardEvent) => {
    if (event.key === "Escape" && "popover" in HTMLElement.prototype && list.current?.matches(":popover-open"))
      event.stopPropagation();
  };
  return (
    <>
      <Button className="menu-button" {...button} onKeyDown={keepEscape} {...opens(id)}>
        {label}
        <span className="chevron" aria-hidden="true" />
      </Button>
      <div ref={list} id={id} className="menu" onKeyDown={keepEscape} {...POPOVER}>
        {items.map((item) => (
          <button
            key={item.label}
            type="button"
            className={item.danger ? "menu-item menu-item-danger" : "menu-item"}
            onClick={() => {
              list.current?.hidePopover?.();
              item.onSelect();
            }}
          >
            {item.icon && <Icon name={item.icon} />}
            {item.label}
          </button>
        ))}
      </div>
    </>
  );
}
