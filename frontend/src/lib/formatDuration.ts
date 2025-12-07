/** Seconds as `< 1 min`, `{m} min` or `{h} h {m} min`. */
export function formatDuration(seconds: number): string {
  if (seconds < 60) return "< 1 min";
  const total = Math.round(seconds / 60);
  if (total < 60) return `${total} min`;
  const h = Math.floor(total / 60);
  const m = total % 60;
  return m === 0 ? `${h} h` : `${h} h ${m} min`;
}
