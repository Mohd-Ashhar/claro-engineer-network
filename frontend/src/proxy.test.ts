import { NextRequest } from "next/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { proxy } from "./proxy";

const PUBLIC = "http://127.0.0.1:55321";
const session = {
  // Not a real token. Its signature is checked against the keys that the mocked request returns.
  access_token: [
    { alg: "ES256", kid: "k1", typ: "JWT" },
    { sub: "u1", exp: 4102444800, iss: `${PUBLIC}/auth/v1`, role: "authenticated" },
  ]
    .map((part) => Buffer.from(JSON.stringify(part)).toString("base64url"))
    .concat("c2lnbmF0dXJl")
    .join("."),
  refresh_token: "r",
  expires_at: 4102444800,
  expires_in: 3600,
  token_type: "bearer",
  user: { id: "u1" },
};
const fetched = vi.fn();

const encoded = (value: object) => Buffer.from(JSON.stringify(value)).toString("base64url");

const visit = (path: string, signedIn = false, more: Record<string, string> = {}, user: object = session) =>
  proxy(
    new NextRequest(`http://localhost:3100${path}`, {
      headers: signedIn ? { ...more, cookie: `sb-127-auth-token=base64-${encoded(user)}` } : more,
    }),
  );

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", PUBLIC);
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "test-key");
  fetched.mockReset().mockImplementation(() => Promise.resolve(Response.json({ keys: [] })));
  vi.stubGlobal("fetch", fetched);
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

it("sends signed-out visitors to the login page and back afterwards", async () => {
  const reply = await visit("/dashboard/campaigns");
  expect(reply.headers.get("location")).toBe("http://localhost:3100/login?next=%2Fdashboard%2Fcampaigns");
  expect((await visit("/login")).headers.get("location")).toBeNull();
});

it("asks Supabase at the address that the server can reach", async () => {
  await visit("/dashboard", true);
  expect(String(fetched.mock.calls[0][0])).toMatch(/^http:\/\/127\.0\.0\.1:55321\/auth\/v1\//);
  fetched.mockClear();
  vi.stubEnv("CLARO_SUPABASE_SERVER_URL", "http://supabase.internal:55321");
  await visit("/dashboard", true);
  expect(fetched).toHaveBeenCalled();
  for (const [url] of fetched.mock.calls) expect(String(url)).toMatch(/^http:\/\/supabase\.internal:55321\/auth\/v1\//);
});

it("marks a renewed session cookie as secure when the visitor came over HTTPS", async () => {
  fetched.mockImplementation(() => Promise.resolve(Response.json(session)));
  const expired = { ...session, expires_at: 1 };
  const cookie = async (protocol: string) =>
    (await visit("/dashboard", true, { "x-forwarded-proto": protocol }, expired)).headers.get("set-cookie");
  expect(await cookie("https")).toMatch(/sb-127-auth-token=.*; Secure/);
  expect(await cookie("http")).toMatch(/sb-127-auth-token=(?!.*Secure)/);
});
