export function initials(name: string | undefined): string {
  return (name ?? "?")
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}

/** A person's initials; decorative, because the name always stands beside it. */
export function Avatar({ name }: { name: string | undefined }) {
  return (
    <span className="avatar avatar-sm" aria-hidden="true">
      {initials(name)}
    </span>
  );
}
