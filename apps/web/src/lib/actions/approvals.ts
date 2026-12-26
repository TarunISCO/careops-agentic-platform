"use server";

import { refresh } from "next/cache";
import { unstable_rethrow } from "next/navigation";

import { api, errorMessage } from "@/lib/server/api";
import type { ActionState } from "@/lib/types";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function decideApprovalAction(
  approvalId: string,
  _prev: ActionState,
  formData: FormData,
): Promise<ActionState> {
  if (!UUID.test(approvalId)) return { error: "Invalid approval." };
  const decision = formData.get("decision");
  if (decision !== "approve" && decision !== "reject") return { error: "Choose approve or reject." };
  const note = String(formData.get("note") ?? "").trim();
  if (note.length > 2000) return { error: "Keep the note under 2,000 characters." };

  let edited: Record<string, unknown> | undefined;
  const rawEdited = String(formData.get("edited_arguments") ?? "").trim();
  const original = String(formData.get("original_arguments") ?? "").trim();
  if (decision === "approve" && rawEdited && rawEdited !== original) {
    try {
      const parsed: unknown = JSON.parse(rawEdited);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        return { error: "Edited arguments must be a JSON object." };
      }
      edited = parsed as Record<string, unknown>;
    } catch {
      return { error: "Edited arguments are not valid JSON." };
    }
  }

  try {
    await api(`/approvals/${approvalId}/decision`, {
      method: "POST",
      json: { decision, note: note || null, ...(edited ? { edited_arguments: edited } : {}) },
    });
  } catch (e) {
    unstable_rethrow(e);
    return { error: errorMessage(e) };
  }
  refresh();
  return { ok: true, message: decision === "approve" ? "Approved — the run is resuming." : "Rejected — the agent was told why." };
}
