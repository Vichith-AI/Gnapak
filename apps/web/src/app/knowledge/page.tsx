"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Plus, Search, Upload } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { KINDS, NewRecord, RecordItem, RecordReader, type RecordRow } from "@/components/records";
import { RichText } from "@/components/RichText";
import { Button, Empty, ErrorNote, Input, Loading, Notice, Select, StatusBadge, Tabs, Textarea, ago } from "@/components/ui";
import { apiFetch, send } from "@/lib/api";
import { useUrlState, useWide } from "@/lib/url";

const PAGE = 30;

function Pager({ page, total, onPage }: { page: number; total: number; onPage: (n: number) => void }) {
  if (total <= PAGE) return null;
  const last = Math.ceil(total / PAGE) - 1;
  return (
    <div className="flex items-center justify-between pt-3 text-[13px] text-muted">
      <Button size="sm" variant="secondary" disabled={page === 0} onClick={() => onPage(page - 1)}>Newer</Button>
      <span className="tabular-nums">{page * PAGE + 1} to {Math.min(total, (page + 1) * PAGE)} of {total.toLocaleString()}</span>
      <Button size="sm" variant="secondary" disabled={page >= last} onClick={() => onPage(page + 1)}>Older</Button>
    </div>
  );
}

function Split({ open, onBack, list, reader }: { open: boolean; onBack: () => void; list: React.ReactNode; reader: React.ReactNode }) {
  const pane = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open && window.innerWidth < 1024) window.scrollTo({ top: 0 });
  }, [open]);
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(320px,5fr)_7fr]">
      <div className={open ? "hidden lg:block" : ""}>{list}</div>
      <div ref={pane} className={`${open ? "" : "hidden lg:block"} lg:sticky lg:top-20 lg:max-h-[calc(100dvh-96px)] lg:overflow-y-auto lg:rounded-tile`}>
        {open && (
          <button onClick={onBack} className="mb-3 flex min-h-11 cursor-pointer items-center gap-2 text-sm text-muted lg:hidden">
            <ArrowLeft className="h-4 w-4" /> Back to the list
          </button>
        )}
        {reader}
      </div>
    </div>
  );
}

function Records() {
  const { workspaceId, projectId } = useAppContext();
  const [params, setUrl] = useUrlState();
  const query = params.get("q") || "";
  const kind = params.get("kind") || "";
  const status = params.get("status") || "live";
  const page = Number(params.get("page") || 0);
  const id = params.get("id");
  const [text, setText] = useState(query);
  useEffect(() => setText(query), [query]);
  useEffect(() => {
    if (text === query) return;
    const wait = setTimeout(() => setUrl({ q: text.trim() || null, page: null, id: null }, true), 350);
    return () => clearTimeout(wait);
  }, [text, query, setUrl]);

  const search = new URLSearchParams({ project_id: projectId || "", status, limit: String(PAGE), offset: String(page * PAGE) });
  if (query) search.set("q", query);
  if (kind) search.set("kind", kind);
  const q = useQuery({
    queryKey: ["records", workspaceId, projectId, search.toString()],
    queryFn: () => apiFetch<any>(`/v1/records?${search}`),
    enabled: Boolean(workspaceId && projectId),
    placeholderData: (old) => old,
  });
  const items: RecordRow[] = q.data?.items || [];
  const open = (next: string | null) => setUrl({ id: next });
  const wide = useWide();
  const shown = id || (wide ? items[0]?.id : null);

  return (
    <>
      <div className="mb-4 space-y-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" />
          <Input
            type="search"
            aria-label="Search records"
            placeholder="Ask in your own words, for example: why did we choose this host?"
            className="!min-h-13 !pl-11 !text-[15px]"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Tabs
            label="Kind of record"
            value={kind}
            onChange={(v) => setUrl({ kind: v || null, page: null, id: null })}
            items={[{ value: "", label: "Everything" }, ...KINDS.filter((k) => q.data?.kinds?.[k.value] || k.value === kind).map((k) => ({ value: k.value, label: k.label, count: q.data?.kinds?.[k.value] || 0 }))]}
          />
          <Select aria-label="Which records" value={status} onChange={(e) => setUrl({ status: e.target.value === "live" ? null : e.target.value, page: null, id: null })}>
            <option value="live">All current records</option>
            <option value="approved">Approved only</option>
            <option value="review">Waiting for review</option>
            <option value="retired">Replaced and rejected</option>
          </Select>
        </div>
      </div>
      <ErrorNote error={q.error} />
      <Split
        open={Boolean(id)}
        onBack={() => open(null)}
        list={
          <div className="space-y-2">
            {q.isLoading && <Loading />}
            {query && q.data?.match === "weak" && items.length > 0 && (
              <Notice tone="amber">Nothing here clearly answers that. These are the closest records.</Notice>
            )}
            {q.data && items.length === 0 && (
              <Empty title={query ? "Nothing found" : "No records here yet"}>
                {query ? "Try other words, or a shorter question." : "Records are what agents and people write down: notes, decisions, how-tos and problems."}
              </Empty>
            )}
            {items.map((row) => <RecordItem key={row.id} row={row} active={Boolean(shown && row.id.startsWith(shown))} onOpen={() => open(row.id)} />)}
            <Pager page={page} total={q.data?.total || 0} onPage={(n) => { setUrl({ page: n ? String(n) : null, id: null }); window.scrollTo({ top: 0 }); }} />
          </div>
        }
        reader={
          shown && <RecordReader key={shown} id={shown} onOpen={open} onGone={() => open(null)} />
        }
      />
    </>
  );
}

function FileReader({ id, onGone }: { id: string; onGone: () => void }) {
  const { workspaceId, canEdit } = useAppContext();
  const qc = useQueryClient();
  const [draft, setDraft] = useState<string | null>(null);
  const [sure, setSure] = useState(false);
  const detail = useQuery({
    queryKey: ["file", workspaceId, id],
    queryFn: () => apiFetch<any>(`/v1/documents/${id}`),
    refetchInterval: (q) => ["queued", "processing"].includes(q.state.data?.document?.status) ? 2000 : false,
  });
  const doc = detail.data?.document;
  const editable = doc && !/\.(pdf|docx)$/i.test(doc.filename);
  const source = useQuery({
    queryKey: ["file-text", workspaceId, id, detail.data?.versions?.length],
    queryFn: () => apiFetch<any>(editable ? `/v1/documents/${id}/source` : `/v1/documents/${id}/content`),
    enabled: Boolean(doc && doc.status === "indexed"),
  });
  const done = () => {
    setDraft(null);
    ["files", "file", "file-text"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  };
  const save = useMutation({ mutationFn: () => send("PUT", `/v1/documents/${id}/content`, { content: draft }), onSuccess: done });
  const again = useMutation({ mutationFn: () => send("POST", `/v1/documents/${id}/process`), onSuccess: done });
  const remove = useMutation({ mutationFn: () => send("DELETE", `/v1/documents/${id}`), onSuccess: () => { done(); onGone(); } });
  if (detail.error) return <ErrorNote error={detail.error} />;
  if (!doc) return <Loading rows={2} />;
  const text = source.data?.content || source.data?.summary || "";
  return (
    <article className="tile space-y-5 p-5 sm:p-8">
      <header className="space-y-2">
        <StatusBadge status={doc.status} />
        <h2 className="display break-words text-2xl">{doc.title || doc.filename}</h2>
        <p className="break-words text-[13px] text-faint">
          {doc.filename}, version {detail.data.versions?.length || 1}, changed {ago(doc.updated_at)}
        </p>
      </header>
      <ErrorNote error={source.error || save.error || again.error || remove.error} />
      {doc.status === "failed" && <Notice>This file could not be read. Check that it opens on your computer, then try again.</Notice>}
      {draft !== null ? (
        <div className="space-y-3">
          <Textarea aria-label="File text" rows={20} className="font-mono !text-[13px]" value={draft} onChange={(e) => setDraft(e.target.value)} />
          <div className="flex gap-2">
            <Button disabled={save.isPending || !draft.trim() || draft === text} onClick={() => save.mutate()}>Save new version</Button>
            <Button variant="ghost" onClick={() => setDraft(null)}>Cancel</Button>
          </div>
        </div>
      ) : (
        text && <RichText text={text.slice(0, 60000)} />
      )}
      {canEdit && draft === null && (
        <footer className="flex flex-wrap gap-2 border-t border-line pt-5">
          {editable && source.data && <Button variant="secondary" onClick={() => setDraft(text)}>Edit</Button>}
          {doc.status === "failed" && <Button variant="secondary" onClick={() => again.mutate()}>Read again</Button>}
          <Button variant="danger" onClick={() => (sure ? remove.mutate() : setSure(true))}>{sure ? "Yes, delete this file" : "Delete"}</Button>
          {sure && <Button variant="ghost" onClick={() => setSure(false)}>Keep it</Button>}
        </footer>
      )}
    </article>
  );
}

function Files() {
  const { workspaceId, projectId, canEdit } = useAppContext();
  const [params, setUrl] = useUrlState();
  const picked = params.get("id");
  const [over, setOver] = useState(false);
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["files", workspaceId, projectId],
    queryFn: () => apiFetch<any[]>(`/v1/documents?project_id=${projectId}`),
    enabled: Boolean(workspaceId && projectId),
    refetchInterval: (query) => (query.state.data?.some((d: any) => !["indexed", "failed"].includes(d.status)) ? 3000 : false),
  });
  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      for (const file of files) {
        const form = new FormData();
        form.append("project_id", projectId!);
        form.append("file", file);
        await apiFetch("/v1/documents/upload", { method: "POST", body: form }).catch((e) => {
          throw new Error(`${file.name}: ${e.message}`);
        });
      }
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["files"] }),
  });
  const docs = q.data || [];
  const id = picked ? docs.find((d) => d.id.startsWith(picked))?.id : null;
  const wide = useWide();
  const shown = id || (wide ? docs[0]?.id : null);
  return (
    <>
      {canEdit && (
        <label
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); upload.mutate(Array.from(e.dataTransfer.files)); }}
          className={`mb-4 flex cursor-pointer flex-wrap items-center justify-center gap-x-3 gap-y-1 rounded-tile border border-dashed px-5 py-7 text-center text-sm focus-within:border-accent ${over ? "border-accent bg-surface" : "border-[#343a3b] hover:bg-surface"}`}
        >
          <Upload className="h-4 w-4 text-accent" />
          <span className="font-semibold">{upload.isPending ? "Uploading…" : "Drop files here, or choose them"}</span>
          <span className="text-faint">PDF, Word, Markdown, web pages, spreadsheets as CSV, and code</span>
          <input type="file" multiple className="sr-only" onChange={(e) => { upload.mutate(Array.from(e.target.files || [])); e.target.value = ""; }} />
        </label>
      )}
      <ErrorNote error={upload.error || q.error} />
      <Split
        open={Boolean(id)}
        onBack={() => setUrl({ id: null })}
        list={
          <div className="space-y-2">
            {q.isLoading && <Loading />}
            {q.data && docs.length === 0 && <Empty title="No files yet">Agents can search inside every file you add.</Empty>}
            {docs.map((d) => (
              <button key={d.id} onClick={() => setUrl({ id: d.id })} className={`tile flex w-full cursor-pointer items-center justify-between gap-3 p-4 text-left hover:bg-raised ${d.id === shown ? "!bg-raised" : ""}`}>
                <span className="min-w-0">
                  <span className="block truncate text-[15px] font-semibold">{d.title || d.filename}</span>
                  <span className="block truncate text-[13px] text-faint">{d.filename}, {ago(d.updated_at)}</span>
                </span>
                {d.status !== "indexed" && <StatusBadge status={d.status} />}
              </button>
            ))}
          </div>
        }
        reader={shown && <FileReader key={shown} id={shown} onGone={() => setUrl({ id: null })} />}
      />
    </>
  );
}

function Sessions() {
  const { workspaceId, projectId } = useAppContext();
  const q = useQuery({
    queryKey: ["sessions", workspaceId, projectId],
    queryFn: () => apiFetch<any[]>(`/v1/memory/sessions?project_id=${projectId}&limit=50`),
    enabled: Boolean(workspaceId && projectId),
  });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorNote error={q.error} />;
  if (!q.data?.length) return <Empty title="No sessions yet">An agent that saves records with a session name appears here, with what it left unfinished.</Empty>;
  return (
    <div className="space-y-2">
      <ErrorNote error={q.error} />
      {q.data.map((s) => (
        <article key={s.episode_id} className="tile space-y-2 p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-[15px] font-semibold">{s.title}</h2>
            <span className="text-[13px] text-faint">{s.agent_name}, {ago(s.started_at)}</span>
          </div>
          {(s.summary || s.goal) && <RichText text={s.summary || s.goal} />}
          {s.unfinished_tasks?.length > 0 && (
            <div className="text-sm"><span className="text-amber-200">Left unfinished: </span><span className="text-soft">{s.unfinished_tasks.join("; ")}</span></div>
          )}
          {s.memory_events?.length > 0 && (
            <details className="border-t border-line pt-3">
              <summary className="cursor-pointer text-sm text-muted">{s.memory_events.length} saved {s.memory_events.length === 1 ? "record" : "records"}</summary>
              <div className="mt-4 space-y-5">
                {s.memory_events.map((m: any) => (
                  <section key={m.id} className="space-y-2">
                    <div className="flex flex-wrap items-center gap-3 text-sm">
                      <StatusBadge status={m.validation_status} />
                      <a className="text-accent underline underline-offset-4" href={`/knowledge?id=${m.id}`}>Open record</a>
                    </div>
                    <RichText text={m.content} />
                  </section>
                ))}
              </div>
            </details>
          )}
        </article>
      ))}
    </div>
  );
}

export default function KnowledgePage() {
  const { projectId, canEdit } = useAppContext();
  const [params, setUrl] = useUrlState();
  const tab = params.get("tab") || "records";
  return (
    <AppShell
      title="Knowledge"
      subtitle="Everything this project knows. Agents and people read the same records."
      actions={canEdit && projectId ? <Button onClick={() => setUrl({ new: "1" })}><Plus className="h-4 w-4" /> Write a record</Button> : undefined}
    >
      <div className="mb-4 border-b border-line pb-2">
        <Tabs
          label="Knowledge"
          value={tab}
          onChange={(v) => setUrl({ tab: v === "records" ? null : v, id: null, q: null, kind: null, status: null, page: null })}
          items={[{ value: "records", label: "Records" }, { value: "files", label: "Files" }, { value: "sessions", label: "Sessions" }]}
        />
      </div>
      {tab === "files" ? <Files /> : tab === "sessions" ? <Sessions /> : <Records />}
      <NewRecord open={params.get("new") === "1"} onClose={() => setUrl({ new: null }, true)} onSaved={(id) => setUrl({ new: null, tab: null, id })} />
    </AppShell>
  );
}
