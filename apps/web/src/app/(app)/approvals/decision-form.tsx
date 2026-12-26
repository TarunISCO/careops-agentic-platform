"use client";

import { CheckIcon, ChevronRightIcon, XIcon } from "lucide-react";
import { useActionState, useEffect } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { decideApprovalAction } from "@/lib/actions/approvals";

export function DecisionForm({ approvalId, argumentsJson }: { approvalId: string; argumentsJson: string }) {
  const [state, action, pending] = useActionState(decideApprovalAction.bind(null, approvalId), null);

  useEffect(() => {
    if (state?.ok && state.message) toast.success(state.message);
  }, [state]);

  return (
    <form action={action} className="flex flex-col gap-4">
      <input type="hidden" name="original_arguments" value={argumentsJson} />
      <Field>
        <FieldLabel htmlFor={`note-${approvalId}`}>Decision note</FieldLabel>
        <Textarea
          id={`note-${approvalId}`}
          name="note"
          rows={2}
          maxLength={2000}
          placeholder="Optional — context for the agent and the audit trail."
        />
      </Field>
      <Collapsible className="group/edit">
        <CollapsibleTrigger className="flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground">
          <ChevronRightIcon className="size-3.5 transition-transform group-data-[state=open]/edit:rotate-90" />
          Edit arguments before approving
        </CollapsibleTrigger>
        <CollapsibleContent>
          <Field className="mt-2">
            <Textarea
              name="edited_arguments"
              defaultValue={argumentsJson}
              rows={8}
              spellCheck={false}
              className="font-mono text-xs"
              aria-label="Edited arguments (JSON)"
            />
            <FieldDescription>The action runs with these arguments. Edits are recorded in the audit trail.</FieldDescription>
          </Field>
        </CollapsibleContent>
      </Collapsible>
      {state?.error ? (
        <Alert variant="destructive">
          <AlertDescription>{state.error}</AlertDescription>
        </Alert>
      ) : null}
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="submit" name="decision" value="reject" variant="outline" disabled={pending}>
          {pending ? <Spinner /> : <XIcon />}
          Reject
        </Button>
        <Button type="submit" name="decision" value="approve" disabled={pending}>
          {pending ? <Spinner /> : <CheckIcon />}
          Approve &amp; execute
        </Button>
      </div>
    </form>
  );
}
