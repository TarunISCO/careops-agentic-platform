"""Declarative role-based access policy.

Single source of truth for:
  * which permissions each role holds,
  * which roles may approve each category of consequential action,
  * whether a role may see unmasked PHI.

Edit this file to change the policy; everything else (API dependencies, the agent tool
gateway, the UI's capability flags) derives from it.
"""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    ANALYST = "analyst"
    OPS_ENGINEER = "ops_engineer"
    FINANCE_APPROVER = "finance_approver"
    OPS_MANAGER = "ops_manager"  # Clinician / Ops Manager
    AUDITOR = "auditor"


class Permission(StrEnum):
    AGENTS_RUN = "agents:run"
    DATA_QUERY = "data:query"
    PHI_VIEW_UNMASKED = "phi:view_unmasked"
    DOCS_READ = "docs:read"
    DOCS_INGEST = "docs:ingest"
    TICKETS_READ = "tickets:read"
    TICKETS_WRITE = "tickets:write"
    NOTIFICATIONS_SEND = "notifications:send"
    FINANCE_READ = "finance:read"
    FINANCE_DECIDE = "finance:decide"  # approve / reject invoices and claims
    RECORDS_MODIFY = "records:modify"
    INFRA_READ = "infra:read"
    INFRA_OPERATE = "infra:operate"  # restart / scale services
    SCHEDULE_READ = "schedule:read"
    SCHEDULE_WRITE = "schedule:write"
    AUDIT_READ = "audit:read"
    APPROVALS_VIEW = "approvals:view"
    USERS_MANAGE = "users:manage"
    LLM_CONFIGURE = "llm:configure"


class ActionCategory(StrEnum):
    """Categories of consequential actions; each requires human approval."""

    TICKETING = "ticketing"
    NOTIFICATION = "notification"
    FINANCIAL = "financial"
    DATA_MODIFICATION = "data_modification"
    INFRASTRUCTURE = "infrastructure"
    SCHEDULING = "scheduling"


class Risk(StrEnum):
    READ = "read"  # no side effects, runs automatically
    WRITE = "write"  # side effects, human approval required
    CRITICAL = "critical"  # side effects + irreversible/financial; approval + justification


_READ_COMMON = {
    Permission.AGENTS_RUN,
    Permission.DOCS_READ,
    Permission.TICKETS_READ,
    Permission.APPROVALS_VIEW,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.ANALYST: frozenset(
        _READ_COMMON
        | {Permission.DATA_QUERY, Permission.FINANCE_READ, Permission.SCHEDULE_READ, Permission.INFRA_READ}
    ),
    Role.OPS_ENGINEER: frozenset(
        _READ_COMMON
        | {
            Permission.DATA_QUERY,
            Permission.INFRA_READ,
            Permission.INFRA_OPERATE,
            Permission.TICKETS_WRITE,
            Permission.NOTIFICATIONS_SEND,
            Permission.DOCS_INGEST,
        }
    ),
    Role.FINANCE_APPROVER: frozenset(
        _READ_COMMON
        | {
            Permission.DATA_QUERY,
            Permission.FINANCE_READ,
            Permission.FINANCE_DECIDE,
            Permission.TICKETS_WRITE,
            Permission.NOTIFICATIONS_SEND,
            Permission.DOCS_INGEST,
        }
    ),
    Role.OPS_MANAGER: frozenset(
        _READ_COMMON
        | {
            Permission.DATA_QUERY,
            Permission.PHI_VIEW_UNMASKED,
            Permission.SCHEDULE_READ,
            Permission.SCHEDULE_WRITE,
            Permission.RECORDS_MODIFY,
            Permission.TICKETS_WRITE,
            Permission.NOTIFICATIONS_SEND,
            Permission.INFRA_READ,
            Permission.DOCS_INGEST,
        }
    ),
    Role.AUDITOR: frozenset({Permission.AUDIT_READ, Permission.APPROVALS_VIEW, Permission.DOCS_READ}),
}

# Who may approve/reject a pending consequential action, per category.
APPROVER_ROLES: dict[ActionCategory, frozenset[Role]] = {
    ActionCategory.TICKETING: frozenset({Role.ADMIN, Role.OPS_ENGINEER, Role.OPS_MANAGER}),
    ActionCategory.NOTIFICATION: frozenset({Role.ADMIN, Role.OPS_MANAGER}),
    ActionCategory.FINANCIAL: frozenset({Role.ADMIN, Role.FINANCE_APPROVER}),
    ActionCategory.DATA_MODIFICATION: frozenset({Role.ADMIN, Role.OPS_MANAGER}),
    ActionCategory.INFRASTRUCTURE: frozenset({Role.ADMIN, Role.OPS_ENGINEER}),
    ActionCategory.SCHEDULING: frozenset({Role.ADMIN, Role.OPS_MANAGER}),
}

# Separation of duties: the user who triggered an action may not approve it.
ENFORCE_SEPARATION_OF_DUTIES = True


def permissions_for(roles: list[str] | list[Role]) -> frozenset[Permission]:
    perms: set[Permission] = set()
    for r in roles:
        try:
            perms |= ROLE_PERMISSIONS[Role(r)]
        except ValueError:
            continue
    return frozenset(perms)


def has_permission(roles: list[str] | list[Role], permission: Permission) -> bool:
    return permission in permissions_for(roles)


def can_approve(roles: list[str] | list[Role], category: ActionCategory) -> bool:
    allowed = APPROVER_ROLES[category]
    return any(Role(r) in allowed for r in roles if r in Role._value2member_map_)


def can_view_unmasked_phi(roles: list[str] | list[Role]) -> bool:
    return has_permission(roles, Permission.PHI_VIEW_UNMASKED)
