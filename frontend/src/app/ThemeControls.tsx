import { Icon } from "../components/Icon";
import { setTheme, useTheme, useThemeChoice, type ThemeChoice } from "./theme";

/** One click in the top bar: the other one. */
export function ThemeToggle() {
  const dark = useTheme() === "dark";
  const label = dark ? "Use light colours" : "Use dark colours";
  return (
    <button
      type="button"
      className="btn btn-ghost theme-toggle"
      aria-label={label}
      data-tip={label}
      onClick={() => setTheme(dark ? "light" : "dark")}
    >
      <Icon name={dark ? "sun" : "moon"} size={18} />
    </button>
  );
}

const CHOICES: { value: ThemeChoice; label: string }[] = [
  { value: "device", label: "Same as this device" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

/** All three, on the account page. */
export function AppearanceCard() {
  const chosen = useThemeChoice();
  return (
    <section aria-labelledby="appearance-title" className="card">
      <h2 id="appearance-title">Appearance</h2>
      <fieldset className="theme-choices">
        <legend className="visually-hidden">Colours</legend>
        {CHOICES.map(({ value, label }) => (
          <label key={value} className="checkbox">
            <input
              type="radio"
              name="theme"
              value={value}
              checked={chosen === value}
              onChange={() => setTheme(value)}
            />
            {label}
          </label>
        ))}
      </fieldset>
      <p className="muted small">Kept in this browser only.</p>
    </section>
  );
}
