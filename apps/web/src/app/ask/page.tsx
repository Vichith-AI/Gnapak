"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { RichText } from "@/components/RichText";
import { Badge, Button, Empty, ErrorNote, Input, Loading, Notice, StatusBadge, Tabs, Textarea } from "@/components/ui";
import { apiFetch, send } from "@/lib/api";
import { useUrlState } from "@/lib/url";

function linkTo(r: any): string {
  if (r.type === "document") return `/knowledge?tab=files&id=${r.id}`;
  if (r.type === "task") return `/tasks?id=${r.id}`;
  if (r.type === "session") return "/knowledge?tab=sessions";
  return `/knowledge?id=${r.id}`;
}

function CheckPlan({ projectId, workspaceId }: { projectId: string; workspaceId: string }) {
  const [plan, setPlan] = useState("");
  const [files, setFiles] = useState("");
  const check = useMutation({
    mutationFn: () =>
      send<any>("POST", `/v1/projects/${projectId}/preflight`, { plan, files: files.split(/[\n,]+/).map((f) => f.trim()).filter(Boolean) }),
  });
  const r = check.data;
  const WORD: Record<string, [string, string]> = {
    clear: ["Go ahead", "text-accent"], read_first: ["Read first", "text-amber-200"], coordinate: ["Stop and ask", "text-rose-300"],
  };
  const Block = ({ label, items }: { label: string; items?: any[] }) =>
    items?.length ? (
      <section>
        <h3 className="eyebrow mb-2">{label}</h3>
        {items.map((x) => (
          <article key={x.id || x.task} className="tile py-4">
            <Link href={x.task ? `/tasks?id=${x.task}` : linkTo(x)} className="font-semibold hover:text-accent">{x.title}</Link>
            <p className="mt-1 text-sm leading-relaxed text-muted">{x.text || (x.files && `${x.worker || "Another agent"} is on ${x.files.join(", ")}`)}</p>
          </article>
        ))}
      </section>
    ) : null;
  return (
    <div className="space-y-6">
      <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); check.mutate(); }}>
        <Textarea aria-label="What are you about to do?" rows={3} placeholder="I am about to move invoice processing to a new queue" value={plan} onChange={(e) => setPlan(e.target.value)} />
        <Input aria-label="Files you will touch" placeholder="Files you will touch, separated by commas (optional)" value={files} onChange={(e) => setFiles(e.target.value)} />
        <Button type="submit" disabled={plan.trim().length < 8 || check.isPending}>Check the plan</Button>
      </form>
      <ErrorNote error={check.error} />
      {r && (
        <div className="space-y-8">
          <div>
            <p className={`display stop text-5xl sm:text-7xl ${WORD[r.verdict][1]}`}>{WORD[r.verdict][0]}</p>
            <p className="mt-3 text-sm text-muted">{r.advice}</p>
          </div>
          <Block label="Others on these files" items={r.others_on_these_files} />
          <Block label="Rules" items={r.rules} />
          <Block label="Related records" items={r.related} />
        </div>
      )}
    </div>
  );
}

export default function AskPage() {
  const { workspaceId, projectId } = useAppContext();
  const [mode, setMode] = useState<"ask" | "check">("ask");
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
    <AppShell title="Ask" subtitle="Ask a question, or check a plan against what the project already knows. Agents get the same answers.">
      <div className="mb-5">
        <Tabs label="What to do" value={mode} onChange={setMode} items={[{ value: "ask", label: "Ask a question" }, { value: "check", label: "Check a plan" }]} />
      </div>
      {mode === "check" && workspaceId && projectId && <CheckPlan key={projectId} workspaceId={workspaceId} projectId={projectId} />}
      <div hidden={mode !== "ask"}>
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
              {recent.map((r) => <button key={r} onClick={() => setUrl({ q: r })} className="min-h-11 max-w-full cursor-pointer truncate rounded-full border border-line px-4 text-sm text-soft hover:border-accent">{r}</button>)}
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
      </div>
    </AppShell>
  );
}
