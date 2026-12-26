"use client";

import { PlusIcon } from "lucide-react";
import { useActionState, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { createConfigAction } from "@/lib/actions/models";
import type { LlmConfig, Provider } from "@/lib/types";

export function AddConfigForm({
  providers,
  configs,
  canOrgWide,
}: {
  providers: Provider[];
  configs: LlmConfig[];
  canOrgWide: boolean;
}) {
  const [state, action, pending] = useActionState(createConfigAction, null);
  const [providerId, setProviderId] = useState(providers[0]?.id ?? "");
  const formRef = useRef<HTMLFormElement>(null);
  const provider = providers.find((p) => p.id === providerId);

  useEffect(() => {
    if (state?.ok) {
      toast.success(state.message);
      formRef.current?.reset();
    }
  }, [state]);

  return (
    <form ref={formRef} action={action}>
      <input type="hidden" name="provider" value={providerId} />
      <FieldGroup>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field>
            <FieldLabel htmlFor="cfg-name">Display name</FieldLabel>
            <Input id="cfg-name" name="name" required maxLength={100} placeholder="e.g. Azure GPT prod" />
          </Field>
          <Field>
            <FieldLabel>Provider</FieldLabel>
            <Select value={providerId} onValueChange={setProviderId}>
              <SelectTrigger aria-label="Provider" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {providers.map((p) => (
                  <SelectItem key={p.id} value={p.id}>
                    {p.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <Field className="sm:col-span-2">
            <FieldLabel htmlFor="cfg-model">Model</FieldLabel>
            <Input id="cfg-model" name="model" required maxLength={200} placeholder={provider?.model_hint} className="font-mono" />
          </Field>
          {provider?.requires_api_key ? (
            <Field className="sm:col-span-2">
              <FieldLabel htmlFor="cfg-key">API key</FieldLabel>
              <Input id="cfg-key" name="api_key" type="password" required maxLength={500} autoComplete="off" />
              <FieldDescription>Encrypted at rest; only a masked preview is ever shown again.</FieldDescription>
            </Field>
          ) : null}
          {provider?.requires_api_base ? (
            <Field>
              <FieldLabel htmlFor="cfg-base">API base URL</FieldLabel>
              <Input id="cfg-base" name="api_base" type="url" required maxLength={500} placeholder="https://…" />
            </Field>
          ) : null}
          {provider?.requires_api_version ? (
            <Field>
              <FieldLabel htmlFor="cfg-version">API version</FieldLabel>
              <Input id="cfg-version" name="api_version" required maxLength={50} placeholder="2024-10-21" />
            </Field>
          ) : null}
        </div>

        {configs.length > 0 ? (
          <FieldSet>
            <FieldLegend variant="label">Fallbacks</FieldLegend>
            <FieldDescription>Tried in order if this model fails or times out.</FieldDescription>
            <div className="flex flex-col gap-2">
              {configs.map((c) => (
                <Field key={c.id} orientation="horizontal">
                  <Checkbox id={`fb-${c.id}`} name="fallback_config_ids" value={c.id} />
                  <FieldLabel htmlFor={`fb-${c.id}`} className="font-normal">
                    {c.name} <span className="font-mono text-xs text-muted-foreground">{c.model}</span>
                  </FieldLabel>
                </Field>
              ))}
            </div>
          </FieldSet>
        ) : null}

        <div className="flex flex-col gap-3">
          <Field orientation="horizontal">
            <Switch id="cfg-default" name="is_default" />
            <FieldLabel htmlFor="cfg-default" className="font-normal">
              Make default {canOrgWide ? "(for you, or for everyone when shared)" : "for my runs"}
            </FieldLabel>
          </Field>
          {canOrgWide ? (
            <Field orientation="horizontal">
              <Switch id="cfg-org" name="org_wide" />
              <FieldLabel htmlFor="cfg-org" className="font-normal">
                Share with the whole organization
              </FieldLabel>
            </Field>
          ) : null}
        </div>

        {state?.error ? (
          <Alert variant="destructive">
            <AlertDescription>{state.error}</AlertDescription>
          </Alert>
        ) : null}
        <Button type="submit" disabled={pending} className="self-start">
          {pending ? <Spinner /> : <PlusIcon />}
          Add model
        </Button>
      </FieldGroup>
    </form>
  );
}
