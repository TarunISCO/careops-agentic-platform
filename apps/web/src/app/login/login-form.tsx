"use client";

import { useActionState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { loginAction } from "@/lib/actions/auth";

type Persona = { email: string; name: string; role: string; hint: string };

export function LoginForm({ next, personas }: { next?: string; personas: readonly Persona[] }) {
  const [state, action, pending] = useActionState(loginAction, null);

  return (
    <div className="flex flex-col gap-6">
      <form action={action} className="flex flex-col gap-5">
        <input type="hidden" name="next" value={next ?? ""} />
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="email">Work email</FieldLabel>
            <Input id="email" name="email" type="email" autoComplete="username" placeholder="you@northwind.health" />
          </Field>
          <Field>
            <FieldLabel htmlFor="password">Password</FieldLabel>
            <Input id="password" name="password" type="password" autoComplete="current-password" />
          </Field>
        </FieldGroup>
        {state?.error ? (
          <Alert variant="destructive">
            <AlertDescription>{state.error}</AlertDescription>
          </Alert>
        ) : null}
        <Button type="submit" size="lg" disabled={pending}>
          {pending ? <Spinner /> : null}
          Sign in
        </Button>
      </form>

      {personas.length > 0 ? (
        <form action={action} className="flex flex-col gap-3">
          <input type="hidden" name="next" value={next ?? ""} />
          <div className="flex items-center gap-3 text-xs text-muted-foreground">
            <span className="h-px flex-1 bg-border" />
            Demo mode · sign in as a persona
            <span className="h-px flex-1 bg-border" />
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {personas.map((p) => (
              <button
                key={p.email}
                type="submit"
                name="persona"
                value={p.email}
                disabled={pending}
                className="group flex flex-col items-start rounded-2xl border bg-card px-4 py-3 text-left transition-colors hover:border-primary/40 hover:bg-accent disabled:opacity-50"
              >
                <span className="text-sm font-medium">
                  {p.name} <span className="text-muted-foreground">· {p.role}</span>
                </span>
                <span className="text-xs text-muted-foreground">{p.hint}</span>
              </button>
            ))}
          </div>
        </form>
      ) : null}
    </div>
  );
}
