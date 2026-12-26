import { ClipboardCheckIcon, InfoIcon } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { EvidenceList } from "@/components/app/evidence-list";
import { JsonBlock } from "@/components/app/json-block";
import { PageHeader } from "@/components/app/page-header";
import { RiskBadge, StatusBadge } from "@/components/app/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime, humanize, prettyJson, shortId } from "@/lib/format";
import { api } from "@/lib/server/api";
import { can, getMe } from "@/lib/server/auth";
import type { Approval, Me } from "@/lib/types";
import { cn } from "@/lib/utils";

import { DecisionForm } from "./decision-form";

export const metadata = { title: "Approvals" };

const TABS = ["pending", "approved", "rejected", "expired"] as const;
type Tab = (typeof TABS)[number];

export default function ApprovalsPage({ searchParams }: PageProps<"/approvals">) {
  return (
    <>
      <PageHeader
        eyebrow="Governance"
        title="Approvals"
        description="Consequential actions proposed by agents wait here for an authorized human. Approvers can edit arguments before execution; the requester can never approve their own action."
      />
      <Suspense fallback={<Skeleton className="h-96 w-full rounded-4xl" />}>
        <ApprovalsView searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function ApprovalsView({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const tab: Tab = TABS.includes(sp.status as Tab) ? (sp.status as Tab) : "pending";
  const runFilter = typeof sp.run === "string" ? sp.run : undefined;
  const me = await getMe();
  if (!can(me, "approvals:view")) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>Approvals aren&apos;t visible to your role</EmptyTitle>
        </EmptyHeader>
      </Empty>
    );
  }
  const now = serverNow();
  let items = await api<Approval[]>("/approvals", { query: { status: tab, limit: 100 } });
  if (runFilter) items = items.filter((a) => a.run_id === runFilter);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <nav className="inline-flex rounded-full bg-muted p-1" aria-label="Approval status">
          {TABS.map((t) => (
            <Link
              key={t}
              href={t === "pending" ? "/approvals" : `/approvals?status=${t}`}
              aria-current={t === tab ? "page" : undefined}
              className={cn(
                "rounded-full px-3 py-1 text-sm text-muted-foreground transition-colors hover:text-foreground",
                t === tab && "bg-background font-medium text-foreground shadow-sm",
              )}
            >
              {humanize(t)}
            </Link>
          ))}
        </nav>
        {runFilter ? (
          <Badge variant="outline" className="gap-1">
            Run {shortId(runFilter)}
            <Link href={tab === "pending" ? "/approvals" : `/approvals?status=${tab}`} className="ml-1 hover:text-foreground" aria-label="Clear run filter">
              ×
            </Link>
          </Badge>
        ) : null}
      </div>

      {items.length === 0 ? (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <ClipboardCheckIcon />
            </EmptyMedia>
            <EmptyTitle>{tab === "pending" ? "Nothing waiting on you" : `No ${tab} approvals`}</EmptyTitle>
            <EmptyDescription>
              {tab === "pending" ? "When an agent proposes a consequential action, it appears here." : "Decisions show up here once made."}
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        items.map((a) => <ApprovalCard key={a.id} approval={a} me={me} now={now} />)
      )}
    </div>
  );
}

/** Mirrors the API: runs are visible to their owner, or to anyone with audit:read (both need agents:run). */
function canOpenRun(a: Approval, me: Me): boolean {
  return can(me, "agents:run") && (a.requested_by === me.id || can(me, "audit:read"));
}

/** Request-time clock; pending approvals past expires_at are shown as expired. */
function serverNow(): number {
  return Date.now();
}

function blockedReason(a: Approval, me: Me, expired: boolean): string | null {
  if (a.status !== "pending") return null;
  if (expired) return "This request expired before anyone decided. The run will not execute the action.";
  if (a.can_decide) return null;
  if (a.requested_by === me.id) return "Separation of duties: you started this run, so another authorized person must decide.";
  if (!me.can_approve.includes(a.category)) return `Your role can't approve ${humanize(a.category).toLowerCase()} actions.`;
  return "You can't decide this request.";
}

function ApprovalCard({ approval: a, me, now }: { approval: Approval; me: Me; now: number }) {
  const expired = a.status === "pending" && new Date(a.expires_at).getTime() < now;
  const reason = blockedReason(a, me, expired);
  const args = a.edited_arguments ?? a.arguments;
  return (
    <Card id={a.id} className="scroll-mt-20">
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={expired ? "expired" : a.status} />
          <RiskBadge risk={a.risk} />
          <Badge variant="outline">{humanize(a.category)}</Badge>
          <span className="ml-auto text-xs text-muted-foreground">
            {a.status === "pending" ? `Expires ${formatDateTime(a.expires_at)}` : `Decided ${formatDateTime(a.decided_at)}`}
          </span>
        </div>
        <CardTitle className="mt-2 font-mono text-base">{a.tool_name}</CardTitle>
        <CardDescription>
          Requested {formatDateTime(a.created_at)} by {a.requested_by === me.id ? "you" : `user ${shortId(a.requested_by)}`}
          {canOpenRun(a, me) ? (
            <>
              {" · "}
              <Link href={`/runs/${a.run_id}`} className="text-primary underline-offset-4 hover:underline">
                run {shortId(a.run_id)}
              </Link>
            </>
          ) : (
            ` · run ${shortId(a.run_id)}`
          )}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <div>
          <div className="mb-1 text-xs font-medium text-muted-foreground">Agent rationale</div>
          <p className="rounded-2xl bg-muted/60 p-3 text-sm">{a.rationale || "No rationale recorded."}</p>
        </div>
        <JsonBlock
          label={a.edited_arguments ? "Arguments (edited by approver)" : "Arguments"}
          value={args}
          defaultOpen={a.status === "pending"}
        />
        {a.edited_arguments ? <JsonBlock label="Original arguments" value={a.arguments} /> : null}
        {a.evidence.length > 0 ? (
          <div>
            <div className="mb-2 text-xs font-medium text-muted-foreground">Supporting evidence</div>
            <EvidenceList evidence={a.evidence} />
          </div>
        ) : null}
        {a.decision_note ? (
          <div>
            <div className="mb-1 text-xs font-medium text-muted-foreground">Decision note</div>
            <p className="text-sm">{a.decision_note}</p>
          </div>
        ) : null}
        {a.can_decide && !expired ? (
          <div className="border-t pt-5">
            <DecisionForm approvalId={a.id} argumentsJson={prettyJson(a.arguments)} />
          </div>
        ) : reason ? (
          <p className="flex items-start gap-2 border-t pt-4 text-sm text-muted-foreground">
            <InfoIcon className="mt-0.5 size-4 shrink-0" />
            {reason}
          </p>
        ) : null}
        {a.status === "pending" && !a.can_decide && canOpenRun(a, me) ? (
          <Button asChild variant="outline" size="sm" className="self-start">
            <Link href={`/runs/${a.run_id}`}>View run</Link>
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}
