"use client";

import React, { createContext, Suspense, useContext, useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  SIGNED_OUT_EVENT,
  apiFetch,
  getStoredProjectId,
  getStoredToken,
  getStoredWorkspaceId,
  setStoredProjectId,
  setStoredToken,
  setStoredWorkspaceId,
} from "@/lib/api";
import { Button, Input } from "@/components/ui";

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
  loading: boolean;
  canEdit: boolean;
  canManage: boolean;
  logout: () => void;
  refreshAll: () => void;
}

const AuthContext = createContext<AuthCtx | null>(null);

export function useAppContext(): AuthCtx {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAppContext must be used inside Providers");
  return ctx;
}

/** True when someone is signed in. Visitors only get past the sign-in form on the public home page. */
export function useSignedIn(): boolean {
  return useContext(AuthContext) !== null;
}

function AuthGate({ expired, onAuthenticated }: { expired: boolean; onAuthenticated: (token: string, wsId: string | null) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("My workspace");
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
    <div className="flex min-h-screen flex-col">
      <div className="flex items-center gap-2.5 px-6 py-5 sm:px-10">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/logo.png" alt="" className="h-9 w-9" />
        <span className="display text-xl">gnapak</span>
      </div>
      <div className="grid flex-1 items-center gap-10 px-6 pb-16 sm:px-10 lg:grid-cols-2">
        <MemoryLineArt />
        <div className="rise mx-auto w-full max-w-sm">
          <h1 className="display stop text-4xl">{mode === "login" ? "Log in to Gnapak" : "Create your account"}</h1>
          <p className="mb-7 mt-3 text-sm text-muted">
            {expired
              ? "Your sign-in ran out. Sign in again to carry on where you were."
              : mode === "login"
              ? "Welcome back. Your memory is where you left it."
              : "You get a private workspace of your own."}
          </p>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <>
              <label className="block text-[13px] text-muted">
                Full name
                <Input className="mt-2 !py-3" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
              </label>
              <label className="block text-[13px] text-muted">
                Workspace name
                <Input className="mt-2 !py-3" value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} required />
              </label>
            </>
          )}
          <label className="block text-[13px] text-muted">
            Email
            <Input className="mt-2 !py-3" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          <label className="block text-[13px] text-muted">
            Password
            <Input
              className="mt-2 !py-3"
              type="password"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          {error && <div className="rounded-control bg-rose-400/10 p-3 text-xs text-rose-300">{error}</div>}
          <Button type="submit" disabled={loading} className="!mt-6 w-full !py-3">
            {loading ? "Just a moment…" : mode === "login" ? "Sign in" : "Create account"}
          </Button>
        </form>

          <p className="mt-6 text-[13px] text-muted">
            {mode === "login" ? "No account yet? " : "Already registered? "}
            <button
              type="button"
              className="cursor-pointer font-semibold text-ink underline underline-offset-4"
              onClick={() => setMode(mode === "login" ? "register" : "login")}
            >
              {mode === "login" ? "Create one" : "Log in"}
            </button>
          </p>
        </div>
      </div>
    </div>
  );
}

/** The logo's three stacked bubbles and orbit, drawn as a single white line. */
function MemoryLineArt() {
  return (
    <svg
      viewBox="0 0 420 300"
      className="draw mx-auto hidden w-full max-w-lg self-end lg:block"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinejoin="round"
      strokeLinecap="round"
      aria-hidden
    >
      <path pathLength="1" d="M0 262H150V215L112 196Q96 188 96 170V112Q96 86 120 96L196 128Q214 136 214 156V232Q214 252 196 262H420" />
      <path pathLength="1" d="M136 103V80Q136 56 160 64L246 100Q262 108 262 128V200Q262 218 246 224L214 236" />
      <path pathLength="1" d="M178 72V52Q178 28 204 36L292 76Q310 84 310 104V176Q310 194 292 198L262 204" />
      <path pathLength="1" d="M96 152C40 178 50 204 130 190C216 176 330 138 360 106C378 86 352 74 310 82" />
      <circle pathLength="1" cx="332" cy="130" r="7" />
      <path pathLength="1" d="M152 130Q155 156 180 160Q155 164 152 190Q149 164 124 160Q149 156 152 130Z" />
    </svg>
  );
}

function ContextInner({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [workspaceId, setWorkspaceIdState] = useState<string | null>(null);
  const [projectId, setProjectState] = useState<string | null>(null);
  const setProjectId = (id: string | null) => {
    setStoredProjectId(id);
    setProjectState(id);
  };
  const [ready, setReady] = useState(false);
  const [expired, setExpired] = useState(false);
  const qc = useQueryClient();
  const pathname = usePathname();

  useEffect(() => {
    setToken(getStoredToken());
    setWorkspaceIdState(getStoredWorkspaceId());
    setProjectState(getStoredProjectId());
    setReady(true);
    const onSignedOut = () => {
      setStoredToken(null);
      setToken(null);
      setExpired(true);
    };
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
  }, []);

  const wsQuery = useQuery({
    queryKey: ["workspaces", token],
    queryFn: () => apiFetch<Workspace[]>("/v1/workspaces", { workspaceId: null }),
    enabled: Boolean(token),
  });

  const workspaces = wsQuery.data || [];

  useEffect(() => {
    if (workspaces.length > 0 && !workspaces.some((w) => w.id === workspaceId)) {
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
  const loaded = projQuery.isSuccess && !projQuery.isFetching; // a project made a moment ago may not be listed yet

  useEffect(() => {
    if (!loaded) return;
    if (projects.length > 0 && (!projectId || !projects.some((p) => p.id === projectId))) {
      setProjectId(projects[0].id);
    } else if (projects.length === 0 && projectId) {
      setProjectId(null);
    }
  }, [loaded, projects, projectId]);

  const role = workspaces.find((w) => w.id === workspaceId)?.role;

  // The public home page: in the HTML from the server, before we know who is here
  if (pathname === "/" && !token && !expired) return <>{children}</>;
  if (!ready) return null;
  if (!token) {
    return (
      <AuthGate
        expired={expired}
        onAuthenticated={(newTok, ws) => {
          qc.clear();
          setExpired(false);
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
        loading: wsQuery.isLoading || projQuery.isLoading,
        canEdit: role !== "viewer",
        canManage: role === "owner" || role === "admin",
        logout: () => {
          qc.clear();
          setExpired(false);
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
  const [qc] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 10_000 } } }));
  return (
    <QueryClientProvider client={qc}>
      <Suspense>
        <ContextInner>{children}</ContextInner>
      </Suspense>
    </QueryClientProvider>
  );
}
