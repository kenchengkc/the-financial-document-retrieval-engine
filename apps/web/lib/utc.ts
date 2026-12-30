/** Dates use UTC, like the as-of filters, so every reader sees the same day. */
export function utcDate(iso: string, month: "short" | "long" = "short") {
  return new Date(iso).toLocaleDateString("en-US", {
    month,
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function utcTime(iso: string) {
  return new Date(iso).toISOString().slice(11, 16);
}
