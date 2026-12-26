/**
 * Session cookie helpers shared by `proxy.ts` (token refresh) and server code.
 * Tokens live only in httpOnly cookies; the browser never sees them.
 */

export const ACCESS_COOKIE = "careops_at";
export const REFRESH_COOKIE = "careops_rt";

export type TokenPair = {
  access_token: string;
  refresh_token: string;
  expires_in: number;
};

type CookieOptions = {
  httpOnly?: boolean;
  secure?: boolean;
  sameSite?: "lax" | "strict" | "none";
  path?: string;
  maxAge?: number;
};

type CookieJar = {
  set(name: string, value: string, options?: CookieOptions): unknown;
  delete(name: string): unknown;
};

const REFRESH_MAX_AGE_S = Number(process.env.SESSION_REFRESH_TTL_DAYS ?? 7) * 24 * 60 * 60;
// Refresh slightly before expiry so a request never reaches the API with a just-expired token.
const EXPIRY_SKEW_S = 30;

export function apiBaseUrl(): string {
  return (process.env.CAREOPS_API_URL ?? "http://127.0.0.1:8000/api/v1").replace(/\/$/, "");
}

function cookieOptions(maxAge: number): CookieOptions {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge,
  };
}

export function writeSession(jar: CookieJar, pair: TokenPair): void {
  jar.set(ACCESS_COOKIE, pair.access_token, cookieOptions(pair.expires_in));
  jar.set(REFRESH_COOKIE, pair.refresh_token, cookieOptions(REFRESH_MAX_AGE_S));
}

export function clearSession(jar: CookieJar): void {
  jar.delete(ACCESS_COOKIE);
  jar.delete(REFRESH_COOKIE);
}

/** Reads `exp` without verifying the signature; the API remains the authority. */
export function isAccessTokenFresh(token: string | undefined): boolean {
  if (!token) return false;
  try {
    const payload = JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString("utf8"));
    return typeof payload.exp === "number" && payload.exp - EXPIRY_SKEW_S > Date.now() / 1000;
  } catch {
    return false;
  }
}

// Single-flight: concurrent requests carrying the same refresh token share one API call, and the
// result is briefly memoized so late arrivals reuse it instead of replaying a rotated token.
const inflight = new Map<string, { promise: Promise<TokenPair | null>; expires: number }>();
const MEMO_MS = 10_000;

export function refreshTokens(refreshToken: string): Promise<TokenPair | null> {
  const now = Date.now();
  for (const [key, entry] of inflight) if (entry.expires < now) inflight.delete(key);
  const hit = inflight.get(refreshToken);
  if (hit) return hit.promise;

  const promise = fetch(`${apiBaseUrl()}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
    cache: "no-store",
  })
    .then(async (r) => (r.ok ? ((await r.json()) as TokenPair) : null))
    .catch(() => null);
  inflight.set(refreshToken, { promise, expires: now + MEMO_MS });
  return promise;
}
