import "server-only";

import { cache } from "react";

import { api } from "@/lib/server/api";
import type { Me } from "@/lib/types";

/** Current user, de-duplicated per request. */
export const getMe = cache(() => api<Me>("/auth/me"));

export function can(me: Me, permission: string): boolean {
  return me.permissions.includes(permission);
}

/** First workspace page the user's role can actually use. */
export function homeFor(me: Pick<Me, "permissions">): string {
  if (can(me as Me, "agents:run")) return "/runs";
  if (can(me as Me, "approvals:view")) return "/approvals";
  if (can(me as Me, "audit:read")) return "/audit";
  return "/runs";
}

export const DEMO_PERSONAS = [
  { email: "opsengineer@careops.local", name: "Oren", role: "Ops engineer", hint: "Runs agents, opens tickets" },
  { email: "opsmanager@careops.local", name: "Morgan", role: "Ops manager", hint: "Approves operational actions" },
  { email: "analyst@careops.local", name: "Avery", role: "Analyst", hint: "Read-only insights" },
  { email: "finance@careops.local", name: "Fiona", role: "Finance approver", hint: "Approves financial actions" },
  { email: "auditor@careops.local", name: "Aditi", role: "Auditor", hint: "Audit trail & approval history" },
] as const;

export function demoMode(): boolean {
  return process.env.DEMO_MODE === "true" && Boolean(process.env.DEMO_PASSWORD);
}
