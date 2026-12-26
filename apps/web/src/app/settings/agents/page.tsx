"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useAppContext } from "@/components/Providers";
import { SettingsShell } from "@/components/SettingsShell";
import { Badge, Button, Empty, ErrorNote, Field, Input, Loading, Notice, Select, Tabs, ago } from "@/components/ui";
import { MCP_URL, apiFetch, send } from "@/lib/api";

const ACCESS = {
  write: { label: "Read and save", hint: "Finds knowledge, saves new records and works on tasks. A person still approves.", scopes: ["read", "write", "mcp"] },
  read: { label: "Read only", hint: "Finds knowledge. Changes nothing.", scopes: ["read", "mcp"] },
  admin: { label: "Everything", hint: "Can also approve records and manage the workspace. Rarely needed.", scopes: ["read", "write", "admin", "mcp"] },
} as const;
type Access = keyof typeof ACCESS;

const RULE = `## Shared memory: Gnapak
- Start every session with get_project_context. If a task in progress matches, call resume_task and continue it.
- Ask search_context before assuming anything about this project.
- For work with more than a few steps: create_task first, tick steps with update_task as you finish them,
  and leave a note with kind "handoff" before you stop.
- Save decisions, with the date and the reason, using record_memory.`;

function accessOf(scopes: string[]): string {
  return scopes.includes("admin") ? "Everything" : scopes.includes("write") ? "Read and save" : "Read only";
}

function Copy({ text, label }: { text: string; label: string }) {
  const [state, setState] = useState<"" | "done" | "failed">("");
  return (
    <Button
      size="sm"
      variant="secondary"
      onClick={() => navigator.clipboard.writeText(text).then(() => setState("done"), () => setState("failed"))}
    >
      {state === "done" ? "Copied" : state === "failed" ? "Select it and copy" : label}
    </Button>
  );
}

function Code({ children }: { children: string }) {
  return <pre tabIndex={0} className="overflow-x-auto whitespace-pre-wrap break-all rounded-control bg-well p-4 font-mono text-[12.5px] leading-relaxed text-soft">{children}</pre>;
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <section className="tile grid gap-x-5 gap-y-4 p-5 sm:grid-cols-[auto_1fr] sm:p-7">
      <span className="display text-3xl leading-none text-accent">{n}</span>
      <div className="min-w-0 space-y-4"><h2 className="text-lg font-semibold">{title}</h2>{children}</div>
    </section>
  );
}

export default function AgentsPage() {
  const { workspaceId, projects, projectId, canManage } = useAppContext();
  const [client, setClient] = useState<"claude" | "json" | "web">("claude");
  const [name, setName] = useState("");
  const [access, setAccess] = useState<Access>("write");
  const [scope, setScope] = useState("this");
  const [secret, setSecret] = useState<string | null>(null);
  const [sure, setSure] = useState<string | null>(null);
  const project = projects.find((p) => p.id === projectId);

  const keys = useQuery({ queryKey: ["api-keys", workspaceId], queryFn: () => apiFetch<any[]>(`/v1/workspaces/${workspaceId}/api-keys`), enabled: Boolean(workspaceId && canManage) });
  const seen = useQuery({ queryKey: ["connections", workspaceId], queryFn: () => apiFetch<any>("/v1/mcp/connections"), enabled: Boolean(workspaceId), refetchInterval: secret ? 5000 : false });
  const create = useMutation({
    mutationFn: () => send<any>("POST", `/v1/workspaces/${workspaceId}/api-keys`, { name: name.trim(), project_id: scope === "all" ? null : projectId, scopes: ACCESS[access].scopes }),
    onSuccess: (data) => {
      setSecret(data.secret_key);
      setName("");
      keys.refetch();
    },
  });
  const revoke = useMutation({ mutationFn: (id: string) => send("DELETE", `/v1/workspaces/${workspaceId}/api-keys/${id}`), onSuccess: () => { setSure(null); keys.refetch(); } });

  const url = seen.data?.endpoint || MCP_URL;
  const key = secret || "YOUR_KEY";
  const setup = {
    claude: `claude mcp add --transport http gnapak ${url} --header "Authorization: Bearer ${key}"`,
    json: JSON.stringify({ mcpServers: { gnapak: { type: "http", url, headers: { Authorization: `Bearer ${key}` } } } }, null, 2),
    web: url,
  };
  const live = (keys.data || []).filter((k) => !k.revoked_at);
  const connections: any[] = (seen.data?.connections || []).filter((c: any) => c.status !== "revoked");

  return (
    <SettingsShell title="Connect an agent" subtitle="Three short steps. Works with Claude Code, Cursor and any other agent that speaks MCP.">
      <div className="space-y-3">
        <Step n={1} title="Make a key">
          {!canManage ? (
            <p className="text-sm text-muted">Only an owner or admin of this workspace can make keys. Ask one of them, or sign in from a web client in step 2.</p>
          ) : secret ? (
            <>
              <Notice tone="amber">This key is shown once. It is already filled in below, so you can copy the whole command.</Notice>
              <Code>{secret}</Code>
              <div className="flex flex-wrap gap-2"><Copy text={secret} label="Copy key" /><Button size="sm" variant="ghost" onClick={() => setSecret(null)}>Make another key</Button></div>
            </>
          ) : (
            <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
              <div className="grid gap-5 sm:grid-cols-2">
                <Field label="Name" hint="Shown next to everything it saves."><Input required maxLength={120} placeholder="Claude Code on my laptop" value={name} onChange={(e) => setName(e.target.value)} /></Field>
                <Field label="Projects" hint="What this key can see.">
                  <Select className="!min-h-11 w-full" value={scope} onChange={(e) => setScope(e.target.value)}>
                    {project && <option value="this">Only {project.name}</option>}
                    <option value="all">Every project in this workspace</option>
                  </Select>
                </Field>
              </div>
              <fieldset className="space-y-2">
                <legend className="mb-2 text-[13px] font-medium text-soft">What can it do?</legend>
                {(Object.keys(ACCESS) as Access[]).map((a) => (
                  <label key={a} className={`flex cursor-pointer items-start gap-3 rounded-control border p-3.5 ${access === a ? "border-accent" : "border-line hover:bg-raised"}`}>
                    <input type="radio" name="access" className="mt-0.5 h-4 w-4 accent-accent" checked={access === a} onChange={() => setAccess(a)} />
                    <span className="text-sm"><span className="font-semibold">{ACCESS[a].label}</span><span className="block leading-relaxed text-muted">{ACCESS[a].hint}</span></span>
                  </label>
                ))}
              </fieldset>
              <ErrorNote error={create.error} />
              <Button type="submit" disabled={!name.trim() || create.isPending}>Make key</Button>
            </form>
          )}
        </Step>

        <Step n={2} title="Add Gnapak to the agent">
          <Tabs label="Agent" value={client} onChange={setClient} items={[{ value: "claude", label: "Claude Code" }, { value: "json", label: "Cursor and others" }, { value: "web", label: "Claude on the web" }]} />
          <p className="text-sm leading-relaxed text-muted">
            {client === "claude" && "Run this in a terminal."}
            {client === "json" && "Put this in the agent's MCP settings file."}
            {client === "web" && "Add a custom connector with this address. It opens a page here where you sign in and choose a project, so it needs no key."}
          </p>
          <Code>{setup[client]}</Code>
          <Copy key={client + key} text={setup[client]} label="Copy" />
        </Step>

        <Step n={3} title="Tell it how to work">
          <p className="text-sm leading-relaxed text-muted">Agents get these rules when they connect. Adding them to CLAUDE.md or AGENTS.md in your code makes sure they are followed.</p>
          <Code>{RULE}</Code>
          <Copy text={RULE} label="Copy" />
        </Step>
      </div>

      <section className="space-y-3">
        <h2 className="display text-xl">Seen so far</h2>
        {seen.data && connections.length === 0 && <Empty title="No agent has connected yet">{secret ? "Waiting for the first call. This updates by itself." : "It shows here after its first call."}</Empty>}
        {connections.length > 0 && (
          <ul className="tile divide-y divide-line px-5">
            {connections.map((c) => (
              <li key={c.id} className="flex flex-wrap items-baseline justify-between gap-2 py-3.5 text-sm"><span className="font-semibold">{c.client_name}</span><span className="text-faint">last seen {ago(c.last_seen_at)}</span></li>
            ))}
          </ul>
        )}
      </section>

      {canManage && (
        <section className="space-y-3">
          <h2 className="display text-xl">Keys</h2>
          <ErrorNote error={revoke.error || keys.error} />
          {keys.isLoading && <Loading rows={1} />}
          {keys.data && live.length === 0 && <p className="text-sm text-muted">No keys in use.</p>}
          {live.length > 0 && (
            <ul className="tile divide-y divide-line px-5">
              {live.map((k) => (
                <li key={k.id} className="flex flex-wrap items-center justify-between gap-3 py-3.5">
                  <div className="min-w-0 text-sm">
                    <div className="flex flex-wrap items-center gap-2 font-semibold">{k.name}<Badge>{accessOf(k.scopes || [])}</Badge></div>
                    <div className="mt-1 text-[13px] text-faint">{k.project_id ? projects.find((p) => p.id === k.project_id)?.name || "One project" : "Every project"}, last used {ago(k.last_used_at)}</div>
                  </div>
                  {sure === k.id ? (
                    <div className="flex gap-2"><Button size="sm" variant="danger" onClick={() => revoke.mutate(k.id)}>Yes, stop this key</Button><Button size="sm" variant="ghost" onClick={() => setSure(null)}>Keep</Button></div>
                  ) : (
                    <Button size="sm" variant="secondary" onClick={() => setSure(k.id)}>Revoke</Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </SettingsShell>
  );
}
