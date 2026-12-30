"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { useAppContext } from "@/components/Providers";
import { RichText } from "@/components/RichText";
import { Button, Dialog, ErrorNote, Field, Input, Loading, Select, StatusBadge, Textarea, ago } from "@/components/ui";
import { apiFetch, send } from "@/lib/api";

export interface Flag {
  kind: "reported" | "conflict" | "changed";
  text: string;
  by?: string | null;
  record_id?: string | null;
}
export interface RecordRow {
  id: string;
  kind: string;
  title: string;
  preview: string;
  status: string;
  author?: string | null;
  created_at: string;
  decided_on?: string | null;
  task_id?: string | null;
  flags: Flag[];
  content?: string;
}

export const KINDS = [
  { value: "semantic", label: "Notes", one: "Note", hint: "How something is" },
  { value: "decision", label: "Decisions", one: "Decision", hint: "What was chosen, and why" },
  { value: "procedural", label: "How-tos", one: "How-to", hint: "Steps to do something" },
  { value: "issue", label: "Problems", one: "Problem", hint: "Something that is wrong" },
  { value: "episodic", label: "Session notes", one: "Session note", hint: "What happened in one sitting" },
  { value: "task", label: "To-dos", one: "To-do", hint: "Something still to do" },
];

/** After any change, everything that lists or counts records is read again. */
export function useRefreshRecords() {
  const qc = useQueryClient();
  return () =>
    ["records", "record", "review", "review-count", "brief"].forEach((key) => qc.invalidateQueries({ queryKey: [key] }));
}

export function Meta({ row }: { row: RecordRow }) {
  const kind = row.kind === "issue" ? "Problem" : row.kind.charAt(0).toUpperCase() + row.kind.slice(1);
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-faint">
      <span className="text-muted">{kind}</span>
      <span aria-hidden>·</span>
      <span>{row.decided_on ? `decided ${row.decided_on}` : `saved ${ago(row.created_at)}`}</span>
      {row.author && (
        <>
          <span aria-hidden>·</span>
          <span className="max-w-44 truncate">{row.author}</span>
        </>
      )}
    </div>
  );
}

export function RecordItem({ row, active, onOpen }: { row: RecordRow; active: boolean; onOpen: () => void }) {
  return (
    <button
      onClick={onOpen}
      aria-current={active || undefined}
      className={clsx(
        "block w-full cursor-pointer border-t border-l-2 border-t-line py-4 pl-3 pr-2 text-left transition-colors",
        active ? "border-l-accent bg-surface" : "border-l-transparent hover:border-l-line hover:bg-surface/60"
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <span className="text-[15px] font-semibold leading-snug">{row.title}</span>
        {row.status !== "approved" && (
          <span
            title={row.status === "pending" ? "Waiting for review" : row.status}
            className={clsx("mt-1.5 h-2 w-2 shrink-0 rounded-full", row.status === "pending" ? "bg-amber-300" : row.status === "disputed" ? "bg-rose-400" : "bg-faint")}
          >
            <span className="sr-only">{row.status === "pending" ? "Waiting for review" : row.status}</span>
          </span>
        )}
      </div>
      {row.preview && <p className="mt-1.5 line-clamp-2 text-sm leading-relaxed text-muted">{row.preview}</p>}
      <div className="mt-2.5">
        <Meta row={row} />
      </div>
    </button>
  );
}

export function Flags({ flags, onOpen }: { flags: Flag[]; onOpen?: (id: string) => void }) {
  return (
    <>
      {flags.map((f, i) => (
        <div key={i} className="rounded-control bg-rose-400/10 px-4 py-3 text-sm leading-relaxed">
          <div className="font-semibold text-rose-200">
            {f.kind === "changed" ? "A file it names has changed" : f.kind === "reported" ? `Reported as out of date${f.by ? ` by ${f.by}` : ""}` : "Another record says something different"}
          </div>
          <div className="mt-1 text-soft">{f.text}</div>
          {f.record_id && onOpen && (
            <button onClick={() => onOpen(f.record_id!)} className="mt-1.5 cursor-pointer text-[13px] text-ink underline underline-offset-4">
              Open that record
            </button>
          )}
        </div>
      ))}
    </>
  );
}

/** One record in full, with everything a person can do to it. */
export function RecordReader({ id, onOpen, onGone }: { id: string; onOpen: (id: string) => void; onGone: () => void }) {
  const { workspaceId, canEdit } = useAppContext();
  const refresh = useRefreshRecords();
  const [mode, setMode] = useState<"edit" | "report" | null>(null);
  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const q = useQuery({
    queryKey: ["record", workspaceId, id],
    queryFn: () => apiFetch<any>(`/v1/records/${id}`),
    enabled: Boolean(workspaceId),
  });
  const change = useMutation({
    mutationFn: (body: Record<string, unknown>) => send("PATCH", `/v1/memory/${q.data.id}`, body),
    onSuccess: (res: any, body) => {
      setMode(null);
      refresh();
      if (res.replacement_id) onOpen(res.replacement_id);
      else if (body.operation === "reject") onGone();
    },
  });
  const report = useMutation({
    mutationFn: () => send("POST", `/v1/memory/${q.data.id}/stale`, { explanation: text }),
    onSuccess: () => {
      setMode(null);
      refresh();
    },
  });
  if (q.error) return <ErrorNote error={q.error} />;
  if (!q.data) return <Loading rows={2} />;
  const r = q.data;
  const open = !["superseded", "rejected"].includes(r.status);
  const busy = change.isPending || report.isPending;
  const start = (next: "edit" | "report", value: string) => {
    setText(value);
    setTitle(q.data?.title || "");
    setMode(next);
  };

  return (
    <article className="tile space-y-6 p-5 sm:p-8">
      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <StatusBadge status={r.status} />
          <Meta row={r} />
        </div>
        <h2 className="display text-2xl leading-tight sm:text-[28px]">{r.title}</h2>
      </header>

      <Flags flags={r.flags || []} onOpen={onOpen} />
      {r.replaced_by && (
        <button onClick={() => onOpen(r.replaced_by.id)} className="block w-full cursor-pointer rounded-control bg-raised px-4 py-3 text-left text-sm">
          <span className="text-muted">Replaced by </span>
          <span className="font-semibold">{r.replaced_by.title}</span>
        </button>
      )}
      {r.no_longer_true?.length > 0 && (
        <div className="rounded-control bg-amber-400/10 px-4 py-3 text-sm leading-relaxed">
          <div className="font-semibold text-amber-100">These parts are no longer true</div>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-soft">
            {r.no_longer_true.map((s: string, i: number) => <li key={i}>{s}</li>)}
          </ul>
        </div>
      )}

      {mode ? (
        <div className="space-y-5">
          {mode === "edit" && <Field label="Title"><Input maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} /></Field>}
          <Field
            label={mode === "edit" ? "Corrected text" : "What is wrong, and what is true now?"}
            hint={mode === "edit" ? "The old version stays in the history." : "The record stays readable, with this warning, until someone reviews it."}
          >
            <Textarea autoFocus rows={mode === "edit" ? 14 : 4} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          <ErrorNote error={change.error || report.error} />
          <div className="flex gap-2">
            <Button
              disabled={busy || text.trim().length < 3 || (mode === "edit" && text.trim() === r.content.trim() && title.trim() === r.title)}
              onClick={() => (mode === "edit" ? change.mutate({ operation: "supersede", replacement_content: text, title: title.trim() || null }) : report.mutate())}
            >
              {mode === "edit" ? "Save new version" : "Report"}
            </Button>
            <Button variant="ghost" onClick={() => setMode(null)}>Cancel</Button>
          </div>
        </div>
      ) : (
        <RichText text={r.content} />
      )}

      {(r.decided_by || r.task || r.replaces || r.change_reason || r.evidence?.length > 0) && (
        <dl className="grid gap-x-8 gap-y-3 border-t border-line pt-5 text-sm sm:grid-cols-[max-content_1fr]">
          {r.decided_by && (<><dt className="text-faint">Decided by</dt><dd>{r.decided_by}</dd></>)}
          {r.task && (
            <><dt className="text-faint">Part of</dt><dd><Link className="underline underline-offset-4" href={`/tasks?id=${r.task.id}`}>{r.task.title}</Link></dd></>
          )}
          {r.replaces && (
            <><dt className="text-faint">Replaces</dt><dd><button className="cursor-pointer text-left underline underline-offset-4" onClick={() => onOpen(r.replaces.id)}>{r.replaces.title}</button></dd></>
          )}
          {r.change_reason && (<><dt className="text-faint">Why it changed</dt><dd>{r.change_reason}</dd></>)}
          {(r.evidence || []).slice(0, 5).map((e: any, i: number) => (
            <div key={i} className="contents">
              <dt className="text-faint">Source</dt>
              <dd className="break-words text-muted">{typeof e === "string" ? e : e.excerpt || e.url || e.path || e.note || JSON.stringify(e)}</dd>
            </div>
          ))}
        </dl>
      )}

      {canEdit && open && !mode && (
        <footer className="space-y-3 border-t border-line pt-5">
          <ErrorNote error={change.error} />
          <div className="flex flex-wrap gap-2">
            {(r.status !== "approved" || r.flags?.some((f: Flag) => f.kind === "changed")) && (
              <Button disabled={busy} onClick={() => change.mutate({ operation: "approve" })}>
                {r.status === "disputed" || r.status === "approved" ? "Still true" : "Approve"}
              </Button>
            )}
            <Button variant="secondary" onClick={() => start("edit", r.content)}>Correct</Button>
            {r.status !== "disputed" && <Button variant="secondary" onClick={() => start("report", "")}>Report</Button>}
            <Button variant="danger" disabled={busy} onClick={() => change.mutate({ operation: "reject" })}>Reject</Button>
          </div>
        </footer>
      )}
    </article>
  );
}

export function NewRecord({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: (id: string) => void }) {
  const { projectId } = useAppContext();
  const refresh = useRefreshRecords();
  const [kind, setKind] = useState("semantic");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const save = useMutation({
    mutationFn: () =>
      send("POST", "/v1/memory", { project_id: projectId, memory_type: kind, title: title || null, content, auto_approve: true }),
    onSuccess: (res: any) => {
      setTitle("");
      setContent("");
      refresh();
      onSaved(res.id);
    },
  });
  return (
    <Dialog open={open} onClose={onClose} title="Write a record">
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field label="What is it?">
          <Select value={kind} onChange={(e) => setKind(e.target.value)} className="min-h-11 w-full">
            {KINDS.map((k) => <option key={k.value} value={k.value}>{k.one}: {k.hint.toLowerCase()}</option>)}
          </Select>
        </Field>
        <Field label="Title" hint="How would someone ask for this? Leave empty to take it from the text.">
          <Input value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field label="Text" hint="One subject, in full sentences. Add the date and the reason if it is a decision.">
          <Textarea required rows={8} value={content} onChange={(e) => setContent(e.target.value)} />
        </Field>
        <ErrorNote error={save.error} />
        <Button type="submit" disabled={!content.trim() || save.isPending}>Save record</Button>
      </form>
    </Dialog>
  );
}
