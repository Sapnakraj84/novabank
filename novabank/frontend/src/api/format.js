const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export const money = (n) => usd.format(n);

/** Message shown after a transfer that the fraud rules flagged (null when not flagged). */
export function fraudNotice(fraud) {
  if (!fraud) return null;
  return `Sent, but this transfer was flagged as unusual (${fraud.level.toUpperCase()} risk): ${fraud.reasons.slice(0, 2).join("; ")}. Review it on your Dashboard.`;
}
