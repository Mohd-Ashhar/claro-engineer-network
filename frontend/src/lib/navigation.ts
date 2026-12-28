/** Only allow redirects back into the dashboard, never to another site. */
export function safeNextPath(value: string | null): string {
  return value && /^\/dashboard(\/[\w\-/]*)?$/.test(value) ? value : "/dashboard";
}
