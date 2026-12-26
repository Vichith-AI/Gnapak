"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { ForceGraph, groupColor } from "@/components/ForceGraph";
import { useAppContext } from "@/components/Providers";
import { Badge, Card, Select, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function KnowledgeGraphPage() {
  const { workspaceId, projectId } = useAppContext();
  const [entityType, setEntityType] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const graphQ = useQuery({
    queryKey: ["graph", workspaceId, projectId],
    queryFn: () => apiFetch<{ nodes: any[]; edges: any[] }>(`/v1/projects/${projectId}/entities`, { workspaceId }),
    enabled: Boolean(workspaceId && projectId),
  });
  const detailQ = useQuery({
    queryKey: ["entity-detail", workspaceId, projectId, selected],
    queryFn: () => apiFetch<any>(`/v1/projects/${projectId}/entities/${selected}`, { workspaceId }),
    enabled: Boolean(workspaceId && projectId && selected),
  });

  const all = graphQ.data?.nodes || [];
  const types = [...new Set(all.map((n) => n.entity_type as string))].sort();
  const shown = entityType ? all.filter((n) => n.entity_type === entityType) : all;
  const ids = new Set(shown.map((n) => n.id));
  const nodes = shown.map((n) => ({ id: n.id, label: n.name, group: n.entity_type }));
  const links = (graphQ.data?.edges || [])
    .filter((e) => ids.has(e.source_id) && ids.has(e.target_id))
    .map((e) => ({ source: e.source_id, target: e.target_id, label: e.relation_type }));
  const detail = selected ? detailQ.data : null;

  return (
    <AppShell
      title="How it connects"
      subtitle="Drag nodes, hover to trace links, click to inspect."
      actions={
        <Select aria-label="Entity type" value={entityType} onChange={(e) => setEntityType(e.target.value)} className="text-xs">
          <option value="">All entity types</option>
          {types.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </Select>
      }
    >
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
            <span>
              {nodes.length} entities · {links.length} links
            </span>
            {types.map((t) => (
              <span key={t} className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full" style={{ background: groupColor(t) }} />
                {t}
              </span>
            ))}
          </div>
          {nodes.length === 0 ? (
            <div className="flex h-96 items-center justify-center text-sm text-muted">
              {graphQ.isLoading ? "Loading…" : "No entities yet. Add documents or memories that describe how things relate."}
            </div>
          ) : (
            <ForceGraph nodes={nodes} links={links} selected={selected} onSelect={setSelected} className="h-[62vh] min-h-96" />
          )}
        </Card>

        <Card className="space-y-3 self-start">
          <h2 className="text-sm font-semibold">Inspector</h2>
          {!detail ? (
            <p className="text-xs text-muted">{selected ? "Loading…" : "Select a node to see its facts and links."}</p>
          ) : (
            <div className="space-y-3 text-xs">
              <div>
                <div className="text-lg font-semibold">{detail.entity.canonical_name}</div>
                <div className="mt-1 flex gap-1.5">
                  <Badge tone="blue">{detail.entity.entity_type}</Badge>
                  <StatusBadge status={detail.entity.status} />
                </div>
              </div>
              <div className="max-h-52 space-y-1.5 overflow-y-auto">
                {(detail.facts || []).map((f: any) => (
                  <div key={f.id} className="rounded-xl bg-well p-2.5">
                    {f.statement}
                  </div>
                ))}
              </div>
              {(detail.relationships || []).map((r: any) => (
                <div key={r.id} className="border-l-2 border-accent/40 pl-2.5">
                  {r.source} <span className="text-accent">{r.relation_type}</span> {r.target}
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </AppShell>
  );
}
