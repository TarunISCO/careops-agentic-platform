import { BotIcon } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { PageHeader } from "@/components/app/page-header";
import { StatusBadge } from "@/components/app/status-badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatCost, formatDateTime, formatMs, formatTokens, humanize } from "@/lib/format";
import { api } from "@/lib/server/api";
import { can, getMe } from "@/lib/server/auth";
import type { LlmConfig, Run, Workflow } from "@/lib/types";

import { type Example, NewRunForm } from "./new-run-form";

export const metadata = { title: "Agent runs" };

const EXAMPLES: Example[] = [
  {
    label: "Denial trends by payer",
    workflow: "ops_assistant",
    prompt: "Which payers had the highest claim denial rate in Q4 2026, and what are the top denial reasons for each?",
  },
  {
    label: "ED wait-time spike",
    workflow: "ops_assistant",
    prompt: "ED wait times at our Arizona flagship spiked in October 2026. Investigate the root cause and open a ticket for the owning team.",
  },
  {
    label: "IV set stockouts",
    workflow: "ops_assistant",
    prompt: "Why did we keep running out of IV infusion sets in Texas and Florida last summer? Cite the evidence.",
  },
  {
    label: "Invoice price variance",
    workflow: "ops_assistant",
    prompt: "Are any vendors invoicing above the PO price? Quantify the variance and recommend next steps.",
  },
];

export default function RunsPage() {
  return (
    <>
      <PageHeader
        eyebrow="Workspace"
        title="Agent runs"
        description="Ask a question or hand off an operational task. Agents query data, investigate, and request approval before any consequential action."
      />
      <Suspense fallback={<Skeleton className="h-52 w-full rounded-4xl" />}>
        <Composer />
      </Suspense>
      <Suspense fallback={<Skeleton className="mt-10 h-64 w-full rounded-4xl" />}>
        <RecentRuns />
      </Suspense>
    </>
  );
}

async function Composer() {
  const me = await getMe();
  if (!can(me, "agents:run")) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>Running agents isn&apos;t part of your role</EmptyTitle>
          <EmptyDescription>You can still review what agents did and what humans decided.</EmptyDescription>
        </EmptyHeader>
        <EmptyContent className="flex-row justify-center">
          {can(me, "approvals:view") ? (
            <Button asChild variant="outline" size="sm">
              <Link href="/approvals">Approvals</Link>
            </Button>
          ) : null}
          {can(me, "audit:read") ? (
            <Button asChild size="sm">
              <Link href="/audit">Audit trail</Link>
            </Button>
          ) : null}
        </EmptyContent>
      </Empty>
    );
  }
  const [workflows, configs] = await Promise.all([
    api<Workflow[]>("/agents/workflows"),
    api<LlmConfig[]>("/llm/configs"),
  ]);
  return <NewRunForm workflows={workflows} configs={configs} examples={EXAMPLES} />;
}

async function RecentRuns() {
  const me = await getMe();
  if (!can(me, "agents:run")) return null;
  const runs = await api<Run[]>("/agents/runs", { query: { limit: 50 } });
  return (
    <section className="mt-10">
      <h2 className="mb-3 text-sm font-medium text-muted-foreground">Recent runs</h2>
      <RunsTable runs={runs} />
    </section>
  );
}

function RunsTable({ runs }: { runs: Run[] }) {
  if (runs.length === 0) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <BotIcon />
          </EmptyMedia>
          <EmptyTitle>No runs yet</EmptyTitle>
          <EmptyDescription>Start one above. Every step, tool call, and approval is recorded.</EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  return (
    <Card className="py-0">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="pl-6">Request</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Latency</TableHead>
            <TableHead className="text-right">Tokens</TableHead>
            <TableHead className="text-right">Cost</TableHead>
            <TableHead className="pr-6 text-right">Started</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {runs.map((r) => (
            <TableRow key={r.id} className="relative">
              <TableCell className="max-w-md pl-6">
                <Link href={`/runs/${r.id}`} className="after:absolute after:inset-0">
                  <div className="truncate font-medium">{r.input.message ?? "(no message)"}</div>
                </Link>
                <div className="text-xs text-muted-foreground">{humanize(r.workflow)}</div>
              </TableCell>
              <TableCell>
                <StatusBadge status={r.status} />
              </TableCell>
              <TableCell className="text-right tabular-nums">{formatMs(r.latency_ms)}</TableCell>
              <TableCell className="text-right tabular-nums">
                {formatTokens(r.prompt_tokens + r.completion_tokens)}
              </TableCell>
              <TableCell className="text-right tabular-nums">{formatCost(r.cost_usd)}</TableCell>
              <TableCell className="pr-6 text-right text-muted-foreground tabular-nums">
                {formatDateTime(r.created_at)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  );
}
