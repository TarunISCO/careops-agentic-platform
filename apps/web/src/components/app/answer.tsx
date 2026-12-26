import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { Evidence } from "@/lib/types";

const CITE = /\[([a-z_]+):([^\]\s]+)\]/gi;

/** Rewrites inline `[source_type:source_id]` citations into numbered links to the evidence list. */
export function linkCitations(text: string, evidence: Evidence[]): string {
  const index = new Map(evidence.map((e, i) => [`${e.source_type}:${e.source_id}`.toLowerCase(), i + 1]));
  return text.replace(CITE, (match, type: string, id: string) => {
    const n = index.get(`${type}:${id}`.toLowerCase());
    return n ? `[[${n}]](#evidence-${n})` : match;
  });
}

export function Answer({ text, evidence }: { text: string; evidence: Evidence[] }) {
  return (
    <div className="prose-answer text-sm leading-7">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) =>
            href?.startsWith("#evidence-") ? (
              <a
                href={href}
                className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded-md bg-primary/10 px-1 align-baseline text-[11px] font-medium text-primary no-underline hover:bg-primary/20"
              >
                {String(children).replace(/[[\]]/g, "")}
              </a>
            ) : (
              <a href={href} target="_blank" rel="noreferrer noopener" className="text-primary underline underline-offset-4">
                {children}
              </a>
            ),
          table: ({ children }) => (
            <div className="my-4 overflow-x-auto rounded-xl border">
              <table className="w-full text-left text-sm">{children}</table>
            </div>
          ),
          th: ({ children }) => <th className="border-b bg-muted/50 px-3 py-2 font-medium">{children}</th>,
          td: ({ children }) => <td className="border-b px-3 py-2 tabular-nums last:border-b-0">{children}</td>,
          code: ({ children }) => (
            <code className="rounded-md bg-muted px-1.5 py-0.5 font-mono text-[0.85em]">{children}</code>
          ),
          pre: ({ children }) => (
            <pre className="my-3 overflow-x-auto rounded-xl bg-muted p-4 font-mono text-xs [&_code]:bg-transparent [&_code]:p-0">
              {children}
            </pre>
          ),
          ul: ({ children }) => <ul className="my-3 list-disc space-y-1 pl-5">{children}</ul>,
          ol: ({ children }) => <ol className="my-3 list-decimal space-y-1 pl-5">{children}</ol>,
          h1: ({ children }) => <h3 className="mt-5 mb-2 text-base font-semibold">{children}</h3>,
          h2: ({ children }) => <h3 className="mt-5 mb-2 text-base font-semibold">{children}</h3>,
          h3: ({ children }) => <h4 className="mt-4 mb-2 font-semibold">{children}</h4>,
          p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
        }}
      >
        {linkCitations(text, evidence)}
      </ReactMarkdown>
    </div>
  );
}
