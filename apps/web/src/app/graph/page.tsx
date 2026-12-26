"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Card, Select, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function KnowledgeGraphPage() {
  const { workspaceId, projectId } = useAppContext();
  const [entityType, setEntityType] = useState("");
  const [selectedNode, setSelectedNode] = useState<string | null>(null);

  const graphQ = useQuery({
    queryKey: ["graph", workspaceId, projectId, entityType],
    queryFn: () => {
      const qs = entityType ? `?entity_type=${encodeURIComponent(entityType)}` : "";
      return apiFetch<{ nodes: any[]; edges: any[] }>(
        `/v1/projects/${projectId}/entities${qs}`,
        { workspaceId }
      );
    },
    enabled: Boolean(workspaceId && projectId),
  });

  const detailQ = useQuery({
    queryKey: ["entity-detail", workspaceId, projectId, selectedNode],
    queryFn: () =>
      apiFetch<any>(`/v1/projects/${projectId}/entities/${encodeURIComponent(selectedNode!)}`, {
        workspaceId,
      }),
    enabled: Boolean(workspaceId && projectId && selectedNode),
  });

  const nodes = graphQ.data?.nodes || [];
  const edges = graphQ.data?.edges || [];

  // Deterministic circular/ring layout for crisp readable SVG rendering
  const positions = useMemo(() => {
    const map: Record<string, { x: number; y: number }> = {};
    const cx = 360;
    const cy = 230;
    const count = Math.max(nodes.length, 1);
    nodes.forEach((n, idx) => {
      const angle = (2 * Math.PI * idx) / count;
      const radius = idx % 2 === 0 ? 170 : 105;
      map[n.id] = {
        x: cx + Math.cos(angle) * radius,
        y: cy + Math.sin(angle) * radius,
      };
    });
    return map;
  }, [nodes]);

  return (
    <AppShell
      title="Knowledge Graph"
      subtitle="Explore extracted entities, recursive dependencies, and evidence provenance."
      actions={
        <Select value={entityType} onChange={(e) => setEntityType(e.target.value)} className="text-xs">
          <option value="">All entity types</option>
          <option value="component">component</option>
          <option value="service">service</option>
          <option value="model">model</option>
          <option value="framework">framework</option>
        </Select>
      }
    >
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card className="lg:col-span-2">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs text-[#8b95a5]">
              {nodes.length} entities · {edges.length} active relationships
            </span>
          </div>
          {nodes.length === 0 ? (
            <div className="h-96 flex items-center justify-center text-xs text-[#8b95a5]">
              No entities indexed for this project yet.
            </div>
          ) : (
            <svg viewBox="0 0 720 460" className="w-full h-[420px] rounded bg-[#0d1014] border border-[#232933]">
              <defs>
                <marker id="arrow" markerWidth="8" markerHeight="8" refX="16" refY="3" orient="auto">
                  <path d="M0,0 L0,6 L7,3 z" fill="#475569" />
                </marker>
              </defs>
              {edges.map((e) => {
                const s = positions[e.source_id];
                const t = positions[e.target_id];
                if (!s || !t) return null;
                const mx = (s.x + t.x) / 2;
                const my = (s.y + t.y) / 2;
                return (
                  <g key={e.id}>
                    <line
                      x1={s.x}
                      y1={s.y}
                      x2={t.x}
                      y2={t.y}
                      stroke="#334155"
                      strokeWidth={1.5}
                      markerEnd="url(#arrow)"
                    />
                    <text x={mx} y={my - 4} fill="#64748b" fontSize="9" textAnchor="middle">
                      {e.relation_type}
                    </text>
                  </g>
                );
              })}
              {nodes.map((n) => {
                const pos = positions[n.id];
                if (!pos) return null;
                const active = selectedNode === n.id || selectedNode === n.name;
                return (
                  <g
                    key={n.id}
                    onClick={() => setSelectedNode(n.id)}
                    className="cursor-pointer"
                  >
                    <circle
                      cx={pos.x}
                      cy={pos.y}
                      r={active ? 16 : 12}
                      fill={active ? "#2563eb" : "#1e293b"}
                      stroke={active ? "#93c5fd" : "#475569"}
                      strokeWidth={2}
                    />
                    <text
                      x={pos.x}
                      y={pos.y + 24}
                      fill="#e2e8f0"
                      fontSize="11"
                      textAnchor="middle"
                    >
                      {n.name}
                    </text>
                  </g>
                );
              })}
            </svg>
          )}
        </Card>

        <Card className="space-y-3">
          <h2 className="text-sm font-semibold">Entity Inspector</h2>
          {!selectedNode ? (
            <p className="text-xs text-[#8b95a5]">Click any node in the graph to inspect linked facts and edges.</p>
          ) : !detailQ.data ? (
            <p className="text-xs text-[#8b95a5]">Loading entity details...</p>
          ) : (
            <div className="space-y-3 text-xs">
              <div>
                <div className="text-sm font-semibold">{detailQ.data.entity.canonical_name}</div>
                <div className="flex gap-1.5 mt-1">
                  <Badge tone="blue">{detailQ.data.entity.entity_type}</Badge>
                  <StatusBadge status={detailQ.data.entity.status} />
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase text-[#8b95a5] mb-1">
                  Facts ({detailQ.data.facts?.length || 0})
                </div>
                <div className="space-y-1.5 max-h-40 overflow-y-auto">
                  {(detailQ.data.facts || []).map((f: any) => (
                    <div key={f.id} className="rounded border border-[#232933] bg-[#0d1014] p-2">
                      {f.statement}
                    </div>
                  ))}
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase text-[#8b95a5] mb-1">
                  Relationships ({detailQ.data.relationships?.length || 0})
                </div>
                <div className="space-y-1">
                  {(detailQ.data.relationships || []).map((r: any) => (
                    <div key={r.id} className="rounded border border-[#232933] bg-[#0d1014] p-1.5 font-mono text-[11px]">
                      {r.source} --[{r.relation_type}]--&gt; {r.target}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </Card>
      </div>
    </AppShell>
  );
}
