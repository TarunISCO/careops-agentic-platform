"use client";

import { ArrowUpIcon } from "lucide-react";
import { useActionState, useRef, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { createRunAction } from "@/lib/actions/runs";
import type { LlmConfig, Workflow } from "@/lib/types";

export type Example = { label: string; workflow: string; prompt: string };

export function NewRunForm({
  workflows,
  configs,
  examples,
}: {
  workflows: Workflow[];
  configs: LlmConfig[];
  examples: Example[];
}) {
  const [state, action, pending] = useActionState(createRunAction, null);
  const [workflow, setWorkflow] = useState(workflows[0]?.id ?? "");
  const [config, setConfig] = useState("default");
  const textRef = useRef<HTMLTextAreaElement>(null);
  const defaultConfig = configs.find((c) => c.is_default);

  return (
    <Card className="overflow-hidden">
      <CardContent>
        <form action={action} className="flex flex-col gap-4">
          <input type="hidden" name="workflow" value={workflow} />
          <input type="hidden" name="llm_config_id" value={config} />
          <Textarea
            ref={textRef}
            name="message"
            required
            maxLength={4000}
            rows={3}
            placeholder="Ask about operations, investigate an incident, or resolve a document…"
            className="min-h-24 resize-none border-0 bg-transparent px-0 text-base shadow-none focus-visible:ring-0 dark:bg-transparent"
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit();
            }}
          />
          {examples.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {examples.map((ex) => (
                <Button
                  key={ex.label}
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-auto rounded-full py-1 text-xs font-normal text-muted-foreground"
                  onClick={() => {
                    if (textRef.current) textRef.current.value = ex.prompt;
                    if (workflows.some((w) => w.id === ex.workflow)) setWorkflow(ex.workflow);
                    textRef.current?.focus();
                  }}
                >
                  {ex.label}
                </Button>
              ))}
            </div>
          ) : null}
          {state?.error ? (
            <Alert variant="destructive">
              <AlertDescription>{state.error}</AlertDescription>
            </Alert>
          ) : null}
          <div className="flex flex-wrap items-center gap-2 border-t pt-4">
            {workflows.length > 1 ? (
              <Select value={workflow} onValueChange={setWorkflow}>
                <SelectTrigger size="sm" aria-label="Workflow" className="w-auto">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {workflows.map((w) => (
                    <SelectItem key={w.id} value={w.id}>
                      {w.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : null}
            <Select value={config} onValueChange={setConfig}>
              <SelectTrigger size="sm" aria-label="Model" className="w-auto">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="default">
                  Default model{defaultConfig ? ` (${defaultConfig.name})` : ""}
                </SelectItem>
                {configs.map((c) => (
                  <SelectItem key={c.id} value={c.id}>
                    {c.name} · {c.model}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <span className="ml-auto hidden text-xs text-muted-foreground sm:inline">Ctrl + Enter to run</span>
            <Button type="submit" disabled={pending} className="ml-auto sm:ml-0">
              {pending ? <Spinner /> : <ArrowUpIcon />}
              Run agents
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
