import { AlertTriangleIcon, ArrowLeftIcon, BrainCircuitIcon, HandIcon, WrenchIcon } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { Answer } from "@/components/app/answer";
import { EvidenceList } from "@/components/app/evidence-list";
import { JsonBlock } from "@/components/app/json-block";
import { StatusBadge } from "@/components/app/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatCost, formatDateTime, formatMs, formatTokens, humanize, shortId } from "@/lib/format";
import { ApiError, api } from "@/lib/server/api";
import { can, getMe } from "@/lib/server/auth";
import type { Approval, RunDetail, Step } from "@/lib/types";

import { RunLiveUpdates } from "./run-live-updates";

export const metadata = { title: "Run" };

const TERMINAL = new Set(["succeeded", "failed", "cancelled"]);

export default function RunPage({ params }: PageProps<"/runs/[id]">) {
  return (
    <>
      <Button asChild variant="ghost" size="sm" className="mb-4 -ml-2 text-muted-foreground">
        <Link href="/runs">
          <ArrowLeftIcon />
          All runs
        </Link>
      </Button>
      <Suspense fallback={<RunSkeleton />}>
        <RunView params={params} />
      </Suspense>
    </>
  );
}

function RunSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <Skeleton className="h-10 w-2/3" />
      <Skeleton className="h-24 w-full rounded-4xl" />
      <Skeleton className="h-72 w-full rounded-4xl" />
    </div>
  );
}

async function RunView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  let run: RunDetail;
  try {
    run = await api<RunDetail>(`/agents/runs/${encodeURIComponent(id)}`);
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 422)) notFound();
    throw e;
  }
  const me = await getMe();
  const live = !TERMINAL.has(run.status);
  const approvals =
    run.status === "awaiting_approval" && can(me, "approvals:view")
      ? (await api<Approval[]>("/approvals", { query: { status: "pending", limit: 200 } })).filter(
          (a) => a.run_id === run.id,
        )
      : [];
  const evidence = run.output?.evidence ?? [];
  const tokens = run.prompt_tokens + run.completion_tokens;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <StatusBadge status={run.status} />
          <Badge variant="outline">{humanize(run.workflow)}</Badge>
          {live ? <RunLiveUpdates runId={run.id} /> : null}
        </div>
        <h1 className="text-xl font-semibold tracking-tight text-balance">{run.input.message ?? "Agent run"}</h1>
        <p className="mt-1 font-mono text-xs text-muted-foreground">
          {run.id} · started {formatDateTime(run.created_at)}
        </p>
      </div>

      <Card className="py-4">
        <CardContent className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-3 lg:grid-cols-6">
          <Metric label="Latency" value={formatMs(run.latency_ms)} />
          <Metric label="Tokens" value={formatTokens(tokens)} hint={`${run.prompt_tokens} in · ${run.completion_tokens} out`} />
          <Metric label="Cost" value={formatCost(run.cost_usd)} />
          <Metric label="Steps" value={String(run.steps.length)} />
          <Metric
            label="Model"
            value={run.llm_model ?? "—"}
            hint={run.llm_config_archived ? "config archived" : undefined}
            mono
          />
          <Metric label="Trace" value={shortId(run.trace_id, 12)} mono />
        </CardContent>
      </Card>

      {approvals.length > 0 ? (
        <Alert className="border-warning/40 bg-warning/5">
          <HandIcon className="text-warning" />
          <AlertTitle>Waiting for human approval</AlertTitle>
          <AlertDescription>
            <p>
              The agent proposed {approvals.length === 1 ? "a consequential action" : `${approvals.length} actions`}:{" "}
              {approvals.map((a) => humanize(a.tool_name)).join(", ")}. It will resume once a reviewer decides.
            </p>
            <Button asChild size="sm" className="mt-2 no-underline">
              <Link href={`/approvals?run=${run.id}`}>Review approval</Link>
            </Button>
          </AlertDescription>
        </Alert>
      ) : run.status === "awaiting_approval" ? (
        <Alert className="border-warning/40 bg-warning/5">
          <HandIcon className="text-warning" />
          <AlertTitle>Waiting for human approval</AlertTitle>
          <AlertDescription>An authorized reviewer must approve the proposed action before the run continues.</AlertDescription>
        </Alert>
      ) : null}

      {run.error ? (
        <Alert variant="destructive">
          <AlertTriangleIcon />
          <AlertTitle>Run failed</AlertTitle>
          <AlertDescription>{run.error}</AlertDescription>
        </Alert>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="flex min-w-0 flex-col gap-6">
          {run.output?.answer ? (
            <Card>
              <CardHeader>
                <CardTitle>Answer</CardTitle>
                {run.output.stop_reason && run.output.stop_reason !== "completed" ? (
                  <CardDescription>Stopped: {humanize(run.output.stop_reason)}</CardDescription>
                ) : null}
                {run.output.unverified_citations?.length ? (
                  <CardDescription>
                    {run.output.unverified_citations.length} citation
                    {run.output.unverified_citations.length === 1 ? "" : "s"} removed: not backed by collected evidence.
                  </CardDescription>
                ) : null}
              </CardHeader>
              <CardContent>
                <Answer text={run.output.answer} evidence={evidence} />
              </CardContent>
            </Card>
          ) : null}

          <Card>
            <CardHeader>
              <CardTitle>Execution trace</CardTitle>
              <CardDescription>Every model turn and tool call, in order, with inputs and outputs.</CardDescription>
            </CardHeader>
            <CardContent>
              {run.steps.length === 0 ? (
                <p className="text-sm text-muted-foreground">{live ? "Agents are starting…" : "No steps recorded."}</p>
              ) : (
                <ol className="relative flex flex-col gap-4 border-l pl-6">
                  {run.steps.map((s) => (
                    <StepItem key={s.seq} step={s} />
                  ))}
                </ol>
              )}
            </CardContent>
          </Card>
        </div>

        <Card className="h-fit">
          <CardHeader>
            <CardTitle>Evidence</CardTitle>
            <CardDescription>Sources the answer is grounded in.</CardDescription>
          </CardHeader>
          <CardContent>
            {evidence.length > 0 ? (
              <EvidenceList evidence={evidence} />
            ) : (
              <p className="text-sm text-muted-foreground">{live ? "Collected as tools run." : "No sources cited."}</p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function Metric({ label, value, hint, mono }: { label: string; value: string; hint?: string; mono?: boolean }) {
  return (
    <div className="min-w-0">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className={`truncate text-sm font-medium tabular-nums ${mono ? "font-mono" : ""}`} title={value}>
        {value}
      </div>
      {hint ? <div className="truncate text-[11px] text-muted-foreground">{hint}</div> : null}
    </div>
  );
}

function StepItem({ step }: { step: Step }) {
  const isLlm = step.kind === "llm";
  const isRationale = isLlm && step.input.purpose === "rationale";
  const Icon = isLlm ? BrainCircuitIcon : WrenchIcon;
  const out = step.output ?? {};
  const content = isLlm ? (out.content as string | undefined) : undefined;
  const calls = isLlm ? ((out.tool_calls as string[] | undefined) ?? []) : [];
  return (
    <li className="relative">
      <span className="absolute top-0.5 -left-[2.0625rem] flex size-5 items-center justify-center rounded-full border bg-background">
        <Icon className="size-3 text-muted-foreground" />
      </span>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">{isRationale ? "Approval rationale" : isLlm ? "Model" : humanize(step.name)}</span>
        {isLlm ? <span className="font-mono text-xs text-muted-foreground">{step.name}</span> : null}
        <StatusBadge status={step.status} />
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">
          {formatMs(step.latency_ms)}
          {isLlm ? ` · ${formatTokens(step.prompt_tokens + step.completion_tokens)} tok · ${formatCost(step.cost_usd)}` : ""}
          {step.attempt > 1 ? ` · ${step.attempt} attempts` : ""}
        </span>
      </div>
      {content ? <p className="mt-1 line-clamp-4 text-sm whitespace-pre-wrap text-muted-foreground">{content}</p> : null}
      {calls.length > 0 ? (
        <p className="mt-1 text-xs text-muted-foreground">
          Calls: <span className="font-mono">{calls.join(", ")}</span>
        </p>
      ) : null}
      {step.error ? <p className="mt-1 text-xs text-destructive">{step.error}</p> : null}
      {!isLlm ? (
        <div className="mt-2 flex flex-col gap-2">
          {Object.keys(step.input).length > 0 ? <JsonBlock label="Arguments" value={step.input} /> : null}
          {step.output ? <JsonBlock label="Result" value={step.output.result ?? step.output} /> : null}
        </div>
      ) : null}
    </li>
  );
}
