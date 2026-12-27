"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { clsx } from "clsx";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Flags, KINDS, Meta, useRefreshRecords, type RecordRow } from "@/components/records";
import { RichText } from "@/components/RichText";
import { Button, Empty, ErrorNote, Loading, Notice, Select, Tabs } from "@/components/ui";
import { apiFetch, send } from "@/lib/api";
import { useUrlState } from "@/lib/url";

const PAGE = 50;

export default function ReviewPage() {
  const { workspaceId, projectId, canEdit } = useAppContext();
  const [params, setUrl] = useUrlState();
  const refresh = useRefreshRecords();
  const kind = params.get("kind") || "";
  const author = params.get("author") || "";
  const show = params.get("show") || "all";
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [said, setSaid] = useState<string | null>(null);

  const search = new URLSearchParams({ project_id: projectId || "", limit: String(PAGE) });
  if (kind) search.set("kind", kind);
  if (author) search.set("author", author);
  if (show !== "all") search.set("flagged", show === "look" ? "true" : "false");
  const key = search.toString();
  const q = useQuery({
    queryKey: ["review", workspaceId, key],
    queryFn: () => apiFetch<any>(`/v1/review?${key}`),
    enabled: Boolean(workspaceId && projectId),
    placeholderData: (old) => old,
  });
  useEffect(() => setPicked(new Set()), [key]);
  const items: RecordRow[] = q.data?.items || [];
  const chosen = items.filter((i) => picked.has(i.id));

  const decide = useMutation({
    mutationFn: ({ ids, operation }: { ids: string[]; operation: "approve" | "reject" }) => send<any>("POST", "/v1/review", { ids, operation }),
    onSuccess: (res, { operation }) => {
      const n = res.done.length;
      const failed = res.failed.length ? ` ${res.failed.length} could not be changed: ${res.failed[0].message}` : "";
      setSaid(`${n} ${n === 1 ? "record" : "records"} ${operation === "approve" ? "approved" : "rejected"}.${failed}`);
      setPicked(new Set());
      refresh();
    },
  });
  const toggle = (set: Set<string>, id: string) => {
    const next = new Set(set);
    if (!next.delete(id)) next.add(id);
    return next;
  };
  const all = items.length > 0 && chosen.length === items.length;

  return (
    <AppShell title="Review" subtitle="Agents can already read these records. Approving one tells them, and you, that a person checked it.">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Tabs
          label="Which records"
          value={show}
          onChange={(v) => setUrl({ show: v === "all" ? null : v })}
          items={[{ value: "all", label: "Everything", count: q.data?.waiting }, { value: "look", label: "Needs a closer look" }, { value: "clear", label: "No conflicts" }]}
        />
        <div className="flex flex-wrap gap-2">
          <Select aria-label="Kind" value={kind} onChange={(e) => setUrl({ kind: e.target.value || null })}>
            <option value="">Every kind</option>
            {q.data?.kinds?.fact > 0 && <option value="fact">File statements ({q.data.kinds.fact})</option>}
            {KINDS.filter((k) => q.data?.kinds?.[k.value]).map((k) => <option key={k.value} value={k.value}>{k.label} ({q.data.kinds[k.value]})</option>)}
          </Select>
          <Select aria-label="Saved by" className="max-w-44" value={author} onChange={(e) => setUrl({ author: e.target.value || null })}>
            <option value="">Saved by anyone</option>
            {Object.entries(q.data?.authors || {}).map(([name, n]) => <option key={name} value={name}>{name} ({String(n)})</option>)}
          </Select>
        </div>
      </div>

      <div className="space-y-3" aria-live="polite">
        <ErrorNote error={q.error || decide.error} />
        {said && !decide.error && <Notice tone="green">{said}</Notice>}
      </div>
      {q.isLoading && <Loading />}
      {q.data && items.length === 0 && <Empty title="Nothing waits for you">New records from agents show up here.</Empty>}

      {items.length > 0 && (
        <>
          {canEdit && (
            <div className="sticky top-16 z-20 -mx-4 mb-2 flex min-h-16 flex-wrap items-center justify-between gap-2 border-b border-line bg-night px-4 py-2.5 sm:mx-0 sm:px-0">
              <label className="flex min-h-11 cursor-pointer items-center gap-3 pl-4 text-sm text-soft">
                <input type="checkbox" className="h-5 w-5 accent-accent" checked={all} onChange={() => setPicked(all ? new Set() : new Set(items.map((i) => i.id)))} />
                {chosen.length ? `${chosen.length} chosen` : `Choose all ${items.length}`}
              </label>
              <div className="flex gap-2">
                <Button size="sm" disabled={!chosen.length || decide.isPending} onClick={() => decide.mutate({ ids: chosen.map((c) => c.id), operation: "approve" })}>Approve</Button>
                <Button size="sm" variant="danger" disabled={!chosen.length || decide.isPending} onClick={() => decide.mutate({ ids: chosen.map((c) => c.id), operation: "reject" })}>Reject</Button>
              </div>
            </div>
          )}
          <ul className="space-y-2">
            {items.map((row) => {
              const isOpen = open.has(row.id);
              return (
                <li key={row.id} className={clsx("tile flex gap-1 pr-4 sm:pr-6", picked.has(row.id) && "!bg-raised")}>
                  {canEdit && (
                    <label className="flex cursor-pointer items-start p-4 pr-2 pt-5">
                      <input type="checkbox" className="h-5 w-5 accent-accent" aria-label={`Choose ${row.title}`} checked={picked.has(row.id)} onChange={() => setPicked(toggle(picked, row.id))} />
                    </label>
                  )}
                  <div className="min-w-0 flex-1 py-4 pl-2">
                    <button className="block w-full cursor-pointer text-left" aria-expanded={isOpen} onClick={() => setOpen(toggle(open, row.id))}>
                      <span className="text-[15px] font-semibold leading-snug">{row.title}</span>
                      {!isOpen && row.preview && <span className="mt-1 line-clamp-2 block text-sm leading-relaxed text-muted">{row.preview}</span>}
                      <span className="mt-2 block"><Meta row={row} /></span>
                    </button>
                    {row.flags.length > 0 && <div className="mt-3 space-y-2"><Flags flags={row.flags} onOpen={(id) => window.open(`/knowledge?id=${id}`, "_blank", "noopener")} /></div>}
                    {isOpen && (
                      <div className="mt-4 space-y-5 border-t border-line pt-4">
                        <RichText text={row.content || ""} />
                        {canEdit && (
                          <div className="flex flex-wrap gap-2">
                            <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ ids: [row.id], operation: "approve" })}>{row.status === "disputed" ? "Still true" : "Approve"}</Button>
                            <Button size="sm" variant="danger" disabled={decide.isPending} onClick={() => decide.mutate({ ids: [row.id], operation: "reject" })}>Reject</Button>
                            <Button size="sm" variant="ghost" onClick={() => window.open(`/knowledge?id=${row.id}`, "_self")}>Correct the text</Button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
          {q.data.total > items.length && (
            <p className="pt-4 text-center text-sm text-faint">{(q.data.total - items.length).toLocaleString()} more come up when these are done.</p>
          )}
        </>
      )}
    </AppShell>
  );
}
