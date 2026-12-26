export type Me = {
  id: string;
  email: string;
  full_name: string;
  roles: string[];
  permissions: string[];
  can_approve: string[];
};

export type Workflow = { id: string; name: string; description: string };

export type RunStatus =
  | "queued"
  | "running"
  | "awaiting_approval"
  | "succeeded"
  | "failed"
  | "cancelled";

export type Evidence = {
  source_type: string;
  source_id: string;
  title?: string | null;
  uri?: string | null;
  snippet?: string | null;
};

export type RunOutput = {
  answer?: string;
  evidence?: Evidence[];
  stop_reason?: string;
  unverified_citations?: string[];
};

export type Run = {
  id: string;
  workflow: string;
  status: RunStatus;
  input: { message?: string } & Record<string, unknown>;
  output: RunOutput | null;
  error: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
  latency_ms: number | null;
  trace_id: string | null;
  created_at: string;
  finished_at: string | null;
};

export type Step = {
  seq: number;
  kind: "llm" | "tool" | string;
  name: string;
  agent: string | null;
  status: string;
  input: Record<string, unknown>;
  output: Record<string, unknown> | null;
  error: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
  latency_ms: number | null;
  attempt: number;
  created_at: string;
};

export type RunDetail = Run & {
  steps: Step[];
  llm_config_id: string | null;
  llm_model: string | null;
  llm_config_archived: boolean;
};

export type ApprovalStatus = "pending" | "approved" | "rejected" | "expired";

export type Approval = {
  id: string;
  run_id: string;
  tool_name: string;
  category: string;
  risk: string;
  arguments: Record<string, unknown>;
  edited_arguments: Record<string, unknown> | null;
  rationale: string | null;
  evidence: Evidence[];
  requested_by: string;
  status: ApprovalStatus;
  decided_by: string | null;
  decision_note: string | null;
  created_at: string;
  decided_at: string | null;
  expires_at: string;
  can_decide: boolean;
};

export type AuditEvent = {
  id: number;
  occurred_at: string;
  actor_type: string;
  actor_id: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  outcome: string;
  run_id: string | null;
  phi_accessed: boolean;
  details: Record<string, unknown>;
  hash: string;
  prev_hash: string;
};

export type AuditVerify = {
  valid: boolean;
  events_checked: number;
  first_broken_id: number | null;
  reason: string | null;
};

export type Provider = {
  id: string;
  label: string;
  requires_api_key: boolean;
  requires_api_base: boolean;
  requires_api_version: boolean;
  model_hint: string;
};

export type LlmConfig = {
  id: string;
  name: string;
  provider: string;
  model: string;
  api_base: string | null;
  api_version: string | null;
  api_key_preview: string | null;
  is_default: boolean;
  org_wide: boolean;
  fallback_config_ids: string[];
};

export type LlmTestResult = {
  ok: boolean;
  latency_ms: number | null;
  model: string | null;
  error: string | null;
};

/** Result shape for Server Actions used with `useActionState`. */
export type ActionState = { ok?: boolean; error?: string; message?: string } | null;
