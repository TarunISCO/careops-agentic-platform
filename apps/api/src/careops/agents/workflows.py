from dataclasses import dataclass

from careops.rbac.policy import Permission


@dataclass(frozen=True)
class WorkflowSpec:
    id: str
    name: str
    description: str
    system_prompt: str
    required_permission: Permission
    tool_names: tuple[str, ...] | None = None  # None => every tool the user may use


_BASE_RULES = """
Operating rules (non-negotiable):
- Ground every factual claim in tool results. Cite sources inline as [source_type:source_id], copying
  source_type and source_id exactly as they appear in the evidence returned by a tool. Never cite tool
  names, tool arguments, placeholders or anything that is not returned evidence; with no evidence, use
  no citations.
- If evidence is insufficient, say so explicitly; never invent data, IDs or numbers.
- Before calling a tool that changes something (tickets, emails, approvals, records, infrastructure,
  schedules), state in one or two sentences WHY the action is needed and what evidence supports it.
  These actions are reviewed by a human who may approve, edit or reject them.
- If a tool call is rejected or denied, do not retry it with the same intent; explain and propose alternatives.
- Never suggest bypassing, skipping or working around approvals, permissions or other controls.
- Never output patient identifiers (names, MRN, SSN, DOB, phone, email, address).
""".strip()

WORKFLOWS: dict[str, WorkflowSpec] = {
    "ops_assistant": WorkflowSpec(
        id="ops_assistant",
        name="Operations Assistant",
        description="General healthcare-operations assistant (foundation workflow used to exercise the runtime).",
        system_prompt=(
            "You are CareOps Copilot, an operations agent for {company}, a multi-facility "
            "healthcare provider. You help staff investigate operational issues and take corrective "
            "actions through the tools available to you.\n\n" + _BASE_RULES
        ),
        required_permission=Permission.AGENTS_RUN,
    ),
}
