"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Search } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ForceGraph, groupColor } from "@/components/ForceGraph";
import { useAppContext } from "@/components/Providers";
import { Empty, ErrorNote, Input, Loading, Notice } from "@/components/ui";
import { apiFetch } from "@/lib/api";

type Node = { id: string; name: string; entity_type: string };
type Source = { id: string; type: "record" | "file"; title: string; excerpt: string; status: string };
type Edge = { id: string; source_id: string; target_id: string; relation_type: string; sources: Source[] };
type Graph = { nodes: Node[]; edges: Edge[]; truncated?: boolean };
const words = (value: string) => value.toLowerCase().replaceAll("_", " ");

function ProjectMap({ projectId, workspaceId }: { projectId: string; workspaceId: string }) {
  const [picked, setPicked] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const graph = useQuery({ queryKey: ["graph", workspaceId, projectId], queryFn: () => apiFetch<Graph>(`/v1/projects/${projectId}/entities`) });
  if (graph.isLoading) return <Loading />;
  if (graph.error) return <ErrorNote error={graph.error} />;
  if (!graph.data) return null;
  const { nodes, edges } = graph.data;
  const degree = (id: string) => edges.filter((e) => e.source_id === id || e.target_id === id).length;
  const connected = nodes.filter((n) => degree(n.id)).sort((a, b) => degree(b.id) - degree(a.id) || a.name.localeCompare(b.name));
  const alone = nodes.filter((n) => !degree(n.id));
  const selected = connected.find((n) => n.id === picked) || connected[0];
  const types = [...new Set(connected.map((n) => n.entity_type))].sort();
  const name = (id: string) => nodes.find((n) => n.id === id)?.name || "Unknown entity";
  const mine = edges.filter((e) => e.source_id === selected?.id || e.target_id === selected?.id)
    .sort((a, b) => `${name(a.source_id)} ${name(a.target_id)} ${a.relation_type}`.localeCompare(`${name(b.source_id)} ${name(b.target_id)} ${b.relation_type}`));
  const matching = connected.filter((n) => n.name.toLowerCase().includes(query.toLowerCase()));
  return (
    <div className="space-y-10">
      {graph.data.truncated && <Notice tone="amber">This is a bounded view of the project. Search Knowledge for entities beyond this map.</Notice>}
      {!edges.length && <Empty title="No current connections yet">Write an explicit relationship, such as “Harbour uses Redis.” Mentions and old claims alone do not create a current connection. Older projects may need the graph rebuild described in the deployment guide.</Empty>}
      {selected && (
        <>
          <section aria-label="Graph">
            <ForceGraph
              className="h-[62vh] min-h-[420px]"
              nodes={connected.map((n) => ({ id: n.id, label: n.name, group: n.entity_type }))}
              links={edges.map((e) => ({ source: e.source_id, target: e.target_id, label: words(e.relation_type) }))}
              selected={selected.id}
              onSelect={setPicked}
            />
            <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-faint">
              <span><b className="text-ink">{edges.length}</b> connections · <b className="text-ink">{connected.length}</b> entities</span>
              {types.map((t) => <span key={t} className="flex items-center gap-1.5 capitalize"><span className="h-2 w-2 rounded-full" style={{ background: groupColor(t) }} />{t}</span>)}
              <span className="ml-auto">Drag to move · Ctrl + scroll to zoom · click a dot for its evidence</span>
            </div>
          </section>
          <div className="grid grid-cols-1 items-start gap-10 lg:grid-cols-[260px_minmax(0,1fr)]">
            <aside className="min-w-0 lg:sticky lg:top-20">
              <div className="relative mb-2"><Search aria-hidden="true" className="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-faint" /><Input aria-label="Find an entity" placeholder="Find an entity" value={query} onChange={(e) => setQuery(e.target.value)} className="!pl-10" /></div>
              <div className="max-h-56 overflow-auto lg:max-h-[55vh]" aria-label="Connected entities">
                {matching.map((n) => <button key={n.id} onClick={() => setPicked(n.id)} aria-pressed={n.id === selected.id} className={`flex min-h-11 w-full cursor-pointer items-center justify-between gap-4 border-t border-line text-left text-sm ${n.id === selected.id ? "text-accent" : "text-soft hover:text-ink"}`}><span className="break-words">{n.name}</span><span className="font-mono text-xs text-faint">{degree(n.id)}</span></button>)}
                {!matching.length && <p className="py-3 text-sm text-muted">No connected entity matches.</p>}
              </div>
            </aside>
            <section className="min-w-0" aria-label={`Connections for ${selected.name}`}>
              <h2 className="display break-words text-3xl sm:text-5xl">{selected.name}</h2>
              <p className="mb-6 mt-2 text-sm text-muted">{mine.length} {mine.length === 1 ? "connection" : "connections"}, extracted from what is written. Each shows its source.</p>
              <ul aria-label="Connection evidence">
                {mine.map((e) => <li key={e.id} className="tile py-5">
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-lg"><button className="cursor-pointer text-left font-semibold [overflow-wrap:anywhere] hover:text-accent" onClick={() => setPicked(e.source_id)}>{name(e.source_id)}</button><span className="inline-flex items-center gap-2 font-mono text-xs text-accent">{words(e.relation_type)}<ArrowRight aria-hidden="true" className="h-3.5 w-3.5" /></span><button className="cursor-pointer text-left font-semibold [overflow-wrap:anywhere] hover:text-accent" onClick={() => setPicked(e.target_id)}>{name(e.target_id)}</button></div>
                  {(e.sources || []).map((s) => <div key={s.type + s.id} className="mt-3 border-l border-accent/40 pl-4"><blockquote className="break-words text-sm leading-relaxed text-muted">{s.excerpt}</blockquote><Link className="mt-1 inline-block py-1 text-xs text-soft underline underline-offset-4 [overflow-wrap:anywhere] hover:text-accent" href={s.type === "file" ? `/knowledge?tab=files&id=${s.id}` : `/knowledge?id=${s.id}`}>{s.title}</Link><span className="ml-3 text-xs text-faint">{["approved", "consolidated"].includes(s.status) ? "reviewed" : s.type === "file" ? "from a file" : "awaiting review"}</span></div>)}
                </li>)}
              </ul>
            </section>
          </div>
        </>
      )}
      {alone.length > 0 && <details className="border-t border-line pt-5"><summary className="eyebrow cursor-pointer">{alone.length} mentioned, without a current connection</summary><div className="mt-4 flex flex-wrap gap-x-5 gap-y-1">{alone.map((n) => <Link key={n.id} href={`/knowledge?q=${encodeURIComponent(n.name)}`} className="py-2 text-sm text-muted hover:text-accent">{n.name}</Link>)}</div></details>}
    </div>
  );
}

export default function MapPage() {
  const { workspaceId, projectId } = useAppContext();
  return <AppShell title="Map" subtitle="Current connections, with the words and sources behind each one.">
    {workspaceId && projectId ? <ProjectMap key={`${workspaceId}:${projectId}`} workspaceId={workspaceId} projectId={projectId} /> : <Empty title="Choose a project">Open a project to see its connections.</Empty>}
  </AppShell>;
}
