/** How long ago, in calendar days: "today", "yesterday", "6 days ago", then the date. */
export function ago(iso: string, now = new Date()): string {
  const when = new Date(iso);
  const start = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((start(now) - start(when)) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  return days < 30 ? `${days} days ago` : when.toLocaleDateString(undefined, { dateStyle: "medium" });
}
