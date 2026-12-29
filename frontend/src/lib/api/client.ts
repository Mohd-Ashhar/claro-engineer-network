import { supabaseBrowser } from "@/lib/supabase/client";
import type { components } from "./schema";

export type Schemas = components["schemas"];
export type PageMeta = Schemas["PageMeta"];
export type FieldProblem = { field: string; problem: string };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId?: string | null,
    readonly details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }

  get fieldProblems(): FieldProblem[] {
    return Array.isArray(this.details) ? (this.details as FieldProblem[]) : [];
  }
}

type Options = { method?: string; body?: unknown; signal?: AbortSignal; anonymous?: boolean };

export async function apiPage<T>(path: string, options: Options = {}): Promise<{ data: T; meta: PageMeta | null }> {
  const headers = new Headers();
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (!options.anonymous) {
    const { data } = await supabaseBrowser().auth.getSession();
    if (data.session) headers.set("Authorization", `Bearer ${data.session.access_token}`);
  }

  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "Could not reach the server. Check your connection and try again.");
  }

  if (response.status === 204) return { data: undefined as T, meta: null };
  const payload = await response.json().catch(() => null);
  if (!response.ok || !payload?.success) {
    if (response.status === 401 && !options.anonymous) {
      // A full page load, so that no data from the old session stays in memory.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname)}`);
    }
    const error = payload?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "unexpected_response",
      error?.message ?? "The server returned an unexpected response.",
      error?.request_id,
      error?.details,
    );
  }
  return { data: payload.data as T, meta: payload.meta ?? null };
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  return (await apiPage<T>(path, options)).data;
}
