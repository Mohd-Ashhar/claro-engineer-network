import { createBrowserClient } from "@supabase/ssr";

/** Used for sign-in only. All application data comes from the API. */
export function supabaseBrowser() {
  return createBrowserClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
    { cookieOptions: { secure: typeof location !== "undefined" && location.protocol === "https:" } },
  );
}
