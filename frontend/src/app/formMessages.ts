// What is wrong with a field, next to the field (Parth — NFR-29, WCAG 3.3.1 and 3.3.3).
//
// Every form uses the browser's own checks (required, minLength, type="email"). The browser shows
// their result one at a time, in a bubble that is gone after a few seconds. This shows all of them,
// where they belong, until they are fixed. It listens once for the whole page, so a form needs
// nothing for it.

type Control = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

const messages = new Map<Control, HTMLElement>();
let count = 0;
let focusing = false;

function isControl(target: EventTarget | null): target is Control {
  return (
    target instanceof HTMLInputElement ||
    target instanceof HTMLSelectElement ||
    target instanceof HTMLTextAreaElement
  );
}

function characters(amount: number): string {
  return `${amount} character${amount === 1 ? "" : "s"}`;
}

/** The problem in a sentence that says what to do. */
export function problemOf(control: Control): string {
  const { validity } = control;
  const input = control as HTMLInputElement;
  if (validity.customError) return control.validationMessage;
  if (validity.valueMissing) {
    if (control instanceof HTMLSelectElement || control.type === "radio") return "Choose one.";
    if (control.type === "checkbox") return "Tick this to go on.";
    return control.type === "file" ? "Choose a file." : "Fill this in.";
  }
  if (validity.typeMismatch) {
    return control.type === "email"
      ? "Enter an e-mail address, like name@example.com."
      : "Enter the whole address, starting with https://";
  }
  if (validity.tooShort) {
    return `Use at least ${characters(input.minLength)}; this has ${control.value.length}.`;
  }
  if (validity.tooLong) return `Use at most ${characters(input.maxLength)}.`;
  if (validity.rangeUnderflow) return `Enter ${input.min} or more.`;
  if (validity.rangeOverflow) return `Enter ${input.max} or less.`;
  if (validity.badInput) return input.type === "number" ? "Enter a number." : "Enter all of it.";
  return control.title || control.validationMessage || "Check this.";
}

function clear(control: Control): void {
  const message = messages.get(control);
  if (!message) return;
  messages.delete(control);
  const others = (control.getAttribute("aria-describedby") ?? "").split(" ").filter((id) => id && id !== message.id);
  if (others.length > 0) control.setAttribute("aria-describedby", others.join(" "));
  else control.removeAttribute("aria-describedby");
  control.removeAttribute("aria-invalid");
  message.remove();
}

function show(control: Control): void {
  const text = problemOf(control);
  let message = messages.get(control);
  if (!message) {
    message = document.createElement("span");
    message.id = `field-problem-${(count += 1)}`;
    message.className = "field-error field-problem";
    // Read with the field through aria-describedby. Hidden otherwise: inside a <label> it would
    // become part of the field's name.
    message.setAttribute("aria-hidden", "true");
    const label = control.closest("label");
    if (label) label.append(message);
    else (control.closest(".password-field") ?? control).after(message);
    messages.set(control, message);
    const others = control.getAttribute("aria-describedby");
    control.setAttribute("aria-describedby", others ? `${others} ${message.id}` : message.id);
    control.setAttribute("aria-invalid", "true");
  }
  if (message.textContent !== text) message.textContent = text;
}

function onInvalid(event: Event): void {
  if (!isControl(event.target)) return;
  event.preventDefault(); // no bubble
  // Fields of a dialog that was closed.
  for (const control of [...messages.keys()]) if (!control.isConnected) messages.delete(control);
  show(event.target);
  if (focusing) return;
  // The first one: the browser tells them in the order of the page.
  focusing = true;
  event.target.focus();
  window.setTimeout(() => (focusing = false));
}

function onChange(event: Event): void {
  if (!isControl(event.target) || !messages.has(event.target)) return;
  if (event.target.validity.valid) clear(event.target);
  else show(event.target);
}

function onReset(event: Event): void {
  for (const control of [...messages.keys()]) if (control.form === event.target) clear(control);
}

/** Returns how to stop. */
export function startFormMessages(): () => void {
  document.addEventListener("invalid", onInvalid, true); // it does not bubble
  document.addEventListener("input", onChange);
  document.addEventListener("change", onChange);
  document.addEventListener("reset", onReset);
  return () => {
    document.removeEventListener("invalid", onInvalid, true);
    document.removeEventListener("input", onChange);
    document.removeEventListener("change", onChange);
    document.removeEventListener("reset", onReset);
    messages.clear();
  };
}
