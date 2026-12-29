import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

/**
 * Refreshes the session cookie and sends signed-out visitors to the login page.
 * This is a convenience, not the security boundary: the API checks every request.
 */
export async function proxy(request: NextRequest) {
  let response = NextResponse.next({ request });
  const supabase = createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
    {
      // Caddy ends the encrypted connection and says here how the visitor came.
      cookieOptions: { secure: request.headers.get("x-forwarded-proto") === "https" },
      global: { fetch: fetchFromServer },
      cookies: {
        getAll: () => request.cookies.getAll(),
        setAll: (cookies) => {
          cookies.forEach(({ name, value }) => request.cookies.set(name, value));
          response = NextResponse.next({ request });
          cookies.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
        },
      },
    },
  );
  const { data } = await supabase.auth.getClaims();
  const signedIn = Boolean(data?.claims);
  const { pathname } = request.nextUrl;

  if (!signedIn && pathname.startsWith("/dashboard")) {
    return redirectTo(request, response, "/login", pathname);
  }
  if (signedIn && pathname === "/login") {
    return redirectTo(request, response, "/dashboard");
  }
  return response;
}

/**
 * In local containers the server reaches Supabase at another address than the browser. Only the request changes:
 * the client keeps the public address, because the name of the session cookie depends on it.
 */
function fetchFromServer(input: RequestInfo | URL, init?: RequestInit) {
  const internal = process.env.CLARO_SUPABASE_SERVER_URL;
  if (!internal || input instanceof Request) return fetch(input, init);
  return fetch(String(input).replace(process.env.NEXT_PUBLIC_SUPABASE_URL!, internal), init);
}

function redirectTo(request: NextRequest, from: NextResponse, pathname: string, next?: string) {
  const url = request.nextUrl.clone();
  url.pathname = pathname;
  url.search = next && next !== "/dashboard" ? `?next=${encodeURIComponent(next)}` : "";
  const redirect = NextResponse.redirect(url);
  from.cookies.getAll().forEach((cookie) => redirect.cookies.set(cookie));
  return redirect;
}

export const config = { matcher: ["/dashboard/:path*", "/login"] };
