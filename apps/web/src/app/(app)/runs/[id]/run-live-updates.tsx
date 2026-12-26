"use client";

import { RadioIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

const TERMINAL = new Set(["succeeded", "failed", "cancelled"]);
const EVENTS = ["snapshot", "step", "approval.requested", "run.status"] as const;
const MAX_RETRIES = 5;

/** Subscribes to run events and re-renders the server page as they arrive. */
export function RunLiveUpdates({ runId }: { runId: string }) {
  const router = useRouter();
  const [state, setState] = useState<"live" | "reconnecting" | "offline">("live");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let source: EventSource | null = null;
    let retries = 0;
    let closed = false;

    const refreshSoon = () => {
      if (timer.current) return;
      timer.current = setTimeout(() => {
        timer.current = null;
        router.refresh();
      }, 400);
    };

    const connect = () => {
      source = new EventSource(`/api/runs/${runId}/events`);
      source.onopen = () => {
        retries = 0;
        setState("live");
      };
      for (const name of EVENTS) {
        source.addEventListener(name, (e) => {
          refreshSoon();
          try {
            const msg = JSON.parse((e as MessageEvent).data);
            const status = name === "snapshot" ? msg.status : msg.data?.status;
            if (name !== "step" && TERMINAL.has(status)) {
              closed = true;
              source?.close();
            }
          } catch {
            // ignore malformed frames; the refresh still reconciles state
          }
        });
      }
      source.onerror = () => {
        source?.close();
        if (closed) return;
        if (retries >= MAX_RETRIES) {
          setState("offline");
          return;
        }
        setState("reconnecting");
        retries += 1;
        setTimeout(connect, Math.min(1000 * 2 ** retries, 15000));
        refreshSoon();
      };
    };

    connect();
    return () => {
      closed = true;
      source?.close();
      if (timer.current) clearTimeout(timer.current);
    };
  }, [runId, router]);

  const label = { live: "Live", reconnecting: "Reconnecting…", offline: "Live updates paused — refresh to retry" }[state];
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground" aria-live="polite">
      <RadioIcon className={state === "live" ? "size-3.5 animate-pulse text-success" : "size-3.5 text-warning"} />
      {label}
    </span>
  );
}
