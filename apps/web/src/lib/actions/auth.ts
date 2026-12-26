"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { DEMO_PERSONAS, demoMode, homeFor } from "@/lib/server/auth";
import { REFRESH_COOKIE, apiBaseUrl, clearSession, writeSession, type TokenPair } from "@/lib/session";
import type { ActionState, Me } from "@/lib/types";

/** Only same-origin relative paths are allowed as post-login destinations. */
function safeNext(next: FormDataEntryValue | null): string | null {
  const s = typeof next === "string" ? next : "";
  return s.startsWith("/") && !s.startsWith("//") && !s.startsWith("/\\") && s !== "/login" ? s : null;
}

async function landingFor(accessToken: string): Promise<string> {
  try {
    const res = await fetch(`${apiBaseUrl()}/auth/me`, {
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: "no-store",
    });
    if (res.ok) return homeFor((await res.json()) as Me);
  } catch {
    // fall through to the default workspace page
  }
  return "/runs";
}

export async function loginAction(_: ActionState, form: FormData): Promise<ActionState> {
  let email = String(form.get("email") ?? "").trim();
  let password = String(form.get("password") ?? "");
  const persona = form.get("persona");
  if (persona) {
    // The demo password stays on the server; the browser only names a persona.
    if (!demoMode() || !DEMO_PERSONAS.some((p) => p.email === persona)) return { error: "Demo sign-in is disabled." };
    email = String(persona);
    password = process.env.DEMO_PASSWORD!;
  }
  if (!email || !password) return { error: "Enter your email and password." };

  let pair: TokenPair;
  try {
    const res = await fetch(`${apiBaseUrl()}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
      cache: "no-store",
    });
    if (res.status === 401 || res.status === 422) return { error: "Invalid email or password." };
    if (!res.ok) return { error: "Sign-in is unavailable right now. Please try again." };
    pair = (await res.json()) as TokenPair;
  } catch {
    return { error: "Cannot reach the CareOps API." };
  }
  writeSession(await cookies(), pair);
  redirect(safeNext(form.get("next")) ?? (await landingFor(pair.access_token)));
}

export async function logoutAction(): Promise<void> {
  const jar = await cookies();
  const refreshToken = jar.get(REFRESH_COOKIE)?.value;
  if (refreshToken) {
    await fetch(`${apiBaseUrl()}/auth/logout`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
      cache: "no-store",
    }).catch(() => undefined);
  }
  clearSession(jar);
  redirect("/login");
}
