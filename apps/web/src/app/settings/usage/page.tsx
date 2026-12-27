"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useAppContext } from "@/components/Providers";
import { SettingsShell } from "@/components/SettingsShell";
import { Empty, ErrorNote, Loading, ago } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function UsagePage() {
  const { workspaceId, projectId, projects } = useAppContext();
  const q = useQuery({
    queryKey: ["usage", workspaceId, projectId],
    queryFn: () => apiFetch<any>(`/v1/usage?project_id=${projectId}`),
    enabled: Boolean(workspaceId && projectId),
  });
  const r = q.data?.retrieval || {};
  const total = r.total_queries || 0;
  const stats = [
    { label: "questions asked", value: total.toLocaleString() },
    { label: "tokens in an average answer", value: total ? Math.round((r.total_tokens_returned || 0) / total).toLocaleString() : "0" },
    { label: "average time to answer", value: `${Math.round(r.avg_latency_ms || 0)} ms` },
  ];
  return (
    <SettingsShell title="Usage" subtitle={`What agents and people ask of ${projects.find((p) => p.id === projectId)?.name || "this project"}.`}>
      <ErrorNote error={q.error} />
      {q.isLoading && <Loading />}
      {q.data && (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            {stats.map((s) => <div key={s.label} className="tile p-5"><div className="display text-3xl tabular-nums">{s.value}</div><div className="mt-2 text-sm text-muted">{s.label}</div></div>)}
          </div>
          <section className="space-y-3">
            <h2 className="display text-xl">Questions without an answer</h2>
            <p className="text-sm text-muted">From the last 30 days. This is the best list of what to write down next.</p>
            {q.data.unanswered.length === 0 ? <Empty title="None">Every question found something.</Empty> : (
              <ul className="tile divide-y divide-line px-5">
                {q.data.unanswered.map((u: any) => (
                  <li key={u.query} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-3.5"><Link href={`/ask?q=${encodeURIComponent(u.query)}`} className="min-w-0 flex-1 basis-60 text-[15px] text-soft hover:text-ink">{u.query}</Link><span className="text-[13px] text-faint">{u.times > 1 ? `${u.times} times, ` : ""}{ago(u.last_asked)}</span></li>
                ))}
              </ul>
            )}
          </section>
          <section className="space-y-3">
            <h2 className="display text-xl">Asked recently</h2>
            <ul className="tile divide-y divide-line px-5">
              {q.data.recent_queries.map((u: any) => (
                <li key={u.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-3.5"><Link href={`/ask?q=${encodeURIComponent(u.query)}`} className="min-w-0 flex-1 basis-60 text-[15px] text-soft hover:text-ink">{u.query}</Link><span className="text-[13px] tabular-nums text-faint">{u.channel === "mcp" ? "agent" : "person"}, {u.tokens_returned.toLocaleString()} tokens, {ago(u.created_at)}</span></li>
              ))}
            </ul>
          </section>
        </>
      )}
    </SettingsShell>
  );
}
