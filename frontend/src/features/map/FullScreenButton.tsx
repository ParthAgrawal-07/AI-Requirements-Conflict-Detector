import { useEffect, useState } from "react";
import type { RefObject } from "react";
import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";

/** Shows an element on the whole screen. Escape leaves it: the browser handles that itself. Not
 *  offered where the browser cannot do it (an iPhone). */
export function FullScreenButton({ target }: { target: RefObject<HTMLElement> }) {
  const [on, setOn] = useState(false);
  useEffect(() => {
    const update = () => setOn(document.fullscreenElement === target.current && target.current !== null);
    document.addEventListener("fullscreenchange", update);
    return () => document.removeEventListener("fullscreenchange", update);
  }, [target]);
  if (!document.fullscreenEnabled) return null;
  return (
    <Button
      onClick={() => {
        // A refusal (the browser's own policy) leaves the page as it is.
        const done = on ? document.exitFullscreen() : target.current?.requestFullscreen();
        done?.catch(() => undefined);
      }}
    >
      <Icon name="expand" size={16} />
      {on ? "Leave full screen" : "Full screen"}
    </Button>
  );
}
