"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Card, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function OverviewPage() {
  const { workspaceId, projects } = useAppContext();

  const usageQ = useQuery({
    queryKey: ["usage", workspaceId],
    queryFn: () => apiFetch<any>("/v1/usage", { workspaceId }),
    enabled: Boolean(workspaceId),
  });

  const counts = usageQ.data?.counts || {};
  const retrieval = usageQ.data?.retrieval || {};
  const recentDocs: any[] = usageQ.data?.recent_documents || [];

  const stats = [
    { label: "Projects", value: counts.projects ?? projects.length },
    { label: "Indexed Documents", value: counts.documents ?? 0 },
    { label: "Indexed Chunks", value: counts.chunks ?? 0 },
    { label: "Facts & Decisions", value: (counts.facts ?? 0) + (counts.decisions ?? 0) },
    { label: "Entities", value: counts.entities ?? 0 },
    { label: "Episodes / Events", value: (counts.episodes ?? 0) + (counts.memory_events ?? 0) },
    { label: "Active MCP Clients", value: counts.active_mcp_connections ?? 0 },
    { label: "Retrieval Queries", value: retrieval.total_queries ?? 0 },
  ];

  return (
    <AppShell
      title="Overview"
      subtitle="Live operational state of your persistent context infrastructure."
    >
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {stats.map((s) => (
          <Card key={s.label}>
            <div className="text-[11px] uppercase tracking-wider text-[#8b95a5]">{s.label}</div>
            <div className="text-2xl font-semibold font-mono mt-1">{s.value}</div>
          </Card>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Projects</h2>
            <Link href="/projects" className="text-xs text-[#3b82f6] hover:underline">
              Manage projects
            </Link>
          </div>
          {projects.length === 0 ? (
            <p className="text-xs text-[#8b95a5]">No projects in this workspace yet.</p>
          ) : (
            <div className="divide-y divide-[#232933]">
              {projects.map((p) => (
                <div key={p.id} className="py-2 flex items-center justify-between gap-3">
                  <div>
                    <div className="text-sm font-medium">{p.name}</div>
                    <div className="text-xs text-[#8b95a5]">{p.description || p.slug}</div>
                  </div>
                  <span className="text-[11px] font-mono text-[#6e7787]">{p.id.slice(0, 8)}</span>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Recent Ingestion Activity</h2>
            <Link href="/knowledge" className="text-xs text-[#3b82f6] hover:underline">
              Open Knowledge
            </Link>
          </div>
          {recentDocs.length === 0 ? (
            <p className="text-xs text-[#8b95a5]">No documents uploaded yet.</p>
          ) : (
            <div className="divide-y divide-[#232933]">
              {recentDocs.map((d) => (
                <div key={d.id} className="py-2 flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-sm font-medium truncate">{d.title}</div>
                    <div className="text-xs font-mono text-[#8b95a5] truncate">{d.filename}</div>
                  </div>
                  <StatusBadge status={d.status} />
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </AppShell>
  );
}
