import {
  ArrowRightIcon,
  BadgeCheckIcon,
  CircleDollarSignIcon,
  DatabaseZapIcon,
  FileSearchIcon,
  FlaskConicalIcon,
  HandIcon,
  KeyRoundIcon,
  NetworkIcon,
  RotateCcwIcon,
  ScrollTextIcon,
  WaypointsIcon,
} from "lucide-react";
import Link from "next/link";

import { Logo } from "@/components/app/logo";
import { ThemeToggle } from "@/components/app/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const WORKFLOWS = [
  {
    icon: DatabaseZapIcon,
    title: "Agentic Text-to-SQL",
    body: "Ask operational questions in plain language. Agents plan, write guarded read-only SQL, check their results, and return insights with the exact queries cited.",
  },
  {
    icon: NetworkIcon,
    title: "Multi-agent root-cause analysis",
    body: "Specialist agents correlate metrics, incidents, staffing, and supply data to explain why something happened — then propose a fix for a human to approve.",
  },
  {
    icon: FileSearchIcon,
    title: "Document intelligence",
    body: "Contracts, invoices, SOPs, and runbooks become grounded evidence. Agents reconcile documents against data and resolve exceptions end-to-end.",
  },
];

const CONTROLS = [
  { icon: HandIcon, title: "Human approval", body: "Consequential actions pause for an authorized reviewer, who can edit arguments before execution." },
  { icon: KeyRoundIcon, title: "Role-based tool access", body: "Every tool is permission-checked per role, with separation of duties on approvals." },
  { icon: ScrollTextIcon, title: "Tamper-evident audit", body: "A hash-chained trail of every login, tool call, decision, and config change." },
  { icon: BadgeCheckIcon, title: "Evidence & citations", body: "Answers link each claim to the rows, documents, and queries it came from." },
  { icon: CircleDollarSignIcon, title: "Cost & latency", body: "Tokens, spend, and latency are metered per step, per run, and per model." },
  { icon: RotateCcwIcon, title: "Failure recovery", body: "Retries, model fallbacks, and durable checkpoints let runs resume after a crash." },
  { icon: FlaskConicalIcon, title: "Evaluation datasets", body: "Planted ground-truth scenarios keep accuracy measurable as models change." },
  { icon: WaypointsIcon, title: "Full tracing", body: "One trace per run across model turns, tools, approvals, and resumptions." },
];

const STACK = ["Next.js", "FastAPI", "LangGraph", "MCP", "PostgreSQL", "Langfuse", "DeepEval", "Docker"];

export default function LandingPage() {
  return (
    <div className="relative min-h-svh overflow-hidden">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-x-0 -top-40 -z-10 h-[36rem] bg-[radial-gradient(60%_60%_at_50%_0%,color-mix(in_oklch,var(--primary)_18%,transparent),transparent)]"
      />
      <header className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
        <Logo />
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <Button asChild size="sm">
            <Link href="/login">Sign in</Link>
          </Button>
        </div>
      </header>

      <main>
        <section className="mx-auto max-w-4xl px-6 pt-20 pb-24 text-center">
          <Badge variant="outline" className="mb-6 gap-1.5 rounded-full px-3 py-1 text-xs font-normal">
            <span className="size-1.5 rounded-full bg-success" />
            Enterprise agentic operations platform
          </Badge>
          <h1 className="text-4xl font-semibold tracking-tight text-balance sm:text-6xl">
            AI agents that investigate, act, and{" "}
            <span className="bg-gradient-to-r from-primary to-chart-2 bg-clip-text text-transparent">prove their work</span>
          </h1>
          <p className="mx-auto mt-6 max-w-2xl text-lg text-pretty text-muted-foreground">
            CareOps Copilot runs a healthcare operator&apos;s day-to-day analysis and resolution work with multiple cooperating
            agents — governed by human approval, role-based permissions, and an audit trail you can verify.
          </p>
          <div className="mt-10 flex flex-wrap justify-center gap-3">
            <Button asChild size="lg">
              <Link href="/login">
                Open the console
                <ArrowRightIcon />
              </Link>
            </Button>
            <Button asChild size="lg" variant="outline">
              <a href="#governance">See the controls</a>
            </Button>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 pb-24">
          <h2 className="mb-2 text-center text-sm font-medium text-primary">Three workflows</h2>
          <p className="mx-auto mb-10 max-w-xl text-center text-2xl font-semibold tracking-tight text-balance">
            From a question to a verified resolution
          </p>
          <div className="grid gap-4 md:grid-cols-3">
            {WORKFLOWS.map((w) => (
              <Card key={w.title}>
                <CardHeader>
                  <div className="mb-3 grid size-10 place-items-center rounded-2xl bg-primary/10 text-primary">
                    <w.icon className="size-5" />
                  </div>
                  <CardTitle>{w.title}</CardTitle>
                  <CardDescription className="leading-6">{w.body}</CardDescription>
                </CardHeader>
              </Card>
            ))}
          </div>
        </section>

        <section id="governance" className="scroll-mt-16 border-y bg-muted/30">
          <div className="mx-auto max-w-6xl px-6 py-24">
            <h2 className="mb-2 text-center text-sm font-medium text-primary">Production-grade by default</h2>
            <p className="mx-auto mb-12 max-w-xl text-center text-2xl font-semibold tracking-tight text-balance">
              Autonomy with accountability built in
            </p>
            <div className="grid gap-x-8 gap-y-10 sm:grid-cols-2 lg:grid-cols-4">
              {CONTROLS.map((c) => (
                <div key={c.title}>
                  <c.icon className="mb-3 size-5 text-primary" />
                  <h3 className="font-medium">{c.title}</h3>
                  <p className="mt-1 text-sm leading-6 text-muted-foreground">{c.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 py-20">
          <Card className="bg-gradient-to-br from-primary/5 to-transparent">
            <CardContent className="flex flex-col items-center gap-6 py-6 text-center">
              <p className="text-sm text-muted-foreground">Built on an open, observable stack</p>
              <div className="flex flex-wrap justify-center gap-2">
                {STACK.map((s) => (
                  <Badge key={s} variant="secondary" className="rounded-full px-3 py-1 font-normal">
                    {s}
                  </Badge>
                ))}
              </div>
            </CardContent>
          </Card>
        </section>
      </main>

      <footer className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-6 pb-10 text-xs text-muted-foreground">
        <span>CareOps Copilot · Northwind Health is a fictional organization; all data is synthetic.</span>
        <span>A portfolio project by Tarun</span>
      </footer>
    </div>
  );
}
