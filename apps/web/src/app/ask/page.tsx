"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { RichText } from "@/components/RichText";
import { Badge, Button, Empty, ErrorNote, Input, Loading, Notice, StatusBadge } from "@/components/ui";
import { apiFetch, send } from "@/lib/api";
import { useUrlState } from "@/lib/url";

function linkTo(r: any): string {
  if (r.type === "document") return `/knowledge?tab=files&id=${r.id}`;
  if (r.type === "task") return `/tasks?id=${r.id}`;
  if (r.type === "session") return "/knowledge?tab=sessions";
  return `/knowledge?id=${r.id}`;
}

export default function AskPage() {
  const { workspaceId, projectId } = useAppContext();
  const [params, setUrl] = useUrlState();
  const question = params.get("q") || "";
  const [text, setText] = useState(question);
  const [raw, setRaw] = useState(false);
  useEffect(() => setText(question), [question]);

  const q = useQuery({
    queryKey: ["ask", workspaceId, projectId, question],
    queryFn: () => send<any>("POST", "/v1/search", { project_id: projectId, query: question, max_tokens: 1500, output_mode: "agent" }),
    enabled: Boolean(workspaceId && projectId && question),
    staleTime: Infinity,
  });
  const usage = useQuery({
    queryKey: ["usage", workspaceId, projectId],
    queryFn: () => apiFetch<any>(`/v1/usage?project_id=${projectId}`),
    enabled: Boolean(workspaceId && projectId && !question),
  });
  const { latency_ms, tokens, ...answer } = q.data || {};
  const recent = [...new Set<string>((usage.data?.recent_queries || []).map((r: any) => r.query))].slice(0, 6);

  return (
    <AppShell title="Ask" subtitle="Ask a plain question and see exactly what an agent gets back.">
      <form
        className="flex flex-col gap-2 sm:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) setUrl({ q: text.trim() });
        }}
      >
        <Input aria-label="Your question" autoFocus className="!min-h-14 !px-5 !text-base" placeholder="Why did we choose this database?" value={text} onChange={(e) => setText(e.target.value)} />
        <Button type="submit" className="!min-h-14 !px-8" disabled={!text.trim() || !projectId}>Ask</Button>
      </form>

      <div className="mt-6 space-y-3">
        <ErrorNote error={q.error} />
        {q.isLoading && <Loading rows={2} />}
        {!question && recent.length > 0 && (
          <section>
            <h2 className="mb-2 text-sm font-semibold text-muted">Asked recently</h2>
            <div className="flex flex-wrap gap-2">
              {recent.map((r) => <button key={r} onClick={() => setUrl({ q: r })} className="tile min-h-11 max-w-full cursor-pointer truncate !rounded-control px-4 text-sm text-soft hover:bg-raised">{r}</button>)}
            </div>
          </section>
        )}
        {q.data && (
          <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
            <div className="space-y-3">
            {raw ? (
              <pre tabIndex={0} className="tile overflow-x-auto whitespace-pre-wrap p-5 font-mono text-xs leading-relaxed text-soft">{JSON.stringify(answer, null, 2)}</pre>
            ) : (
              <>
                {answer.match === "weak" && (
                  <Notice tone="amber">
                    This project does not hold a clear answer. If you know it, <Link className="underline underline-offset-4" href="/knowledge?new=1">write it down</Link> and the next agent will find it.
                  </Notice>
                )}
                {answer.results.length === 0 && answer.match !== "weak" && <Empty title="Nothing found" />}
                {answer.results.map((r: any, i: number) => (
                  <article key={r.id + i} className={`tile space-y-3 ${i === 0 && answer.match !== "weak" ? "p-5 sm:p-8" : "p-5"}`}>
                    <div className="flex flex-wrap items-center gap-2 text-[13px] text-faint">
                      <Badge>{r.type}</Badge>
                      {r.status && !r.file && <StatusBadge status={r.status} />}
                      {r.date && <span>{r.date}</span>}
                      {r.file && <span className="break-all">{r.file}</span>}
                    </div>
                    <h2 className={i === 0 && answer.match !== "weak" ? "display text-2xl" : "text-[15px] font-semibold"}>
                      <Link href={linkTo(r)} className="hover:underline">{r.title}</Link>
                    </h2>
                    {(r.warnings || []).map((w: string) => <Notice key={w}>{w}</Notice>)}
                    <RichText text={r.text} />
                  </article>
                ))}
              </>
            )}
            </div>
            <aside className="space-y-7 lg:sticky lg:top-24">
              <dl className="space-y-2.5 text-sm">
                {[
                  ["Match", answer.match === "strong" ? "Good" : answer.match === "partial" ? "Covers a part" : "No clear answer"],
                  ["Size for the agent", `${tokens?.toLocaleString()} tokens`],
                  ["Time", `${Math.round(latency_ms)} ms`],
                ].map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-4"><dt className="text-faint">{k}</dt><dd className="tabular-nums">{v}</dd></div>
                ))}
              </dl>
              <Button size="sm" variant="secondary" onClick={() => setRaw(!raw)}>{raw ? "Show it for people" : "Show the raw answer"}</Button>
              {answer.more && (
                <section>
                  <h2 className="mb-1 text-sm font-semibold">Also about this</h2>
                  <ul className="divide-y divide-line">
                    {answer.more.map((m: string) => <li key={m}><Link href={`/knowledge?id=${m.slice(0, 8)}`} className="block py-3 text-sm leading-snug text-muted hover:text-ink">{m.slice(9)}</Link></li>)}
                  </ul>
                </section>
              )}
            </aside>
          </div>
        )}
      </div>
    </AppShell>
  );
}
