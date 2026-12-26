"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { Button, Card, Input } from "@/components/ui";
import { apiFetch, setStoredToken } from "@/lib/api";

export default function AccountPage() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiFetch<any>("/v1/auth/me", { workspaceId: null }) });
  const change = useMutation({
    mutationFn: () =>
      apiFetch<{ access_token: string }>("/v1/auth/password", {
        method: "POST",
        workspaceId: null,
        body: JSON.stringify({ current_password: current, new_password: next }),
      }),
    onSuccess: (data) => {
      setStoredToken(data.access_token);
      setCurrent("");
      setNext("");
    },
  });

  return (
    <AppShell title="Account" subtitle="Your sign-in. Agents use API keys, created under MCP Connections.">
      <Card className="max-w-md space-y-3">
        <div className="text-sm">{me.data?.email}</div>
        <Input type="password" placeholder="Current password" value={current} onChange={(e) => setCurrent(e.target.value)} />
        <Input type="password" placeholder="New password (10+ characters)" value={next} onChange={(e) => setNext(e.target.value)} />
        <Button disabled={!current || next.length < 10 || change.isPending} onClick={() => change.mutate()}>
          Change password
        </Button>
        {change.isSuccess && <div className="text-xs text-emerald-300">Password changed. Other sessions are signed out.</div>}
        {change.error && <div className="text-xs text-red-400">{(change.error as Error).message}</div>}
      </Card>
    </AppShell>
  );
}
