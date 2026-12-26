"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Button, Card, Input, Select, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function RetrievalPlaygroundPage() {
  const { workspaceId, projectId } = useAppContext();
  const [query, setQuery] = useState("Explain VSE architecture and key decisions");
  const [temporalMode, setTemporalMode] = useState("current");
  const [outputMode, setOutputMode] = useState("standard");
  const [maxTokens, setMaxTokens] = useState(4000);

  const searchMut = useMutation({
    mutationFn: () =>
      apiFetch<any>("/v1/search", {
        method: "POST",
        workspaceId,
        body: JSON.stringify({
          project_id: projectId,
          query,
          temporal_mode: temporalMode,
          output_mode: outputMode,
          max_tokens: maxTokens,
          include_sources: true,
          include_debug: true,
        }),
      }),
  });

  const res = searchMut.data;

  return (
    <AppShell
      title="Retrieval Playground"
      subtitle="Inspect query planning, hybrid channel candidates, RRF/reranking scores, latency, and citations."
    >
      <Card className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Input
            className="flex-1 min-w-[260px]"
            placeholder="Ask a question against project context..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <Select value={temporalMode} onChange={(e) => setTemporalMode(e.target.value)}>
            <option value="current">current</option>
            <option value="current_with_history">current_with_history</option>
            <option value="historical">historical</option>
          </Select>
          <Select value={outputMode} onChange={(e) => setOutputMode(e.target.value)}>
            <option value="compact">compact</option>
            <option value="standard">standard</option>
            <option value="detailed">detailed</option>
            <option value="evidence_only">evidence_only</option>
          </Select>
          <Input
            type="number"
            className="w-24"
            value={maxTokens}
            onChange={(e) => setMaxTokens(Number(e.target.value) || 4000)}
          />
          <Button onClick={() => searchMut.mutate()} disabled={!projectId || !query.trim() || searchMut.isPending}>
            {searchMut.isPending ? "Running..." : "Run Search"}
          </Button>
        </div>
        {searchMut.error && (
          <div className="text-xs text-red-400">{(searchMut.error as Error).message}</div>
        )}
      </Card>

      {res && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 space-y-4">
            <Card className="space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">Assembled Context</h2>
                <div className="flex gap-1.5">
                  <Badge tone="blue">{res.intent}</Badge>
                  <Badge>{res.tokens_used} tokens</Badge>
                </div>
              </div>
              <pre className="whitespace-pre-wrap text-xs rounded border border-[#232933] bg-[#0d1014] p-3 text-[#e2e8f0]">
                {res.answer}
              </pre>
            </Card>

            <Card className="space-y-2">
              <h2 className="text-sm font-semibold">Source Citations ({res.citations?.length || 0})</h2>
              <div className="space-y-2">
                {(res.citations || []).map((c: any, idx: number) => (
                  <div key={idx} className="rounded border border-[#232933] bg-[#0d1014] p-2.5 text-xs space-y-1">
                    <div className="flex items-center justify-between font-mono text-[11px] text-[#60a5fa]">
                      <span>{c.filename || c.evidence_type || "memory_event"}</span>
                      <span>{(c.heading_path || []).join(" > ")}</span>
                    </div>
                    <div className="text-[#cbd5e1]">{c.excerpt}</div>
                  </div>
                ))}
              </div>
            </Card>

            {res.historical_context?.length > 0 && (
              <Card className="space-y-2">
                <h2 className="text-sm font-semibold">Historical / Superseded Context</h2>
                {res.historical_context.map((h: any) => (
                  <div key={h.id} className="rounded border border-amber-900/40 bg-amber-950/20 p-2 text-xs">
                    <StatusBadge status={h.status} /> <span className="ml-2">{h.content}</span>
                  </div>
                ))}
              </Card>
            )}
          </div>

          <Card className="space-y-4 text-xs">
            <h2 className="text-sm font-semibold">Retrieval Trace & Scoring</h2>
            {res.debug && (
              <>
                <div>
                  <div className="text-[10px] uppercase text-[#8b95a5] mb-1">Total Latency</div>
                  <div className="text-lg font-mono font-semibold">{res.debug.total_latency_ms} ms</div>
                </div>
                <div>
                  <div className="text-[10px] uppercase text-[#8b95a5] mb-1">Per-Stage Latency (ms)</div>
                  <div className="space-y-1">
                    {Object.entries(res.debug.stage_latencies_ms || {}).map(([k, v]) => (
                      <div key={k} className="flex justify-between font-mono">
                        <span className="text-[#8b95a5]">{k}</span>
                        <span>{String(v)} ms</span>
                      </div>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] uppercase text-[#8b95a5] mb-1">Channel Candidates</div>
                  <div className="space-y-1">
                    {Object.entries(res.debug.candidate_counts || {}).map(([k, v]) => (
                      <div key={k} className="flex justify-between font-mono">
                        <span className="text-[#8b95a5]">{k}</span>
                        <span>{String(v)}</span>
                      </div>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] uppercase text-[#8b95a5] mb-1">Top Reranked IDs</div>
                  <div className="space-y-1">
                    {(res.debug.reranked_top || []).slice(0, 6).map((r: any) => (
                      <div key={r.id} className="flex justify-between font-mono text-[11px]">
                        <span className="truncate max-w-[160px]">{r.id}</span>
                        <span>{r.score}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            )}
          </Card>
        </div>
      )}
    </AppShell>
  );
}
