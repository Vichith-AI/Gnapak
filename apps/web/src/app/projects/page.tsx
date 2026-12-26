"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Button, Card, Input, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function ProjectsPage() {
  const { workspaceId, projects, projectId, setProjectId, refreshAll } = useAppContext();
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");

  const snapshotQ = useQuery({
    queryKey: ["snapshot", workspaceId, projectId],
    queryFn: () => apiFetch<any>(`/v1/projects/${projectId}/snapshot`, { workspaceId }),
    enabled: Boolean(workspaceId && projectId),
  });

  const createProj = useMutation({
    mutationFn: () =>
      apiFetch<any>("/v1/projects", {
        method: "POST",
        workspaceId,
        body: JSON.stringify({ name, description: desc, workspace_id: workspaceId }),
      }),
    onSuccess: (p) => {
      setName("");
      setDesc("");
      refreshAll();
      setProjectId(p.id);
    },
  });

  const refreshSnapshot = useMutation({
    mutationFn: () =>
      apiFetch<any>(`/v1/projects/${projectId}/snapshot?refresh=true`, { workspaceId }),
    onSuccess: () => snapshotQ.refetch(),
  });

  const snap = snapshotQ.data;

  return (
    <AppShell
      title="Projects"
      subtitle="Independent per-project knowledge bases, state snapshots, and active work."
    >
      <Card className="space-y-3">
        <h2 className="text-sm font-semibold">Create Project</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
          <Input placeholder="Project name (e.g. Vichith)" value={name} onChange={(e) => setName(e.target.value)} />
          <Input placeholder="Description" value={desc} onChange={(e) => setDesc(e.target.value)} />
          <Button onClick={() => createProj.mutate()} disabled={!name.trim() || createProj.isPending}>
            Create Project
          </Button>
        </div>
        {createProj.error && (
          <div className="text-xs text-red-400">{(createProj.error as Error).message}</div>
        )}
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card className="space-y-2">
          <h2 className="text-sm font-semibold">Workspace Projects ({projects.length})</h2>
          <div className="space-y-1.5">
            {projects.map((p) => (
              <button
                key={p.id}
                onClick={() => setProjectId(p.id)}
                className={`w-full text-left rounded border px-3 py-2 cursor-pointer transition-colors ${
                  p.id === projectId
                    ? "border-[#3b82f6] bg-[#162032]"
                    : "border-[#232933] bg-[#0d1014] hover:border-[#343d4b]"
                }`}
              >
                <div className="text-sm font-medium">{p.name}</div>
                <div className="text-xs text-[#8b95a5] line-clamp-2">{p.description || p.slug}</div>
                <div className="text-[10px] font-mono text-[#6e7787] mt-1">{p.id}</div>
              </button>
            ))}
          </div>
        </Card>

        <Card className="lg:col-span-2 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold">
                Project State Snapshot {snap ? `(v${snap.version_number})` : ""}
              </h2>
              <p className="text-xs text-[#8b95a5]">{snap?.current_status || "Select a project"}</p>
            </div>
            {projectId && (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => refreshSnapshot.mutate()}
                disabled={refreshSnapshot.isPending}
              >
                {refreshSnapshot.isPending ? "Rebuilding..." : "Rebuild Snapshot"}
              </Button>
            )}
          </div>

          {snap && (
            <div className="space-y-3 text-xs">
              <div>
                <div className="text-[#8b95a5] uppercase text-[10px] mb-1">Overview</div>
                <div className="rounded bg-[#0d1014] border border-[#232933] p-2.5">{snap.overview}</div>
              </div>
              <div>
                <div className="text-[#8b95a5] uppercase text-[10px] mb-1">Architecture Summary</div>
                <pre className="whitespace-pre-wrap rounded bg-[#0d1014] border border-[#232933] p-2.5 text-[#cbd5e1]">
                  {snap.architecture_summary}
                </pre>
              </div>
              <div>
                <div className="text-[#8b95a5] uppercase text-[10px] mb-1">Tech Stack</div>
                <div className="flex flex-wrap gap-1.5">
                  {(snap.tech_stack || []).map((t: string) => (
                    <Badge key={t} tone="blue">{t}</Badge>
                  ))}
                </div>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <div className="text-[#8b95a5] uppercase text-[10px] mb-1">
                    Key Decisions ({snap.key_decisions?.length || 0})
                  </div>
                  <div className="space-y-1.5">
                    {(snap.key_decisions || []).slice(0, 5).map((d: any) => (
                      <div key={d.id} className="rounded border border-[#232933] bg-[#0d1014] p-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium truncate">{d.title}</span>
                          <StatusBadge status={d.status} />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="text-[#8b95a5] uppercase text-[10px] mb-1">
                    Known Issues & Active Work
                  </div>
                  <div className="space-y-1.5">
                    {(snap.known_issues || []).map((i: any) => (
                      <div key={i.id} className="rounded border border-red-900/40 bg-red-950/20 p-2 text-red-200">
                        {i.statement}
                      </div>
                    ))}
                    {(snap.active_work || []).map((w: any, idx: number) => (
                      <div key={idx} className="rounded border border-[#232933] bg-[#0d1014] p-2">
                        {w.description}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}
        </Card>
      </div>
    </AppShell>
  );
}
