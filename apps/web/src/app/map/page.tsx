"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Search } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ConnectionDiagram } from "@/components/ConnectionDiagram";
import { useAppContext } from "@/components/Providers";
import { Badge, Empty, ErrorNote, Input, Loading, Notice, Tabs } from "@/components/ui";
import { apiFetch } from "@/lib/api";
import { useWide } from "@/lib/url";

type Node = { id: string; name: string; entity_type: string };
type Source = { id: string; type: "record" | "file"; title: string; excerpt: string; status: string };
type Edge = { id: string; source_id: string; target_id: string; relation_type: string; sources: Source[] };
type Graph = { nodes: Node[]; edges: Edge[]; truncated?: boolean };
const words = (value: string) => value.toLowerCase().replaceAll("_", " ");

function ProjectMap({ projectId, workspaceId }: { projectId: string; workspaceId: string }) {
  const [picked, setPicked] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"diagram" | "list" | null>(null);
  const wide = useWide();
  const graph = useQuery({ queryKey: ["graph", workspaceId, projectId], queryFn: () => apiFetch<Graph>(`/v1/projects/${projectId}/entities`) });
  if (graph.isLoading) return <Loading />;
  if (graph.error) return <ErrorNote error={graph.error} />;
  if (!graph.data) return null;
  const { nodes, edges } = graph.data;
  const degree = (id: string) => edges.filter((e) => e.source_id === id || e.target_id === id).length;
  const connected = nodes.filter((n) => degree(n.id)).sort((a, b) => degree(b.id) - degree(a.id) || a.name.localeCompare(b.name));
  const alone = nodes.filter((n) => !degree(n.id));
  const selected = connected.find((n) => n.id === picked) || connected[0];
  const name = (id: string) => nodes.find((n) => n.id === id)?.name || "Unknown entity";
  const mine = edges.filter((e) => e.source_id === selected?.id || e.target_id === selected?.id)
    .sort((a, b) => `${name(a.source_id)} ${name(a.target_id)} ${a.relation_type}`.localeCompare(`${name(b.source_id)} ${name(b.target_id)} ${b.relation_type}`));
  const matching = connected.filter((n) => n.name.toLowerCase().includes(query.toLowerCase()));
  const shown = mode || (wide ? "diagram" : "list");
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted"><span className="font-semibold text-ink">{edges.length}</span> current {edges.length === 1 ? "connection" : "connections"}<span aria-hidden="true"> · </span>{connected.length} connected {connected.length === 1 ? "entity" : "entities"}</p>
        <Badge>Source-backed links</Badge>
      </div>
      <Notice tone="amber">Connections are extracted from what is written, not independently verified. Rejected, replaced, reported or explicitly denied sources do not establish a current link.</Notice>
      {graph.data.truncated && <Notice tone="amber">This is a bounded view of the project. Search Knowledge for entities beyond this map.</Notice>}
      {!edges.length && <Empty title="No current connections yet">Write an explicit relationship, such as “Harbour uses Redis.” Mentions and old claims alone do not create a current connection. Older projects may need the graph rebuild described in the deployment guide.</Empty>}
      {selected && (
        <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[240px_minmax(0,1fr)]">
          <aside className="min-w-0 space-y-3 lg:sticky lg:top-20">
            <div className="relative"><Search aria-hidden="true" className="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-faint" /><Input aria-label="Find an entity" placeholder="Find an entity" value={query} onChange={(e) => setQuery(e.target.value)} className="!pl-10" /></div>
            <div className="flex max-h-64 gap-2 overflow-auto pb-1 lg:max-h-[65vh] lg:flex-col" aria-label="Connected entities">
              {matching.map((n) => <button key={n.id} onClick={() => setPicked(n.id)} aria-pressed={n.id === selected.id} className={`flex min-h-12 shrink-0 items-center justify-between gap-4 rounded-control px-4 py-3 text-left text-sm lg:shrink ${n.id === selected.id ? "bg-raised text-accent" : "bg-surface text-soft hover:bg-raised"}`}><span className="max-w-56 break-words">{n.name}</span><span className="text-xs tabular-nums text-muted">{degree(n.id)}</span></button>)}
              {!matching.length && <p className="p-3 text-sm text-muted">No connected entity matches. Try Knowledge for unlinked mentions.</p>}
            </div>
          </aside>
          <section className="min-w-0 space-y-4" aria-label={`Connections for ${selected.name}`}>
            <header className="flex flex-wrap items-start justify-between gap-3">
              <div><h2 className="display break-words text-2xl">{selected.name}</h2><p className="mt-1 text-sm text-muted">{mine.length} {mine.length === 1 ? "connection" : "connections"}. Arrows follow the written relationship.</p></div>
              <Tabs label="Map view" value={shown} onChange={(v) => setMode(v)} items={[{ value: "diagram", label: "Diagram" }, { value: "list", label: "List" }]} />
            </header>
            {shown === "diagram" && <ConnectionDiagram nodes={nodes} edges={edges} selected={selected.id} onSelect={setPicked} />}
            <ul className="space-y-3" aria-label="Connection evidence">
              {mine.map((e) => <li key={e.id} className="tile space-y-4 p-5">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[15px] leading-relaxed"><button className="min-w-0 max-w-full cursor-pointer [overflow-wrap:anywhere] text-left font-semibold hover:underline" onClick={() => setPicked(e.source_id)}>{name(e.source_id)}</button><span className="inline-flex items-center gap-2 text-accent"><span>{words(e.relation_type)}</span><ArrowRight aria-hidden="true" className="h-3.5 w-3.5" /></span><button className="min-w-0 max-w-full cursor-pointer [overflow-wrap:anywhere] text-left font-semibold hover:underline" onClick={() => setPicked(e.target_id)}>{name(e.target_id)}</button></div>
                <div className="space-y-4 border-t border-line pt-3">
                  {(e.sources || []).map((s) => <div key={s.type + s.id} className="space-y-2"><blockquote className="break-words border-l-2 border-accent/40 pl-3 text-sm leading-relaxed text-muted">{s.excerpt}</blockquote><Link className="inline-block min-h-11 max-w-full py-3 text-sm text-accent [overflow-wrap:anywhere] underline underline-offset-4" href={s.type === "file" ? `/knowledge?tab=files&id=${s.id}` : `/knowledge?id=${s.id}`}>Open {s.type}: {s.title}</Link><span className="ml-2 inline-block text-xs text-faint">{["approved", "consolidated"].includes(s.status) ? "Source reviewed" : s.type === "file" ? "Extracted from file" : "Source awaiting review"}</span></div>)}
                </div>
              </li>)}
            </ul>
            <Link className="inline-flex min-h-11 items-center text-sm text-muted underline underline-offset-4" href={`/knowledge?q=${encodeURIComponent(selected.name)}`}>Find all records about {selected.name}</Link>
          </section>
        </div>
      )}
      {alone.length > 0 && <details className="border-t border-line pt-5"><summary className="cursor-pointer text-sm font-semibold text-muted">{alone.length} mentioned, without a current connection</summary><p className="mt-3 text-sm leading-relaxed text-faint">A mention is not a relationship. These names may appear in historical or unlinked records.</p><div className="mt-3 flex flex-wrap gap-2">{alone.map((n) => <Link key={n.id} href={`/knowledge?q=${encodeURIComponent(n.name)}`} className="flex min-h-11 items-center rounded-control bg-surface px-3 text-sm text-soft hover:bg-raised">{n.name}</Link>)}</div></details>}
    </div>
  );
}

export default function MapPage() {
  const { workspaceId, projectId } = useAppContext();
  return <AppShell title="Map" subtitle="Current connections, with the words and sources behind each one.">
    {workspaceId && projectId ? <ProjectMap key={`${workspaceId}:${projectId}`} workspaceId={workspaceId} projectId={projectId} /> : <Empty title="Choose a project">Open a project to see its connections.</Empty>}
  </AppShell>;
}
