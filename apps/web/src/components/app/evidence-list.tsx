import { FileTextIcon } from "lucide-react";

import type { Evidence } from "@/lib/types";
import { humanize } from "@/lib/format";

export function EvidenceList({ evidence }: { evidence: Evidence[] }) {
  return (
    <ol className="flex flex-col gap-2">
      {evidence.map((e, i) => (
        <li
          key={`${e.source_type}:${e.source_id}:${i}`}
          id={`evidence-${i + 1}`}
          className="flex scroll-mt-20 gap-3 rounded-2xl border p-3 target:border-primary target:bg-primary/5"
        >
          <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-primary/10 text-xs font-medium text-primary">
            {i + 1}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 text-sm font-medium">
              <FileTextIcon className="size-3.5 text-muted-foreground" />
              {e.title || e.source_id}
            </div>
            <div className="mt-0.5 font-mono text-xs text-muted-foreground">
              {humanize(e.source_type)} · {e.source_id}
            </div>
            {e.snippet ? <p className="mt-2 line-clamp-3 text-xs text-muted-foreground">{e.snippet}</p> : null}
            {e.uri && /^https?:\/\//.test(e.uri) ? (
              <a href={e.uri} target="_blank" rel="noreferrer noopener" className="mt-1 inline-block text-xs text-primary underline underline-offset-4">
                Open source
              </a>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  );
}
