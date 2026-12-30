"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { ArrowLeft, Check, Minus, Plus } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { RichText } from "@/components/RichText";
import { Badge, Button, Dialog, Empty, ErrorNote, Field, Input, Loading, Progress, Select, StatusBadge, Tabs, Textarea, ago } from "@/components/ui";
import { apiFetch, send } from "@/lib/api";
import { useUrlState, useWide } from "@/lib/url";

const STEP = { pending: "Not started", in_progress: "Doing now", done: "Done", skipped: "Skipped" } as Record<string, string>;
const NOTE = { progress: "Progress", decision: "Decision", blocker: "Problem in the way", handoff: "Handover" } as Record<string, string>;
const REFS = { branches: "Branches", commits: "Commits", files: "Files", links: "Links" } as Record<string, string>;

function Note({ e }: { e: any }) {
  return (
    <div className="space-y-1.5 border-l-2 border-line pl-4">
      <div className="text-[13px] text-faint">{NOTE[e.kind] || "Record"}, {e.by ? `${e.by}, ` : ""}{ago(e.at)}</div>
      {e.record ? <a href={`/knowledge?id=${e.id}`} className="text-[15px] underline underline-offset-4">{e.content}</a> : <RichText text={e.content} />}
    </div>
  );
}

function TaskReader({ id }: { id: string }) {
  const { workspaceId, canEdit } = useAppContext();
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const [kind, setKind] = useState("progress");
  const [step, setStep] = useState("");
  const q = useQuery({ queryKey: ["task", workspaceId, id], queryFn: () => apiFetch<any>(`/v1/tasks/${id}?max_tokens=16000`) });
  const update = useMutation({
    mutationFn: (body: Record<string, unknown>) => send("PATCH", `/v1/tasks/${id}`, body),
    onSuccess: () => {
      setNote("");
      setStep("");
      ["task", "tasks", "brief"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
    },
  });
  if (q.error) return <ErrorNote error={q.error} />;
  const t = q.data;
  if (!t) return <Loading rows={3} />;
  const log = [...t.decisions, ...t.recent_progress].sort((a: any, b: any) => (a.at < b.at ? 1 : -1));
  const closed = t.status === "done" || t.status === "abandoned";
  return (
    <article className="tile space-y-8 p-5 sm:p-8">
      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={t.status} />
          {t.stale && <Badge tone="amber">Gone quiet</Badge>}
          <span className="text-[13px] text-faint">{t.worker ? `Last worked on by ${t.worker}, ` : "Changed "}{ago(t.worker_seen_at || t.updated_at)}</span>
        </div>
        <h2 className="display text-2xl leading-tight sm:text-[28px]">{t.title}</h2>
        <Progress done={t.steps_done} total={t.steps_total} />
      </header>
      <ErrorNote error={update.error} />

      {t.open_blockers.map((b: any) => (
        <div key={b.id} className="flex flex-wrap items-start justify-between gap-3 rounded-control bg-rose-400/10 p-4">
          <div className="min-w-0 flex-1 text-sm leading-relaxed"><div className="font-semibold text-rose-200">In the way</div>{b.content}</div>
          {canEdit && <Button size="sm" variant="secondary" onClick={() => update.mutate({ resolve_blockers: [b.id] })}>Solved</Button>}
        </div>
      ))}
      {t.last_handoff && (
        <section className="space-y-2 rounded-control bg-accent/8 p-4 sm:p-5">
          <h3 className="text-sm font-semibold text-accent">Handover note, {t.last_handoff.by ? `${t.last_handoff.by}, ` : ""}{ago(t.last_handoff.at)}</h3>
          <RichText text={t.last_handoff.content} />
        </section>
      )}
      {(t.goal || t.scope) && (
        <div className={clsx("grid gap-6", t.goal && t.scope && "xl:grid-cols-2")}>
          {t.goal && <section className="space-y-2"><h3 className="text-sm font-semibold">Goal</h3><RichText text={t.goal} /></section>}
          {t.scope && <section className="space-y-2"><h3 className="text-sm font-semibold">Scope</h3><RichText text={t.scope} /></section>}
        </div>
      )}

      <section className="space-y-3">
        <h3 className="text-sm font-semibold">Steps <span className="font-normal text-faint">{t.steps_done} of {t.steps_total}</span></h3>
        <ol className="divide-y divide-line">
          {t.steps.map((s: any) => (
            <li key={s.id} className="flex items-start gap-3 py-3">
              <button
                disabled={!canEdit || update.isPending}
                aria-label={s.status === "done" ? `Mark as not done: ${s.title}` : `Mark as done: ${s.title}`}
                onClick={() => update.mutate({ step_updates: [{ id: s.id, status: s.status === "done" ? "pending" : "done" }] })}
                className={clsx(
                  "mt-0.5 flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded-full border-2 disabled:cursor-default",
                  s.status === "done" ? "border-accent bg-accent text-night" : s.status === "in_progress" ? "border-accent" : "border-[#3a4142] hover:border-accent"
                )}
              >
                {s.status === "done" ? <Check className="h-3.5 w-3.5" strokeWidth={3} /> : s.status === "skipped" ? <Minus className="h-3.5 w-3.5 text-faint" /> : s.status === "in_progress" ? <span className="h-2 w-2 rounded-full bg-accent" /> : null}
              </button>
              <div className="min-w-0 flex-1">
                <div className={clsx("text-[15px] leading-snug", ["done", "skipped"].includes(s.status) && "text-faint")}>{s.title}</div>
                {s.note && <div className="mt-1 text-[13px] leading-relaxed text-muted">{s.note}</div>}
                {s.status === "done" && (
                  <div className={`mt-1 break-words font-mono text-[11px] leading-relaxed ${s.proof ? "text-accent" : "text-faint"}`}>
                    {s.proof ? `proof: ${s.proof}` : "no proof given"}
                  </div>
                )}
              </div>
              {canEdit && (
                <Select aria-label={`State of step ${s.id}`} className="!min-h-8 shrink-0 !border-transparent !bg-transparent text-xs text-faint" value={s.status} onChange={(e) => update.mutate({ step_updates: [{ id: s.id, status: e.target.value }] })}>
                  {Object.entries(STEP).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                </Select>
              )}
            </li>
          ))}
        </ol>
        {canEdit && (
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (step.trim()) update.mutate({ add_steps: [step] }); }}>
            <Input aria-label="New step" placeholder="Add a step" value={step} onChange={(e) => setStep(e.target.value)} />
            <Button type="submit" variant="secondary" disabled={!step.trim()}>Add</Button>
          </form>
        )}
      </section>

      {Object.keys(t.refs || {}).length > 0 && (
        <section className="space-y-3">
          <h3 className="text-sm font-semibold">Where the work is</h3>
          <dl className="grid gap-x-6 gap-y-2 text-[13px] sm:grid-cols-[max-content_1fr]">
            {Object.entries(t.refs).map(([k, values]) => (
              <div key={k} className="contents">
                <dt className="text-faint">{REFS[k] || k}</dt>
                <dd className="space-y-1 break-all font-mono text-soft">
                  {(values as string[]).map((v) => <div key={v}>{k === "links" && /^https?:/.test(v) ? <a className="underline underline-offset-4" href={v} target="_blank" rel="noopener noreferrer">{v}</a> : v}</div>)}
                </dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {canEdit && (
        <section className="space-y-3">
          <h3 className="text-sm font-semibold">Add a note</h3>
          <Textarea aria-label="Note" rows={3} placeholder="What should the next person or agent know?" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="flex flex-wrap gap-2">
            <Select aria-label="Kind of note" className="!min-h-11" value={kind} onChange={(e) => setKind(e.target.value)}>
              {Object.entries(NOTE).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </Select>
            <Button disabled={!note.trim() || update.isPending} onClick={() => update.mutate({ note, kind })}>Add note</Button>
            <span className="flex-1" />
            <Button variant="secondary" onClick={() => update.mutate({ status: closed ? "active" : "done" })}>{closed ? "Open again" : "Mark as done"}</Button>
            {!closed && <Button variant="ghost" onClick={() => update.mutate({ status: "abandoned" })}>Drop it</Button>}
          </div>
        </section>
      )}
      {log.length > 0 && <section className="space-y-5"><h3 className="text-sm font-semibold">What happened</h3>{log.map((e: any) => <Note key={e.id} e={e} />)}</section>}
    </article>
  );
}

function NewTask({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: (id: string) => void }) {
  const { projectId } = useAppContext();
  const qc = useQueryClient();
  const [form, setForm] = useState({ title: "", goal: "", scope: "", steps: "" });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const create = useMutation({
    mutationFn: () => send<any>("POST", "/v1/tasks", { project_id: projectId, ...form, steps: form.steps.split("\n").filter((s) => s.trim()) }),
    onSuccess: (t) => {
      setForm({ title: "", goal: "", scope: "", steps: "" });
      ["tasks", "brief"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      onSaved(t.id);
    },
  });
  return (
    <Dialog open={open} onClose={onClose} title="New task">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        <Field label="Title"><Input required maxLength={300} value={form.title} onChange={set("title")} /></Field>
        <Field label="Goal" hint="What does done look like?"><Textarea rows={2} value={form.goal} onChange={set("goal")} /></Field>
        <Field label="Scope" hint="What is included, and what must be left alone?"><Textarea rows={2} value={form.scope} onChange={set("scope")} /></Field>
        <Field label="Steps" hint="One on each line, in order."><Textarea rows={5} value={form.steps} onChange={set("steps")} /></Field>
        <ErrorNote error={create.error} />
        <Button type="submit" disabled={!form.title.trim() || create.isPending}>Create task</Button>
      </form>
    </Dialog>
  );
}

export default function TasksPage() {
  const { workspaceId, projectId, canEdit } = useAppContext();
  const [params, setUrl] = useUrlState();
  const show = params.get("show") || "open";
  const id = params.get("id");
  const q = useQuery({
    queryKey: ["tasks", workspaceId, projectId, show],
    queryFn: () => apiFetch<any[]>(`/v1/tasks?project_id=${projectId}${show === "all" ? "" : `&status=${show}`}`),
    enabled: Boolean(workspaceId && projectId),
    refetchInterval: 30_000,
  });
  const tasks = q.data || [];
  const wide = useWide();
  const shown = id || (wide ? tasks[0]?.id : null);
  return (
    <AppShell
      title="Tasks"
      subtitle="Longer work, step by step. Any agent or person can pick up where the last one stopped."
      actions={canEdit && projectId ? <Button onClick={() => setUrl({ new: "1" })}><Plus className="h-4 w-4" /> New task</Button> : undefined}
    >
      <div className="mb-4"><Tabs label="Which tasks" value={show} onChange={(v) => setUrl({ show: v === "open" ? null : v, id: null })} items={[{ value: "open", label: "In progress" }, { value: "done", label: "Done" }, { value: "all", label: "All" }]} /></div>
      <ErrorNote error={q.error} />
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(320px,5fr)_7fr]">
        <div className={clsx("space-y-2", id && "hidden lg:block")}>
          {q.isLoading && <Loading />}
          {q.data && tasks.length === 0 && <Empty title={show === "open" ? "Nothing in progress" : "No tasks here"}>Agents make a task before longer work, and tick its steps as they go.</Empty>}
          {tasks.map((t) => (
            <button key={t.id} onClick={() => setUrl({ id: t.id })} className={clsx("tile block w-full cursor-pointer p-5 text-left hover:bg-raised", shown && t.id.startsWith(shown) && "!bg-raised")}>
              <div className="flex items-start justify-between gap-3">
                <span className="text-[15px] font-semibold leading-snug">{t.title}</span>
                {t.status !== "active" ? <StatusBadge status={t.status} /> : t.stale ? <Badge tone="amber">Gone quiet</Badge> : null}
              </div>
              {t.next_step && t.status !== "done" && <p className="mt-1.5 line-clamp-2 text-sm leading-relaxed text-muted">Next: {t.next_step}</p>}
              <div className="mt-4"><Progress done={t.steps_done} total={t.steps_total} /></div>
              <div className="mt-2 flex justify-between gap-3 text-[13px] text-faint">
                <span className="shrink-0">{t.steps_done} of {t.steps_total} steps</span>
                <span className="truncate">{t.worker ? `${t.worker}, ` : ""}{ago(t.updated_at)}</span>
              </div>
            </button>
          ))}
        </div>
        <div className={clsx(!id && "hidden lg:block")}>
          {id && <button onClick={() => setUrl({ id: null })} className="mb-3 flex min-h-11 cursor-pointer items-center gap-2 text-sm text-muted lg:hidden"><ArrowLeft className="h-4 w-4" /> Back to the list</button>}
          {shown && <TaskReader key={shown} id={shown} />}
        </div>
      </div>
      <NewTask open={params.get("new") === "1"} onClose={() => setUrl({ new: null }, true)} onSaved={(t) => setUrl({ new: null, id: t })} />
    </AppShell>
  );
}
