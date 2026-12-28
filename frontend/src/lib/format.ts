const rupee = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const dateTime = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });
const logTime = new Intl.DateTimeFormat("en-IN", { dateStyle: "short", timeStyle: "medium" });
const dateOnly = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium" });

export const formatRupees = (value: string | number) => rupee.format(Number(value));
export const formatDateTime = (value: string | null | undefined) => (value ? dateTime.format(new Date(value)) : "–");
export const formatLogTime = (value: string) => logTime.format(new Date(value));
export const formatDate = (value: string | null | undefined) => (value ? dateOnly.format(new Date(value)) : "–");
export const formatUsd = (value: string | number) => `$${Number(value).toFixed(4)}`;

export const formatDuration = (ms: number) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

/** "needs_review" becomes "Needs review". */
export function humanize(value: string | null | undefined) {
  if (!value) return "–";
  const text = value.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
