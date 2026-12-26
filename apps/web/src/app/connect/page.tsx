"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Button, Card, Input, StatusBadge } from "@/components/ui";
import { apiFetch, MCP_URL } from "@/lib/api";

type ClientName = "Claude Code" | "Cursor & others";

export default function McpConnectionsPage() {
  const { workspaceId, projectId } = useAppContext();
  const [keyName, setKeyName] = useState("");
  const [client, setClient] = useState<ClientName>("Claude Code");
  const [copied, setCopied] = useState<string | null>(null);
  const [allProjects, setAllProjects] = useState(false);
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
          project_id: allProjects ? null : projectId || null,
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
  const key = createdSecret || "ctx_live_YOUR_API_KEY";
  const clients = {
    "Claude Code": `claude mcp add --transport http gnapak ${endpoint} --header "Authorization: Bearer ${key}"`,
    "Cursor & others": JSON.stringify(
      { mcpServers: { gnapak: { type: "http", url: endpoint, headers: { Authorization: `Bearer ${key}` } } } },
      null,
      2
    ),
  };
  const snippet = clients[client];
  const copy = (label: string, text: string) =>
    navigator.clipboard.writeText(text).then(
      () => setCopied(label),
      () => setCopied(null)
    );

  return (
    <AppShell title="Give your agent a memory" subtitle="Connect any MCP client over HTTP. It sees only what its key's workspace holds.">
      <div role="tablist" className="flex gap-1 overflow-x-auto rounded-control border border-line bg-well p-1">
        {(Object.keys(clients) as ClientName[]).map((name) => (
          <button
            key={name}
            role="tab"
            aria-selected={client === name}
            onClick={() => setClient(name)}
            className={`cursor-pointer whitespace-nowrap rounded-[10px] border-b-2 px-4 py-2 text-[13px] font-semibold ${
              client === name ? "border-accent bg-surface text-ink" : "border-transparent text-muted hover:text-ink"
            }`}
          >
            {name}
          </button>
        ))}
      </div>

      <pre className="tile overflow-x-auto whitespace-pre-wrap break-all p-5 font-mono text-xs leading-relaxed">{snippet}</pre>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => copy("snippet", snippet)}>{copied === "snippet" ? "Copied" : "Copy setup"}</Button>
        <span className="break-all font-mono text-xs">{endpoint}</span>
        <Button variant="secondary" onClick={() => copy("url", endpoint)}>
          {copied === "url" ? "Copied" : "Copy URL"}
        </Button>
      </div>

      <div className="grid gap-4 pt-6 lg:grid-cols-2">
        <Card className="space-y-3">
          <h2 className="display text-xl">Create an API key</h2>
          <label className="flex items-center gap-1.5 text-xs text-muted">
            <input type="checkbox" checked={allProjects} onChange={(e) => setAllProjects(e.target.checked)} />
            Allow every project in this workspace (otherwise only the selected project)
          </label>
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
            <div className="rounded-control bg-amber-400/10 p-3 text-xs space-y-1">
              <div className="font-semibold text-amber-200">
                Copy secret now — it will never be shown again:
              </div>
              <div className="font-mono break-all select-all text-ink">{createdSecret}</div>
            </div>
          )}
        </Card>
      <Card className="space-y-3 self-start">
        <h2 className="display text-xl">API keys ({keysQ.data?.length || 0})</h2>
        <div className="divide-y divide-line text-xs">
          {(keysQ.data || []).map((k) => (
            <div key={k.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="font-medium text-sm">{k.name}</div>
                <div className="font-mono text-muted">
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
      </div>

      <Card className="space-y-3">
        <h2 className="display text-xl">
          Connected clients ({connsQ.data?.connections?.length || 0})
        </h2>
        <div className="divide-y divide-line text-xs">
          {(connsQ.data?.connections || []).map((c: any) => (
            <div key={c.id} className="py-2 flex items-center justify-between">
              <div>
                <div className="font-medium">{c.client_name}</div>
                <div className="font-mono text-muted">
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
