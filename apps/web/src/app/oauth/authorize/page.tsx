"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Button, Card } from "@/components/ui";
import { apiFetch } from "@/lib/api";

type Named = { id: string; name: string; role?: string };

export default function AuthorizePage() {
  const [params, setParams] = useState<URLSearchParams | null>(null);
  const [workspaceId, setWorkspaceId] = useState("");
  const [projectId, setProjectId] = useState("");
  const [allowWrite, setAllowWrite] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => setParams(new URLSearchParams(window.location.search)), []);

  const clientId = params?.get("client_id") || "";
  const redirectUri = params?.get("redirect_uri") || "";

  const client = useQuery({
    queryKey: ["oauth-client", clientId, redirectUri],
    queryFn: () =>
      apiFetch<{ client_name: string }>("/v1/oauth/client", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, redirect_uri: redirectUri }),
      }),
    enabled: Boolean(params),
    retry: false,
  });

  const workspaces = useQuery({
    queryKey: ["oauth-workspaces"],
    queryFn: () => apiFetch<Named[]>("/v1/workspaces", { workspaceId: null }),
  });
  const manageable = (workspaces.data || []).filter((w) => w.role === "owner" || w.role === "admin");
  const workspace = workspaceId || manageable[0]?.id || "";

  const projects = useQuery({
    queryKey: ["oauth-projects", workspace],
    queryFn: () => apiFetch<Named[]>("/v1/projects", { workspaceId: workspace }),
    enabled: Boolean(workspace),
  });
  const project = projectId || projects.data?.[0]?.id || "";

  async function decide(approve: boolean) {
    if (!params) return;
    setBusy(true);
    setError("");
    try {
      const result = await apiFetch<{ redirect_url: string }>("/v1/oauth/authorize", {
        method: "POST",
        body: JSON.stringify({
          approve,
          client_id: clientId,
          redirect_uri: redirectUri,
          state: params.get("state"),
          code_challenge: params.get("code_challenge") || "",
          code_challenge_method: params.get("code_challenge_method") || "",
          workspace_id: workspace || null,
          project_id: project || null,
          allow_write: allowWrite,
        }),
      });
      window.location.assign(result.redirect_url);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
      setBusy(false);
    }
  }

  if (!params || client.isLoading) return null;

  let host = "";
  try {
    host = new URL(redirectUri).host;
  } catch {
    host = "";
  }

  return (
    <main className="mx-auto w-full max-w-md px-4 py-14">
      {client.isError ? (
        <Card>
          <h1 className="display stop text-2xl">This request can&apos;t be used</h1>
          <p className="mt-3 text-sm text-muted">{client.error.message}. Start again from the application.</p>
        </Card>
      ) : (
        <>
          <h1 className="display stop text-3xl">Connect {client.data?.client_name}</h1>
          <p className="mt-3 text-sm text-muted">
            It is asking to use one of your projects. You will be sent back to <strong className="text-ink">{host}</strong>.
            Only continue if you started this yourself and recognise that address.
          </p>
          <Card className="mt-7 space-y-4">
            {manageable.length > 1 && (
              <label className="block text-[13px] text-muted">
                Workspace
                <select
                  className="field mt-2 w-full"
                  value={workspace}
                  onChange={(e) => {
                    setWorkspaceId(e.target.value);
                    setProjectId("");
                  }}
                >
                  {manageable.map((w) => (
                    <option key={w.id} value={w.id}>{w.name}</option>
                  ))}
                </select>
              </label>
            )}
            <label className="block text-[13px] text-muted">
              Project
              <select className="field mt-2 w-full" value={project} onChange={(e) => setProjectId(e.target.value)}>
                {(projects.data || []).map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            </label>
            {projects.data?.length === 0 && (
              <p className="text-xs text-muted">
                This workspace has no project yet. <a className="underline" href="/projects">Create one</a>, then start again.
              </p>
            )}
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={allowWrite} onChange={(e) => setAllowWrite(e.target.checked)} />
              Allow it to save memories and tasks (otherwise read only)
            </label>
            {error && <div className="rounded-control bg-rose-400/10 p-3 text-xs text-rose-300">{error}</div>}
            <div className="flex gap-3">
              <Button className="flex-1" disabled={busy || !project} onClick={() => decide(true)}>Allow</Button>
              <Button variant="secondary" disabled={busy} onClick={() => decide(false)}>Cancel</Button>
            </div>
            <p className="text-xs text-muted">Access lasts 90 days. Revoke it any time under Connect agents.</p>
          </Card>
        </>
      )}
    </main>
  );
}
