import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, apiPage } from "./client";

const getSession = vi.fn();
vi.mock("@/lib/supabase/client", () => ({ supabaseBrowser: () => ({ auth: { getSession } }) }));

const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

describe("api client", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    getSession.mockResolvedValue({ data: { session: { access_token: "token-1" } } });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockReset();
  });

  it("sends the access token and unwraps the envelope", async () => {
    fetchMock.mockResolvedValue(reply(200, { success: true, data: [1], meta: { page: 1, limit: 25, total: 1 } }));
    expect(await apiPage("/things")).toEqual({ data: [1], meta: { page: 1, limit: 25, total: 1 } });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/things");
    expect(init.headers.get("Authorization")).toBe("Bearer token-1");
  });

  it("does not attach a token to public requests", async () => {
    fetchMock.mockResolvedValue(reply(200, { success: true, data: {} }));
    await api("/join/abc", { anonymous: true });
    expect(fetchMock.mock.calls[0][1].headers.has("Authorization")).toBe(false);
    expect(getSession).not.toHaveBeenCalled();
  });

  it("keeps the code, message and request ID from an error", async () => {
    fetchMock.mockResolvedValue(
      reply(409, { success: false, error: { code: "budget_exceeded", message: "Too much.", request_id: "r1" } }),
    );
    const error = await api("/x").catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: "budget_exceeded", message: "Too much.", requestId: "r1" });
  });

  it("explains a network failure and a non-JSON reply", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("fetch failed"));
    await expect(api("/x")).rejects.toMatchObject({ code: "network_error" });
    fetchMock.mockResolvedValueOnce(new Response("<html>", { status: 502 }));
    await expect(api("/x")).rejects.toMatchObject({ status: 502, code: "unexpected_response" });
  });
});
