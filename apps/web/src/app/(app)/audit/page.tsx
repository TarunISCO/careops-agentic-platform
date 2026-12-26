import { ScrollTextIcon, ShieldAlertIcon, ShieldCheckIcon } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { JsonBlock } from "@/components/app/json-block";
import { PageHeader } from "@/components/app/page-header";
import { ToneBadge } from "@/components/app/status-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime, shortId } from "@/lib/format";
import { api } from "@/lib/server/api";
import { can, getMe } from "@/lib/server/auth";
import type { AuditEvent, AuditVerify } from "@/lib/types";

export const metadata = { title: "Audit trail" };

const PAGE = 50;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type SP = Record<string, string | string[] | undefined>;
const str = (v: string | string[] | undefined) => (typeof v === "string" ? v.trim() : "");

export default function AuditPage({ searchParams }: PageProps<"/audit">) {
  return (
    <>
      <PageHeader
        eyebrow="Governance"
        title="Audit trail"
        description="An append-only, hash-chained record of every login, tool call, approval, and configuration change. Tampering with any row breaks the chain."
      />
      <Suspense fallback={<Skeleton className="h-[32rem] w-full rounded-4xl" />}>
        <AuditView searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function AuditView({ searchParams }: { searchParams: Promise<SP> }) {
  const me = await getMe();
  if (!can(me, "audit:read")) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>The audit trail isn&apos;t visible to your role</EmptyTitle>
          <EmptyDescription>Auditors and administrators can review it.</EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  const sp = await searchParams;
  const filters = { action: str(sp.action), run_id: str(sp.run_id), actor_id: str(sp.actor_id) };
  const beforeRaw = Number(str(sp.before_id));
  const before = Number.isInteger(beforeRaw) && beforeRaw > 0 ? beforeRaw : undefined;
  const invalid = Boolean(filters.run_id) && !UUID.test(filters.run_id);

  return (
    <div className="flex flex-col gap-6">
      <Suspense fallback={<Skeleton className="h-20 w-full rounded-4xl" />}>
        <ChainStatus />
      </Suspense>

      <form method="get" className="grid gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]">
        <Input name="action" defaultValue={filters.action} placeholder="Action, e.g. approval.decision" aria-label="Action" />
        <Input name="run_id" defaultValue={filters.run_id} placeholder="Run ID" aria-label="Run ID" className="font-mono" />
        <Input name="actor_id" defaultValue={filters.actor_id} placeholder="Actor ID" aria-label="Actor ID" className="font-mono" />
        <div className="flex gap-2">
          <Button type="submit">Filter</Button>
          {filters.action || filters.run_id || filters.actor_id ? (
            <Button asChild variant="ghost">
              <Link href="/audit">Clear</Link>
            </Button>
          ) : null}
        </div>
      </form>

      {invalid ? (
        <p className="text-sm text-destructive">Run ID must be a full UUID.</p>
      ) : (
        <Events
          query={{
            action: filters.action || undefined,
            run_id: filters.run_id || undefined,
            actor_id: filters.actor_id || undefined,
            before_id: before,
          }}
          isFirstPage={!before}
        />
      )}
    </div>
  );
}

async function ChainStatus() {
  const v = await api<AuditVerify>("/audit/verify");
  return (
    <Card className={v.valid ? "border-success/30 bg-success/5 py-4" : "border-destructive/40 bg-destructive/5 py-4"}>
      <CardContent className="flex items-center gap-3">
        {v.valid ? (
          <ShieldCheckIcon className="size-6 shrink-0 text-success" />
        ) : (
          <ShieldAlertIcon className="size-6 shrink-0 text-destructive" />
        )}
        <div>
          <div className="text-sm font-medium">
            {v.valid ? "Hash chain intact" : `Hash chain broken at event #${v.first_broken_id}`}
          </div>
          <div className="text-xs text-muted-foreground">
            {v.events_checked.toLocaleString("en-US")} events verified{v.reason ? ` · ${v.reason}` : ""}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

const OUTCOME_TONE = { success: "success", denied: "danger", failure: "danger", error: "danger" } as const;

async function Events({ query, isFirstPage }: { query: Record<string, string | number | undefined>; isFirstPage: boolean }) {
  const events = await api<AuditEvent[]>("/audit/events", { query: { ...query, limit: PAGE } });
  if (events.length === 0) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <ScrollTextIcon />
          </EmptyMedia>
          <EmptyTitle>No matching events</EmptyTitle>
        </EmptyHeader>
      </Empty>
    );
  }
  const next = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== undefined && k !== "before_id") next.set(k, String(v));
  next.set("before_id", String(events[events.length - 1].id));
  const newest = new URLSearchParams(next);
  newest.delete("before_id");

  return (
    <div className="flex flex-col gap-3">
      <Card className="gap-0 py-0">
        <ol className="divide-y">
          {events.map((e) => (
            <li key={e.id} className="flex flex-col gap-2 px-5 py-4">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="font-mono text-xs text-muted-foreground">#{e.id}</span>
                <span className="font-mono text-sm font-medium">{e.action}</span>
                <ToneBadge tone={OUTCOME_TONE[e.outcome as keyof typeof OUTCOME_TONE] ?? "neutral"}>{e.outcome}</ToneBadge>
                {e.phi_accessed ? <ToneBadge tone="warning">PHI accessed</ToneBadge> : null}
                <span className="ml-auto text-xs text-muted-foreground tabular-nums">{formatDateTime(e.occurred_at)}</span>
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                <span>
                  {e.actor_type}{" "}
                  <Link href={`/audit?actor_id=${encodeURIComponent(e.actor_id)}`} className="font-mono hover:text-foreground">
                    {UUID.test(e.actor_id) ? shortId(e.actor_id) : e.actor_id}
                  </Link>
                </span>
                {e.resource_type ? (
                  <span>
                    {e.resource_type} <span className="font-mono">{shortId(e.resource_id ?? "", 12)}</span>
                  </span>
                ) : null}
                {e.run_id ? (
                  <Link href={`/audit?run_id=${e.run_id}`} className="hover:text-foreground">
                    run <span className="font-mono">{shortId(e.run_id)}</span>
                  </Link>
                ) : null}
                <span className="font-mono" title={`prev ${e.prev_hash}`}>
                  hash {e.hash.slice(0, 10)}…
                </span>
              </div>
              {Object.keys(e.details ?? {}).length > 0 ? <JsonBlock label="Details" value={e.details} /> : null}
            </li>
          ))}
        </ol>
      </Card>
      <div className="flex justify-between">
        {isFirstPage ? (
          <span />
        ) : (
          <Button asChild variant="ghost" size="sm">
            <Link href={`/audit${newest.size ? `?${newest}` : ""}`}>Newest</Link>
          </Button>
        )}
        {events.length === PAGE ? (
          <Button asChild variant="outline" size="sm">
            <Link href={`/audit?${next}`}>Older</Link>
          </Button>
        ) : null}
      </div>
    </div>
  );
}
