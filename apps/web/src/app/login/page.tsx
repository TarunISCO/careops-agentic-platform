import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { Logo } from "@/components/app/logo";
import { Skeleton } from "@/components/ui/skeleton";
import { DEMO_PERSONAS, demoMode } from "@/lib/server/auth";

import { LoginForm } from "./login-form";

export const metadata = { title: "Sign in" };

export default function LoginPage({ searchParams }: PageProps<"/login">) {
  return (
    <main className="relative grid min-h-svh place-items-center overflow-hidden px-4 py-12">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(60%_50%_at_50%_0%,color-mix(in_oklch,var(--primary)_14%,transparent),transparent)]"
      />
      <div className="relative w-full max-w-md">
        <Link href="/" className="mb-8 flex justify-center">
          <Logo />
        </Link>
        <div className="rounded-3xl border bg-card p-8 shadow-sm">
          <h1 className="text-xl font-semibold tracking-tight">Sign in to CareOps Copilot</h1>
          <p className="mt-1 mb-6 text-sm text-muted-foreground">Northwind Health operations workspace</p>
          <Suspense fallback={<Skeleton className="h-52 w-full rounded-2xl" />}>
            <LoginFormWithParams searchParams={searchParams} />
          </Suspense>
        </div>
      </div>
    </main>
  );
}

async function LoginFormWithParams({ searchParams }: { searchParams: PageProps<"/login">["searchParams"] }) {
  await connection(); // demo mode is a runtime env flag, never baked in at build time
  const params = await searchParams;
  const next = typeof params.next === "string" ? params.next : undefined;
  return (
    <>
      {params.reason === "expired" ? (
        <p className="mb-4 rounded-2xl bg-warning/12 px-4 py-2 text-sm text-warning">
          Your session expired. Please sign in again.
        </p>
      ) : null}
      <LoginForm next={next} personas={demoMode() ? DEMO_PERSONAS : []} />
    </>
  );
}
