import { useState, type ComponentProps } from "react";
import { Icon } from "../../components/Icon";

/** Keep the same input and autocomplete context when the user checks a password (US-19). */
export function PasswordInput(props: Omit<ComponentProps<"input">, "type">) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="password-field">
      <input {...props} type={visible ? "text" : "password"} spellCheck={false} autoCapitalize="none" />
      <button
        type="button"
        className="btn btn-ghost"
        aria-controls={props.id}
        title={visible ? "Hide password" : "Show password"}
        onClick={() => setVisible(!visible)}
      >
        <Icon name="eye" size={18} />
        <span className="sr-only">{visible ? "Hide password" : "Show password"}</span>
      </button>
    </div>
  );
}
