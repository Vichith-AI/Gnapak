"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useAppContext } from "@/components/Providers";
import { SettingsShell } from "@/components/SettingsShell";
import { Button, ErrorNote, Field, Input, Loading, Notice, Select } from "@/components/ui";
import { apiFetch, send } from "@/lib/api";

const ROLES: Record<string, string> = {
  owner: "Owner: everything",
  admin: "Admin: keys, people and projects",
  member: "Member: read, write and approve",
  viewer: "Viewer: read only",
};

export default function PeoplePage() {
  const { workspaces, workspaceId, setWorkspaceId, canManage, refreshAll } = useAppContext();
  const workspace = workspaces.find((w) => w.id === workspaceId);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("member");
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState("");
  const [said, setSaid] = useState("");
  const members = useQuery({ queryKey: ["members", workspaceId], queryFn: () => apiFetch<any[]>(`/v1/workspaces/${workspaceId}/members`), enabled: Boolean(workspaceId) });
  const done = (message: string) => {
    setSaid(message);
    members.refetch();
    refreshAll();
  };
  const add = useMutation({ mutationFn: () => send("POST", `/v1/workspaces/${workspaceId}/members`, { email, role }), onSuccess: () => { done(`${email} can now open ${workspace?.name}.`); setEmail(""); } });
  const change = useMutation({ mutationFn: (v: { id: string; role: string }) => send("PATCH", `/v1/workspaces/${workspaceId}/members/${v.id}`, { role: v.role }), onSuccess: () => done("Role changed.") });
  const rename = useMutation({ mutationFn: () => send("PATCH", `/v1/workspaces/${workspaceId}`, { name }), onSuccess: () => { done("Workspace renamed."); setName(""); } });
  const create = useMutation({ mutationFn: () => send<any>("POST", "/v1/workspaces", { name: fresh }), onSuccess: (w) => { done(`${w.name} is ready.`); setFresh(""); setWorkspaceId(w.id); } });

  return (
    <SettingsShell title="People" subtitle={`Who can open ${workspace?.name || "this workspace"}. A workspace holds projects, and nothing in it is visible from another one.`}>
      <div className="space-y-3">
        {said && <Notice tone="green">{said}</Notice>}
        <ErrorNote error={members.error || change.error} />
        {members.isLoading && <Loading rows={2} />}
        <ul className="tile divide-y divide-line px-5">
          {(members.data || []).map((m) => (
            <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-3 py-3.5">
              <div className="min-w-0"><div className="truncate text-[15px] font-semibold">{m.full_name || m.email}</div><div className="truncate text-[13px] text-faint">{m.email}</div></div>
              <Select aria-label={`Role of ${m.full_name || m.email}`} disabled={!canManage} value={m.role} onChange={(e) => change.mutate({ id: m.user_id, role: e.target.value })}>
                {Object.entries(ROLES).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
              </Select>
            </li>
          ))}
        </ul>
      </div>
      {canManage && (
        <form className="tile space-y-5 p-5 sm:p-7" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
          <h2 className="display text-xl">Add a person</h2>
          <div className="grid gap-5 sm:grid-cols-2">
            <Field label="Email" hint="They need a Gnapak account first."><Input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
            <Field label="Role" hint="You can change it later."><Select className="!min-h-11 w-full" value={role} onChange={(e) => setRole(e.target.value)}>{["admin", "member", "viewer"].map((r) => <option key={r} value={r}>{ROLES[r]}</option>)}</Select></Field>
          </div>
          <ErrorNote error={add.error} />
          <Button type="submit" disabled={!email.trim() || add.isPending}>Add</Button>
        </form>
      )}
      <div className="grid gap-3 md:grid-cols-2">
        {canManage && (
          <form className="tile space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); rename.mutate(); }}>
            <Field label="Rename this workspace"><Input required placeholder={workspace?.name} value={name} onChange={(e) => setName(e.target.value)} /></Field>
            <ErrorNote error={rename.error} />
            <Button type="submit" size="sm" variant="secondary" disabled={!name.trim()}>Rename</Button>
          </form>
        )}
        <form className="tile space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
          <Field label="Make another workspace"><Input required placeholder="For a separate team or client" value={fresh} onChange={(e) => setFresh(e.target.value)} /></Field>
          <ErrorNote error={create.error} />
          <Button type="submit" size="sm" variant="secondary" disabled={!fresh.trim()}>Make workspace</Button>
        </form>
      </div>
    </SettingsShell>
  );
}
