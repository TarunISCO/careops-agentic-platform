import { NextResponse, type NextRequest } from "next/server";

import {
  ACCESS_COOKIE,
  REFRESH_COOKIE,
  clearSession,
  isAccessTokenFresh,
  refreshTokens,
  writeSession,
} from "@/lib/session";

const PUBLIC_PATHS = new Set(["/", "/login"]);

/**
 * Optimistic auth gate + transparent token refresh. Server Components cannot set cookies, so the
 * refresh happens here and the new access token is forwarded on the request for this render.
 * Real authorization is still enforced by the API on every call.
 */
export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const isPublic = PUBLIC_PATHS.has(pathname);
  const isApi = pathname.startsWith("/api/");

  let authed = isAccessTokenFresh(request.cookies.get(ACCESS_COOKIE)?.value);
  let refreshed: Awaited<ReturnType<typeof refreshTokens>> = null;
  const refreshToken = request.cookies.get(REFRESH_COOKIE)?.value;
  if (!authed && refreshToken) {
    refreshed = await refreshTokens(refreshToken);
    if (refreshed) {
      request.cookies.set(ACCESS_COOKIE, refreshed.access_token);
      request.cookies.set(REFRESH_COOKIE, refreshed.refresh_token);
      authed = true;
    }
  }

  let response: NextResponse;
  if (!authed && !isPublic) {
    if (isApi) {
      response = NextResponse.json(
        { error: { code: "unauthenticated", message: "Sign in required" } },
        { status: 401 },
      );
    } else {
      const login = new URL("/login", request.url);
      login.searchParams.set("next", `${pathname}${search}`);
      response = NextResponse.redirect(login);
    }
    clearSession(response.cookies);
    return response;
  }
  if (authed && pathname === "/login") {
    response = NextResponse.redirect(new URL("/runs", request.url));
  } else {
    response = NextResponse.next({ request: { headers: request.headers } });
  }
  if (refreshed) writeSession(response.cookies, refreshed);
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
