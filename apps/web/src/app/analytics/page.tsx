"use client";

import { useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Card } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function AnalyticsPage() {
  const { workspaceId, projectId } = useAppContext();

  const usageQ = useQuery({
    queryKey: ["analytics", workspaceId, projectId],
    queryFn: () => {
      const qs = projectId ? `?project_id=${projectId}` : "";
      return apiFetch<any>(`/v1/usage${qs}`, { workspaceId });
    },
    enabled: Boolean(workspaceId),
  });

  const data = usageQ.data || {};
  const retrieval = data.retrieval || {};
  const breakdown: any[] = data.usage_breakdown || [];
  const queries: any[] = data.recent_queries || [];

  return (
    <AppShell
      title="Analytics"
      subtitle="Real-time telemetry from PostgreSQL retrieval logs and ingestion usage records."
    >
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Card>
          <div className="text-[11px] uppercase text-muted">Total Retrieval Queries</div>
          <div className="text-2xl font-mono font-semibold mt-1">{retrieval.total_queries ?? 0}</div>
        </Card>
        <Card>
          <div className="text-[11px] uppercase text-muted">Avg Retrieval Latency</div>
          <div className="text-2xl font-mono font-semibold mt-1">{retrieval.avg_latency_ms ?? 0} ms</div>
        </Card>
        <Card>
          <div className="text-[11px] uppercase text-muted">Total Context Tokens Served</div>
          <div className="text-2xl font-mono font-semibold mt-1">
            {retrieval.total_tokens_returned ?? 0}
          </div>
        </Card>
      </div>

      <Card className="space-y-3">
        <h2 className="text-sm font-semibold">Usage Metering Breakdown</h2>
        <div className="divide-y divide-line text-xs">
          {breakdown.length === 0 ? (
            <div className="text-muted py-2">No usage records recorded yet.</div>
          ) : (
            breakdown.map((b) => (
              <div key={b.metric_type} className="py-2 flex items-center justify-between font-mono">
                <span>{b.metric_type}</span>
                <span>
                  {b.total_quantity} · ${b.estimated_cost_usd}
                </span>
              </div>
            ))
          )}
        </div>
      </Card>

      <Card className="space-y-3">
        <h2 className="text-sm font-semibold">Recent Queries</h2>
        <div className="divide-y divide-line text-xs">
          {queries.map((q) => (
            <div key={q.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
              <span className="truncate max-w-xl">{q.query}</span>
              <div className="flex items-center gap-2 font-mono">
                <Badge tone="blue">{q.channel}</Badge>
                <span>{q.total_latency_ms} ms</span>
                <span className="text-muted">{q.tokens_returned} tok</span>
              </div>
            </div>
          ))}
        </div>
      </Card>
    </AppShell>
  );
}
