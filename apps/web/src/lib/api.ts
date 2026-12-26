const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("gnapak_token");
}

export function setStoredToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) localStorage.setItem("gnapak_token", token);
  else localStorage.removeItem("gnapak_token");
}

export function getStoredWorkspaceId(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("gnapak_workspace_id");
}

export function setStoredWorkspaceId(wsId: string | null): void {
  if (typeof window === "undefined") return;
  if (wsId) localStorage.setItem("gnapak_workspace_id", wsId);
  else localStorage.removeItem("gnapak_workspace_id");
}

export async function apiFetch<T = any>(
  path: string,
  options: RequestInit & { workspaceId?: string | null } = {}
): Promise<T> {
  const token = getStoredToken();
  const wsId = options.workspaceId !== undefined ? options.workspaceId : getStoredWorkspaceId();

  const headers = new Headers(options.headers || {});
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (wsId && !headers.has("X-Workspace-Id")) {
    headers.set("X-Workspace-Id", wsId);
  }
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  const json = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const msg = json?.error?.message || json?.error_description || json?.detail || `HTTP ${resp.status}`;
    throw new Error(msg);
  }
  return (json.data !== undefined ? json.data : json) as T;
}

export const API_URL = API_BASE;
export const MCP_URL = process.env.NEXT_PUBLIC_MCP_URL || "http://localhost:8001/mcp";
