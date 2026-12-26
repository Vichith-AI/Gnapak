"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useAppContext } from "@/components/Providers";
import { SettingsShell } from "@/components/SettingsShell";
import { Button, ErrorNote, Field, Input, Notice } from "@/components/ui";
import { apiFetch, setStoredToken } from "@/lib/api";

export default function AccountPage() {
  const { logout } = useAppContext();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiFetch<any>("/v1/auth/me", { workspaceId: null }) });
  const change = useMutation({
    mutationFn: () => apiFetch<{ access_token: string }>("/v1/auth/password", { method: "POST", workspaceId: null, body: JSON.stringify({ current_password: current, new_password: next }) }),
    onSuccess: (data) => {
      setStoredToken(data.access_token);
      setCurrent("");
      setNext("");
    },
  });
  return (
    <SettingsShell title="Account" subtitle="Your own sign-in. Agents never need it: they use a key or their own sign-in page.">
      <div className="tile flex flex-wrap items-center justify-between gap-4 p-5">
        <div className="min-w-0"><div className="text-[15px] font-semibold">{me.data?.full_name}</div><div className="truncate text-sm text-muted">{me.data?.email}</div></div>
        <Button variant="secondary" onClick={logout}>Sign out</Button>
      </div>
      <form className="tile max-w-xl space-y-5 p-5 sm:p-7" onSubmit={(e) => { e.preventDefault(); change.mutate(); }}>
        <h2 className="display text-xl">Change password</h2>
        <Field label="Current password"><Input type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} /></Field>
        <Field label="New password" hint="At least 10 characters."><Input type="password" autoComplete="new-password" minLength={10} required value={next} onChange={(e) => setNext(e.target.value)} /></Field>
        <ErrorNote error={change.error} />
        {change.isSuccess && <Notice tone="green">Password changed. Every other place you were signed in is now signed out.</Notice>}
        <Button type="submit" disabled={!current || next.length < 10 || change.isPending}>Change password</Button>
      </form>
    </SettingsShell>
  );
}
