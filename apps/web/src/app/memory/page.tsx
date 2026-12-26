"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Button, Card, Input, Select, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function MemoryExplorerPage() {
  const { workspaceId, projectId } = useAppContext();
  const [statusFilter, setStatusFilter] = useState("");
  const [tab, setTab] = useState<"facts" | "decisions" | "episodes" | "events">("facts");
  const [supersedeId, setSupersedeId] = useState<string | null>(null);
  const [replacementText, setReplacementText] = useState("");

  const memQ = useQuery({
    queryKey: ["memory", workspaceId, projectId, statusFilter],
    queryFn: () => {
      const qs = new URLSearchParams({ project_id: projectId! });
      if (statusFilter) qs.set("status", statusFilter);
      return apiFetch<any>(`/v1/memory?${qs.toString()}`, { workspaceId });
    },
    enabled: Boolean(workspaceId && projectId),
  });

  const mutateMem = useMutation({
    mutationFn: ({
      id,
      operation,
      replacement_content,
      reason,
    }: {
      id: string;
      operation: string;
      replacement_content?: string;
      reason?: string;
    }) =>
      apiFetch(`/v1/memory/${id}`, {
        method: "PATCH",
        workspaceId,
        body: JSON.stringify({ operation, replacement_content, reason: reason || "" }),
      }),
    onSuccess: () => {
      setSupersedeId(null);
      setReplacementText("");
      memQ.refetch();
    },
  });

  const data = memQ.data || {};
  const facts: any[] = data.facts || [];
  const decisions: any[] = data.decisions || [];
  const episodes: any[] = data.episodes || [];
  const events: any[] = data.memory_events || [];

  return (
    <AppShell
      title="Memory Explorer"
      subtitle="Inspect, verify, reject, and bitemporally supersede facts, decisions, episodes, and events."
      actions={
        <Select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="text-xs">
          <option value="">All statuses</option>
          <option value="proposed">proposed</option>
          <option value="accepted">accepted</option>
          <option value="verified">verified</option>
          <option value="disputed">disputed</option>
          <option value="superseded">superseded</option>
          <option value="rejected">rejected</option>
        </Select>
      }
    >
      <div className="flex flex-wrap gap-2 border-b border-[#232933] pb-2">
        {[
          { k: "facts", label: `Facts (${facts.length})` },
          { k: "decisions", label: `Decisions (${decisions.length})` },
          { k: "episodes", label: `Episodes (${episodes.length})` },
          { k: "events", label: `Memory Events (${events.length})` },
        ].map((t) => (
          <Button
            key={t.k}
            size="sm"
            variant={tab === t.k ? "primary" : "secondary"}
            onClick={() => setTab(t.k as any)}
          >
            {t.label}
          </Button>
        ))}
      </div>

      {supersedeId && (
        <Card className="border-blue-800/60 space-y-2">
          <div className="text-xs font-medium">Supersede Memory Record ({supersedeId})</div>
          <div className="flex gap-2">
            <Input
              placeholder="Enter updated replacement fact or decision..."
              value={replacementText}
              onChange={(e) => setReplacementText(e.target.value)}
            />
            <Button
              onClick={() =>
                mutateMem.mutate({
                  id: supersedeId,
                  operation: "supersede",
                  replacement_content: replacementText,
                  reason: "Updated in Memory Explorer",
                })
              }
              disabled={!replacementText.trim()}
            >
              Confirm Supersede
            </Button>
            <Button variant="secondary" onClick={() => setSupersedeId(null)}>
              Cancel
            </Button>
          </div>
        </Card>
      )}

      {tab === "facts" && (
        <div className="space-y-2">
          {facts.map((f) => (
            <Card key={f.id} className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <StatusBadge status={f.status} />
                  <Badge>{f.fact_type}</Badge>
                  <span className="text-xs font-mono text-[#8b95a5]">{f.topic}</span>
                </div>
                <div className="flex gap-1.5">
                  <Button size="sm" variant="secondary" onClick={() => mutateMem.mutate({ id: f.id, operation: "verify" })}>
                    Verify
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => setSupersedeId(f.id)}>
                    Supersede
                  </Button>
                  <Button size="sm" variant="danger" onClick={() => mutateMem.mutate({ id: f.id, operation: "reject" })}>
                    Reject
                  </Button>
                </div>
              </div>
              <div className="text-sm">{f.statement}</div>
              {f.evidence?.length > 0 && (
                <div className="text-xs text-[#8b95a5] border-l-2 border-[#2a313d] pl-2.5">
                  Evidence ({f.evidence[0].stance}): {f.evidence[0].excerpt}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}

      {tab === "decisions" && (
        <div className="space-y-2">
          {decisions.map((d) => (
            <Card key={d.id} className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <StatusBadge status={d.status} />
                  <span className="text-sm font-medium">{d.title}</span>
                </div>
                <div className="flex gap-1.5">
                  <Button size="sm" variant="secondary" onClick={() => mutateMem.mutate({ id: d.id, operation: "approve" })}>
                    Accept
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => setSupersedeId(d.id)}>
                    Supersede
                  </Button>
                </div>
              </div>
              <div className="text-xs text-[#cbd5e1]">{d.summary}</div>
              {d.rationale && <div className="text-xs text-[#8b95a5]">Rationale: {d.rationale}</div>}
            </Card>
          ))}
        </div>
      )}

      {tab === "episodes" && (
        <div className="space-y-2">
          {episodes.map((ep) => (
            <Card key={ep.id} className="space-y-1.5">
              <div className="flex items-center justify-between">
                <div className="text-sm font-medium">
                  {ep.title} <span className="text-xs font-mono text-[#8b95a5]">({ep.agent_name})</span>
                </div>
                <StatusBadge status={ep.status} />
              </div>
              <div className="text-xs text-[#cbd5e1]">{ep.summary || "Session active"}</div>
              {ep.unfinished_tasks?.length > 0 && (
                <div className="text-xs text-amber-300">
                  Unfinished: {ep.unfinished_tasks.join(" · ")}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}

      {tab === "events" && (
        <div className="space-y-2">
          {events.map((ev) => (
            <Card key={ev.id} className="flex items-center justify-between gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <StatusBadge status={ev.validation_status} />
                  <Badge tone="blue">{ev.memory_type}</Badge>
                  <span className="text-xs font-mono text-[#8b95a5]">{ev.operation}</span>
                </div>
                <div className="text-sm">{ev.content}</div>
              </div>
              <div className="flex gap-1.5 shrink-0">
                <Button size="sm" variant="secondary" onClick={() => mutateMem.mutate({ id: ev.id, operation: "approve" })}>
                  Approve
                </Button>
                <Button size="sm" variant="danger" onClick={() => mutateMem.mutate({ id: ev.id, operation: "reject" })}>
                  Reject
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}
    </AppShell>
  );
}
