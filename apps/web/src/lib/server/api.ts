import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { ACCESS_COOKIE, apiBaseUrl } from "@/lib/session";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null = null,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;
type ApiInit = Omit<RequestInit, "body"> & { query?: Query; json?: unknown };

async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    const e = body?.error;
    if (e?.message) return new ApiError(res.status, e.code ?? "error", e.message, e.request_id, e.details);
    // FastAPI request-validation errors
    if (Array.isArray(body?.detail)) {
      const msg = body.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join("; ");
      return new ApiError(res.status, "validation_error", msg || "Invalid request");
    }
  } catch {
    // non-JSON body
  }
  return new ApiError(res.status, "error", `Request failed (${res.status})`);
}

/** Calls the CareOps API as the signed-in user. Redirects to /login when the session is gone. */
export async function apiFetch(path: string, init: ApiInit = {}): Promise<Response> {
  const token = (await cookies()).get(ACCESS_COOKIE)?.value;
  if (!token) redirect("/login");

  const url = new URL(apiBaseUrl() + path);
  const { query, json, headers, ...rest } = init;
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  }
  const res = await fetch(url, {
    ...rest,
    headers: {
      Accept: "application/json",
      ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
      ...headers,
      Authorization: `Bearer ${token}`,
    },
    body: json !== undefined ? JSON.stringify(json) : undefined,
    cache: "no-store",
  });
  if (res.status === 401) redirect("/login?reason=expired");
  return res;
}

export async function api<T>(path: string, init: ApiInit = {}): Promise<T> {
  const res = await apiFetch(path, init);
  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  return "Something went wrong. Please try again.";
}
