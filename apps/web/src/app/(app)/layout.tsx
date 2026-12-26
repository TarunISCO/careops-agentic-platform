import Link from "next/link";
import { Suspense } from "react";

import { Logo } from "@/components/app/logo";
import { NavLinks, type NavGroup } from "@/components/app/nav-links";
import { ThemeToggle } from "@/components/app/theme-toggle";
import { UserMenu } from "@/components/app/user-menu";
import { Separator } from "@/components/ui/separator";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarInset,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/server/api";
import { can, getMe } from "@/lib/server/auth";
import type { Approval } from "@/lib/types";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <SidebarProvider>
      <Sidebar variant="inset" collapsible="icon">
        <SidebarHeader className="px-3 py-3">
          <Link href="/runs" aria-label="CareOps Copilot home">
            <Logo className="group-data-[collapsible=icon]:hidden" />
            <Logo compact className="hidden group-data-[collapsible=icon]:inline-flex" />
          </Link>
        </SidebarHeader>
        <SidebarContent>
          <Suspense fallback={<NavFallback />}>
            <AppNav />
          </Suspense>
        </SidebarContent>
        <SidebarFooter>
          <Suspense fallback={<Skeleton className="h-12 w-full rounded-2xl" />}>
            <CurrentUser />
          </Suspense>
        </SidebarFooter>
        <SidebarRail />
      </Sidebar>
      <SidebarInset>
        <header className="sticky top-0 z-10 flex h-14 shrink-0 items-center gap-2 rounded-t-xl border-b bg-background/80 px-4 backdrop-blur">
          <SidebarTrigger className="-ml-1" />
          <Separator orientation="vertical" className="mr-1 data-[orientation=vertical]:h-4" />
          <span className="text-sm text-muted-foreground">Northwind Health</span>
          <div className="ml-auto flex items-center gap-1">
            <ThemeToggle />
          </div>
        </header>
        <div className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-8">{children}</div>
      </SidebarInset>
    </SidebarProvider>
  );
}

function NavFallback() {
  return (
    <div className="flex flex-col gap-1 p-2">
      {["70%", "55%", "62%", "48%"].map((w) => (
        <div key={w} className="flex h-8 items-center gap-2 px-2">
          <Skeleton className="size-4 rounded-md" />
          <Skeleton className="h-4" style={{ width: w }} />
        </div>
      ))}
    </div>
  );
}

async function AppNav() {
  const me = await getMe();
  const pending = can(me, "approvals:view")
    ? (await api<Approval[]>("/approvals", { query: { status: "pending", limit: 200 } })).length
    : 0;

  const groups: NavGroup[] = [
    {
      label: "Workspace",
      items: [
        can(me, "agents:run") && { href: "/runs", label: "Agent runs", icon: "runs" as const },
        can(me, "approvals:view") && {
          href: "/approvals",
          label: "Approvals",
          icon: "approvals" as const,
          badge: pending,
        },
        can(me, "audit:read") && { href: "/audit", label: "Audit trail", icon: "audit" as const },
      ].filter((x) => !!x),
    },
    {
      label: "Settings",
      items: [can(me, "agents:run") && { href: "/settings/models", label: "Models", icon: "models" as const }].filter(
        (x) => !!x,
      ),
    },
  ];
  return <NavLinks groups={groups.filter((g) => g.items.length > 0)} />;
}

async function CurrentUser() {
  const me = await getMe();
  return <UserMenu name={me.full_name} email={me.email} roles={me.roles} />;
}
