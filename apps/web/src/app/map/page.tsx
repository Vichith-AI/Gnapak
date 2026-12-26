"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { ForceGraph } from "@/components/ForceGraph";
import { useAppContext } from "@/components/Providers";
import { Empty, ErrorNote, Loading } from "@/components/ui";
import { apiFetch } from "@/lib/api";

const words = (relation: string) => relation.toLowerCase().replaceAll("_", " ");

export default function MapPage() {
  const { workspaceId, projectId } = useAppContext();
  const [selected, setSelected] = useState<string | null>(null);
  const graph = useQuery({
    queryKey: ["graph", workspaceId, projectId],
    queryFn: () => apiFetch<{ nodes: any[]; edges: any[] }>(`/v1/projects/${projectId}/entities`),
    enabled: Boolean(workspaceId && projectId),
  });
  const edges = graph.data?.edges || [];
  const linked = new Set(edges.flatMap((e) => [e.source_id, e.target_id]));
  const nodes = (graph.data?.nodes || []).filter((n) => linked.has(n.id));
  const alone = (graph.data?.nodes || []).filter((n) => !linked.has(n.id));
  const name = (id: string) => graph.data?.nodes.find((n) => n.id === id)?.name ?? "";
  const mine = edges.filter((e) => e.source_id === selected || e.target_id === selected);

  return (
    <AppShell title="Map" subtitle="Which parts of the project use or depend on each other, as far as the records say so.">
      <ErrorNote error={graph.error} />
      {graph.isLoading && <Loading />}
      {graph.data && edges.length === 0 && <Empty title="No links yet">A link appears when a record says plainly that one named thing uses or depends on another.</Empty>}
      {edges.length > 0 && (
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
          <div className="tile p-3">
            <ForceGraph
              nodes={nodes.map((n) => ({ id: n.id, label: n.name, group: n.entity_type }))}
              links={edges.map((e) => ({ source: e.source_id, target: e.target_id, label: words(e.relation_type) }))}
              selected={selected}
              onSelect={setSelected}
              className="h-[56vh] min-h-80"
            />
          </div>
          <div className="tile space-y-4 p-5">
            <h2 className="display text-xl">{selected ? name(selected) : `${edges.length} ${edges.length === 1 ? "link" : "links"}`}</h2>
            <ul className="space-y-2 text-sm leading-relaxed text-soft">
              {(selected ? mine : edges.slice(0, 20)).map((e) => <li key={e.id}>{name(e.source_id)} <span className="text-accent">{words(e.relation_type)}</span> {name(e.target_id)}</li>)}
            </ul>
            {selected && <Link className="text-sm underline underline-offset-4" href={`/knowledge?q=${encodeURIComponent(name(selected))}`}>Records about {name(selected)}</Link>}
          </div>
        </div>
      )}
      {alone.length > 0 && (
        <section className="mt-8">
          <h2 className="mb-3 text-sm font-semibold text-muted">Mentioned, but not linked to anything</h2>
          <div className="flex flex-wrap gap-2">
            {alone.map((n) => <Link key={n.id} href={`/knowledge?q=${encodeURIComponent(n.name)}`} className="flex min-h-9 items-center rounded-control bg-surface px-3 text-[13px] text-soft hover:bg-raised">{n.name}</Link>)}
          </div>
        </section>
      )}
    </AppShell>
  );
}
