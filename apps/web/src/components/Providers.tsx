"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import {
  apiFetch,
  getStoredToken,
  getStoredWorkspaceId,
  setStoredToken,
  setStoredWorkspaceId,
} from "@/lib/api";
import { Button, Card, Input } from "@/components/ui";

interface Workspace {
  id: string;
  name: string;
  slug: string;
  role?: string;
}

interface Project {
  id: string;
  workspace_id: string;
  name: string;
  slug: string;
  description: string;
}

interface AuthCtx {
  token: string | null;
  workspaceId: string | null;
  setWorkspaceId: (id: string) => void;
  projectId: string | null;
  setProjectId: (id: string) => void;
  workspaces: Workspace[];
  projects: Project[];
  logout: () => void;
  refreshAll: () => void;
}

const AuthContext = createContext<AuthCtx | null>(null);

export function useAppContext(): AuthCtx {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAppContext must be used inside Providers");
  return ctx;
}

function AuthGate({ onAuthenticated }: { onAuthenticated: (token: string, wsId: string | null) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("dev@vichith.ai");
  const [password, setPassword] = useState("VichithDev!2026");
  const [fullName, setFullName] = useState("Developer");
  const [workspaceName, setWorkspaceName] = useState("Vichith Core");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const path = mode === "login" ? "/v1/auth/login" : "/v1/auth/register";
      const body =
        mode === "login"
          ? { email, password }
          : { email, password, full_name: fullName, workspace_name: workspaceName };
      const data = await apiFetch<{
        access_token: string;
        default_workspace?: { id: string } | null;
      }>(path, { method: "POST", body: JSON.stringify(body), workspaceId: null });
      onAuthenticated(data.access_token, data.default_workspace?.id ?? null);
    } catch (err: any) {
      setError(err.message || "Authentication failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#0b0d10] p-4">
      <Card className="w-full max-w-md p-6 space-y-5">
        <div>
          <div className="text-xs font-mono uppercase tracking-wider text-[#3b82f6]">
            Gnapak · Context Engine
          </div>
          <h1 className="text-xl font-semibold mt-1">
            {mode === "login" ? "Sign in to Context Console" : "Create Context Engine Account"}
          </h1>
          <p className="text-xs text-[#8b95a5] mt-1">
            Persistent, source-grounded context infrastructure for AI agents.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          {mode === "register" && (
            <>
              <div>
                <label className="block text-xs text-[#8b95a5] mb-1">Full Name</label>
                <Input value={fullName} onChange={(e) => setFullName(e.target.value)} required />
              </div>
              <div>
                <label className="block text-xs text-[#8b95a5] mb-1">Workspace Name</label>
                <Input value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} required />
              </div>
            </>
          )}
          <div>
            <label className="block text-xs text-[#8b95a5] mb-1">Email</label>
            <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </div>
          <div>
            <label className="block text-xs text-[#8b95a5] mb-1">Password</label>
            <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </div>
          {error && <div className="text-xs text-red-400 bg-red-950/40 border border-red-900/50 rounded p-2">{error}</div>}
          <Button type="submit" disabled={loading} className="w-full">
            {loading ? "Authenticating..." : mode === "login" ? "Sign In" : "Register & Create Workspace"}
          </Button>
        </form>

        <div className="flex items-center justify-between pt-2 border-t border-[#232933] text-xs text-[#8b95a5]">
          <span>{mode === "login" ? "Need an account?" : "Already registered?"}</span>
          <button
            type="button"
            className="text-[#3b82f6] hover:underline cursor-pointer"
            onClick={() => setMode(mode === "login" ? "register" : "login")}
          >
            {mode === "login" ? "Create account" : "Sign in"}
          </button>
        </div>
      </Card>
    </div>
  );
}

function ContextInner({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [workspaceId, setWorkspaceIdState] = useState<string | null>(null);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    setToken(getStoredToken());
    setWorkspaceIdState(getStoredWorkspaceId());
    setReady(true);
  }, []);

  const wsQuery = useQuery({
    queryKey: ["workspaces", token],
    queryFn: () => apiFetch<Workspace[]>("/v1/workspaces", { workspaceId: null }),
    enabled: Boolean(token),
  });

  const workspaces = wsQuery.data || [];

  useEffect(() => {
    if (!workspaceId && workspaces.length > 0) {
      setWorkspaceIdState(workspaces[0].id);
      setStoredWorkspaceId(workspaces[0].id);
    }
  }, [workspaceId, workspaces]);

  const projQuery = useQuery({
    queryKey: ["projects", token, workspaceId],
    queryFn: () => apiFetch<Project[]>("/v1/projects", { workspaceId }),
    enabled: Boolean(token && workspaceId),
  });

  const projects = projQuery.data || [];

  useEffect(() => {
    if (projects.length > 0 && (!projectId || !projects.some((p) => p.id === projectId))) {
      setProjectId(projects[0].id);
    } else if (projects.length === 0) {
      setProjectId(null);
    }
  }, [projects, projectId]);

  if (!ready) return null;
  if (!token) {
    return (
      <AuthGate
        onAuthenticated={(newTok, ws) => {
          setStoredToken(newTok);
          setToken(newTok);
          if (ws) {
            setStoredWorkspaceId(ws);
            setWorkspaceIdState(ws);
          }
        }}
      />
    );
  }

  return (
    <AuthContext.Provider
      value={{
        token,
        workspaceId,
        setWorkspaceId: (id) => {
          setStoredWorkspaceId(id);
          setWorkspaceIdState(id);
          setProjectId(null);
        },
        projectId,
        setProjectId,
        workspaces,
        projects,
        logout: () => {
          setStoredToken(null);
          setStoredWorkspaceId(null);
          setToken(null);
          setWorkspaceIdState(null);
          setProjectId(null);
        },
        refreshAll: () => {
          wsQuery.refetch();
          projQuery.refetch();
        },
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [qc] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: 1 } } }));
  return (
    <QueryClientProvider client={qc}>
      <ContextInner>{children}</ContextInner>
    </QueryClientProvider>
  );
}
