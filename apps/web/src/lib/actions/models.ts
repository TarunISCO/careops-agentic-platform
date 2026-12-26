"use server";

import { refresh } from "next/cache";
import { unstable_rethrow } from "next/navigation";

import { api, errorMessage } from "@/lib/server/api";
import type { ActionState, LlmTestResult } from "@/lib/types";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const opt = (v: FormDataEntryValue | null) => {
  const s = String(v ?? "").trim();
  return s ? s : null;
};

export async function createConfigAction(_prev: ActionState, formData: FormData): Promise<ActionState> {
  const name = opt(formData.get("name"));
  const provider = opt(formData.get("provider"));
  const model = opt(formData.get("model"));
  if (!name || !provider || !model) return { error: "Name, provider, and model are required." };
  const fallbacks = formData.getAll("fallback_config_ids").map(String).filter((id) => UUID.test(id));
  try {
    await api("/llm/configs", {
      method: "POST",
      json: {
        name,
        provider,
        model,
        api_key: opt(formData.get("api_key")),
        api_base: opt(formData.get("api_base")),
        api_version: opt(formData.get("api_version")),
        is_default: formData.get("is_default") === "on",
        org_wide: formData.get("org_wide") === "on",
        fallback_config_ids: fallbacks,
      },
    });
  } catch (e) {
    unstable_rethrow(e);
    return { error: errorMessage(e) };
  }
  refresh();
  return { ok: true, message: `Saved “${name}”.` };
}

export async function testConfigAction(id: string): Promise<LlmTestResult> {
  if (!UUID.test(id)) return { ok: false, latency_ms: null, model: null, error: "Invalid config." };
  try {
    return await api<LlmTestResult>(`/llm/configs/${id}/test`, { method: "POST" });
  } catch (e) {
    unstable_rethrow(e);
    return { ok: false, latency_ms: null, model: null, error: errorMessage(e) };
  }
}

export async function archiveConfigAction(id: string): Promise<ActionState> {
  if (!UUID.test(id)) return { error: "Invalid config." };
  try {
    await api(`/llm/configs/${id}`, { method: "DELETE" });
  } catch (e) {
    unstable_rethrow(e);
    return { error: errorMessage(e) };
  }
  refresh();
  return { ok: true, message: "Archived. Past runs keep their link; the stored key was destroyed." };
}
