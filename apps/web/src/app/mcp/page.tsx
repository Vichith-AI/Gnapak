"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Button, Card, Input, StatusBadge } from "@/components/ui";
import { apiFetch, MCP_URL } from "@/lib/api";

export default function McpConnectionsPage() {
  const { workspaceId, projectId } = useAppContext();
  const [keyName, setKeyName] = useState("");
  const [scopes, setScopes] = useState("read,write,mcp");
  const [createdSecret, setCreatedSecret] = useState<string | null>(null);

  const keysQ = useQuery({
    queryKey: ["api-keys", workspaceId],
    queryFn: () => apiFetch<any[]>(`/v1/workspaces/${workspaceId}/api-keys`),
    enabled: Boolean(workspaceId),
  });

  const connsQ = useQuery({
    queryKey: ["mcp-connections", workspaceId],
    queryFn: () => apiFetch<any>("/v1/mcp/connections", { workspaceId }),
    enabled: Boolean(workspaceId),
  });

  const createKey = useMutation({
    mutationFn: () =>
      apiFetch<any>(`/v1/workspaces/${workspaceId}/api-keys`, {
        method: "POST",
        body: JSON.stringify({
          name: keyName,
          project_id: projectId || null,
          scopes: scopes.split(",").map((s) => s.trim()).filter(Boolean),
        }),
      }),
    onSuccess: (data) => {
      setCreatedSecret(data.secret_key);
      setKeyName("");
      keysQ.refetch();
    },
  });

  const revokeKey = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/v1/workspaces/${workspaceId}/api-keys/${id}`, { method: "DELETE" }),
    onSuccess: () => keysQ.refetch(),
  });

  const endpoint = connsQ.data?.endpoint || MCP_URL;
  const snippet = JSON.stringify(
    {
      mcpServers: {
        gnapak: {
          type: "streamable-http",
          url: endpoint,
          headers: {
            Authorization: `Bearer ${createdSecret || "ctx_live_YOUR_API_KEY"}`,
          },
        },
      },
    },
    null,
    2
  );

  return (
    <AppShell
      title="MCP Connections"
      subtitle="Manage scoped API keys, remote Streamable HTTP MCP clients, and connection instructions."
    >
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card className="space-y-3">
          <h2 className="text-sm font-semibold">Remote MCP Endpoint</h2>
          <div className="rounded border border-[#232933] bg-[#0d1014] px-3 py-2 font-mono text-xs flex items-center justify-between">
            <span>{endpoint}</span>
            <Badge tone="blue">streamable-http</Badge>
          </div>
          <div className="text-[11px] text-[#8b95a5]">
            Claude Code / Cursor / Windsurf Configuration
          </div>
          <pre className="rounded border border-[#232933] bg-[#0d1014] p-3 text-xs overflow-x-auto">
            {snippet}
          </pre>
        </Card>

        <Card className="space-y-3">
          <h2 className="text-sm font-semibold">Create Scoped API Key</h2>
          <div className="space-y-2">
            <Input
              placeholder="Agent / client name (e.g. Claude Code)"
              value={keyName}
              onChange={(e) => setKeyName(e.target.value)}
            />
            <Input
              placeholder="Scopes comma-separated (read,write,mcp)"
              value={scopes}
              onChange={(e) => setScopes(e.target.value)}
            />
            <Button onClick={() => createKey.mutate()} disabled={!keyName.trim() || createKey.isPending}>
              Generate API Key
            </Button>
          </div>
          {createdSecret && (
            <div className="rounded border border-amber-700/60 bg-amber-950/30 p-3 text-xs space-y-1">
              <div className="font-semibold text-amber-300">
                Copy secret now — it will never be shown again:
              </div>
              <div className="font-mono break-all select-all text-[#e6ebf2]">{createdSecret}</div>
            </div>
          )}
        </Card>
      </div>

      <Card className="space-y-3">
        <h2 className="text-sm font-semibold">API Keys ({keysQ.data?.length || 0})</h2>
        <div className="divide-y divide-[#232933] text-xs">
          {(keysQ.data || []).map((k) => (
            <div key={k.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="font-medium text-sm">{k.name}</div>
                <div className="font-mono text-[#8b95a5]">
                  {k.key_prefix}•••••••• · scopes: {(k.scopes || []).join(", ")}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <StatusBadge status={k.revoked_at ? "revoked" : "active"} />
                {!k.revoked_at && (
                  <Button size="sm" variant="danger" onClick={() => revokeKey.mutate(k.id)}>
                    Revoke
                  </Button>
                )}
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Card className="space-y-3">
        <h2 className="text-sm font-semibold">
          Connected MCP Clients ({connsQ.data?.connections?.length || 0})
        </h2>
        <div className="divide-y divide-[#232933] text-xs">
          {(connsQ.data?.connections || []).map((c: any) => (
            <div key={c.id} className="py-2 flex items-center justify-between">
              <div>
                <div className="font-medium">{c.client_name}</div>
                <div className="font-mono text-[#8b95a5]">
                  {c.transport} · last seen {c.last_seen_at || "never"}
                </div>
              </div>
              <StatusBadge status={c.status} />
            </div>
          ))}
        </div>
      </Card>
    </AppShell>
  );
}
