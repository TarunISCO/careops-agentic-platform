import { CpuIcon } from "lucide-react";
import { Suspense } from "react";

import { PageHeader } from "@/components/app/page-header";
import { ToneBadge } from "@/components/app/status-badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/server/api";
import { can, getMe } from "@/lib/server/auth";
import type { LlmConfig, Provider } from "@/lib/types";

import { AddConfigForm } from "./add-config-form";
import { ConfigActions } from "./config-actions";

export const metadata = { title: "Models" };

export default function ModelsPage() {
  return (
    <>
      <PageHeader
        eyebrow="Settings"
        title="Models"
        description="Bring your own model. Configure providers, defaults, and fallback chains — agents fail over automatically and every call is metered for cost and latency."
      />
      <Suspense fallback={<Skeleton className="h-96 w-full rounded-4xl" />}>
        <ModelsView />
      </Suspense>
    </>
  );
}

async function ModelsView() {
  const me = await getMe();
  if (!can(me, "agents:run")) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>Model settings aren&apos;t available for your role</EmptyTitle>
        </EmptyHeader>
      </Empty>
    );
  }
  const [configs, providers] = await Promise.all([
    api<LlmConfig[]>("/llm/configs"),
    api<Provider[]>("/llm/providers"),
  ]);
  const canConfigure = can(me, "llm:configure");
  const providerLabel = new Map(providers.map((p) => [p.id, p.label]));
  const nameById = new Map(configs.map((c) => [c.id, c.name]));

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <div className="flex flex-col gap-4">
        {configs.length === 0 ? (
          <Empty className="border">
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <CpuIcon />
              </EmptyMedia>
              <EmptyTitle>No models configured</EmptyTitle>
              <EmptyDescription>Runs use the server&apos;s built-in default until you add one.</EmptyDescription>
            </EmptyHeader>
          </Empty>
        ) : (
          configs.map((c) => (
            <Card key={c.id}>
              <CardHeader>
                <div className="flex flex-wrap items-center gap-2">
                  <CardTitle>{c.name}</CardTitle>
                  {c.is_default ? <ToneBadge tone="info">Default</ToneBadge> : null}
                  <ToneBadge tone="neutral">{c.org_wide ? "Organization" : "Personal"}</ToneBadge>
                </div>
                <CardDescription>
                  {providerLabel.get(c.provider) ?? c.provider} · <span className="font-mono">{c.model}</span>
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-wrap items-end justify-between gap-4">
                <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
                  {c.api_base ? (
                    <>
                      <dt className="text-muted-foreground">Endpoint</dt>
                      <dd className="truncate font-mono">{c.api_base}</dd>
                    </>
                  ) : null}
                  {c.api_version ? (
                    <>
                      <dt className="text-muted-foreground">API version</dt>
                      <dd className="font-mono">{c.api_version}</dd>
                    </>
                  ) : null}
                  {c.api_key_preview ? (
                    <>
                      <dt className="text-muted-foreground">Key</dt>
                      <dd className="font-mono">{c.api_key_preview}</dd>
                    </>
                  ) : null}
                  {c.fallback_config_ids.length > 0 ? (
                    <>
                      <dt className="text-muted-foreground">Fallbacks</dt>
                      <dd>{c.fallback_config_ids.map((id) => nameById.get(id) ?? "archived config").join(" → ")}</dd>
                    </>
                  ) : null}
                </dl>
                <ConfigActions id={c.id} name={c.name} canArchive={!c.org_wide || canConfigure} />
              </CardContent>
            </Card>
          ))
        )}
      </div>
      <Card className="h-fit">
        <CardHeader>
          <CardTitle>Add a model</CardTitle>
          <CardDescription>Credentials are encrypted at rest and never returned to the browser.</CardDescription>
        </CardHeader>
        <CardContent>
          <AddConfigForm providers={providers} configs={configs} canOrgWide={canConfigure} />
        </CardContent>
      </Card>
    </div>
  );
}
