"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Button, Card, Input, Select } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function WorkspacesPage() {
  const { workspaces, workspaceId, setWorkspaceId, refreshAll } = useAppContext();
  const [newName, setNewName] = useState("");
  const [renameVal, setRenameVal] = useState("");
  const [memberEmail, setMemberEmail] = useState("");
  const [memberRole, setMemberRole] = useState("member");
  const [msg, setMsg] = useState<string | null>(null);

  const membersQ = useQuery({
    queryKey: ["members", workspaceId],
    queryFn: () => apiFetch<any[]>(`/v1/workspaces/${workspaceId}/members`),
    enabled: Boolean(workspaceId),
  });

  const createWs = useMutation({
    mutationFn: () =>
      apiFetch<any>("/v1/workspaces", {
        method: "POST",
        body: JSON.stringify({ name: newName }),
      }),
    onSuccess: (ws) => {
      setNewName("");
      refreshAll();
      setWorkspaceId(ws.id);
      setMsg(`Created workspace "${ws.name}"`);
    },
  });

  const renameWs = useMutation({
    mutationFn: () =>
      apiFetch<any>(`/v1/workspaces/${workspaceId}`, {
        method: "PATCH",
        body: JSON.stringify({ name: renameVal }),
      }),
    onSuccess: () => {
      setRenameVal("");
      refreshAll();
      setMsg("Workspace renamed.");
    },
  });

  const addMember = useMutation({
    mutationFn: () =>
      apiFetch<any>(`/v1/workspaces/${workspaceId}/members`, {
        method: "POST",
        body: JSON.stringify({ email: memberEmail, role: memberRole }),
      }),
    onSuccess: () => {
      setMemberEmail("");
      membersQ.refetch();
      setMsg("Member added.");
    },
  });

  const updateRole = useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: string }) =>
      apiFetch(`/v1/workspaces/${workspaceId}/members/${userId}`, {
        method: "PATCH",
        body: JSON.stringify({ role }),
      }),
    onSuccess: () => membersQ.refetch(),
  });

  return (
    <AppShell title="Workspaces" subtitle="Manage tenant isolation boundaries, workspaces, and RBAC members.">
      {msg && (
        <div className="text-xs px-3 py-2 rounded border border-blue-800/60 bg-blue-950/40 text-blue-200">
          {msg}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card className="space-y-4">
          <h2 className="text-sm font-semibold">Create Workspace</h2>
          <div className="flex gap-2">
            <Input
              placeholder="New workspace name..."
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
            />
            <Button onClick={() => createWs.mutate()} disabled={!newName.trim() || createWs.isPending}>
              Create
            </Button>
          </div>

          <div className="pt-3 border-t border-[#232933] space-y-2">
            <div className="text-xs font-medium text-[#8b95a5]">Your Workspaces</div>
            {workspaces.map((ws) => (
              <div
                key={ws.id}
                className="flex items-center justify-between rounded border border-[#232933] bg-[#0d1014] px-3 py-2"
              >
                <div>
                  <div className="text-sm font-medium">{ws.name}</div>
                  <div className="text-[11px] font-mono text-[#6e7787]">{ws.id}</div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone="blue">{ws.role || "member"}</Badge>
                  {ws.id !== workspaceId && (
                    <Button size="sm" variant="secondary" onClick={() => setWorkspaceId(ws.id)}>
                      Select
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </Card>

        <Card className="space-y-4">
          <h2 className="text-sm font-semibold">Active Workspace Settings & Members</h2>
          <div className="flex gap-2">
            <Input
              placeholder="Rename active workspace..."
              value={renameVal}
              onChange={(e) => setRenameVal(e.target.value)}
            />
            <Button
              variant="secondary"
              onClick={() => renameWs.mutate()}
              disabled={!renameVal.trim() || !workspaceId}
            >
              Rename
            </Button>
          </div>

          <div className="pt-3 border-t border-[#232933] space-y-2">
            <div className="text-xs font-medium text-[#8b95a5]">Add Member by Email</div>
            <div className="flex gap-2">
              <Input
                placeholder="teammate@company.com"
                value={memberEmail}
                onChange={(e) => setMemberEmail(e.target.value)}
              />
              <Select value={memberRole} onChange={(e) => setMemberRole(e.target.value)}>
                <option value="admin">admin</option>
                <option value="member">member</option>
                <option value="viewer">viewer</option>
              </Select>
              <Button
                onClick={() => addMember.mutate()}
                disabled={!memberEmail.trim() || addMember.isPending}
              >
                Invite
              </Button>
            </div>
            {addMember.error && (
              <div className="text-xs text-red-400">{(addMember.error as Error).message}</div>
            )}
          </div>

          <div className="divide-y divide-[#232933]">
            {(membersQ.data || []).map((m) => (
              <div key={m.user_id} className="py-2 flex items-center justify-between gap-2">
                <div>
                  <div className="text-sm">{m.full_name}</div>
                  <div className="text-xs text-[#8b95a5]">{m.email}</div>
                </div>
                <Select
                  value={m.role}
                  onChange={(e) => updateRole.mutate({ userId: m.user_id, role: e.target.value })}
                  className="text-xs"
                >
                  <option value="owner">owner</option>
                  <option value="admin">admin</option>
                  <option value="member">member</option>
                  <option value="viewer">viewer</option>
                </Select>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </AppShell>
  );
}
