"use server";

import { redirect, unstable_rethrow } from "next/navigation";

import { api, errorMessage } from "@/lib/server/api";
import type { ActionState, Run } from "@/lib/types";

export async function createRunAction(_prev: ActionState, formData: FormData): Promise<ActionState> {
  const message = String(formData.get("message") ?? "").trim();
  const workflow = String(formData.get("workflow") ?? "").trim();
  const llmConfigId = String(formData.get("llm_config_id") ?? "").trim();
  if (!message) return { error: "Describe what you want the agents to do." };
  if (message.length > 4000) return { error: "Keep the request under 4,000 characters." };

  let run: Run;
  try {
    run = await api<Run>("/agents/runs", {
      method: "POST",
      json: {
        message,
        ...(workflow ? { workflow } : {}),
        ...(llmConfigId && llmConfigId !== "default" ? { llm_config_id: llmConfigId } : {}),
      },
    });
  } catch (e) {
    unstable_rethrow(e);
    return { error: errorMessage(e) };
  }
  redirect(`/runs/${run.id}`);
}
