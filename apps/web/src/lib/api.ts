const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("gnapak_token");
}

export function setStoredToken(token: string | null): void {
  if (typeof window === "undefined") return;
  document.documentElement.classList.toggle("signed-in", Boolean(token)); // layout.tsx sets it on load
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

export const SIGNED_OUT_EVENT = "gnapak:signed-out";
const PROJECT_KEY = "gnapak_project_id";

export function getStoredProjectId(): string | null {
  return typeof window === "undefined" ? null : localStorage.getItem(PROJECT_KEY);
}

export function setStoredProjectId(id: string | null): void {
  if (id) localStorage.setItem(PROJECT_KEY, id);
  else localStorage.removeItem(PROJECT_KEY);
}

/** The usual way to send something that changes data. */
export function send<T = any>(method: "POST" | "PATCH" | "PUT" | "DELETE", path: string, body?: unknown): Promise<T> {
  return apiFetch<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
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

  let resp: Response;
  try {
    resp = await fetch(`${API_BASE}${path}`, { ...options, headers });
  } catch {
    throw new Error("Gnapak cannot be reached. Check your connection and try again.");
  }
  const json = await resp.json().catch(() => ({}));
  // An expired sign-in must send people back to the sign-in page, not show empty pages
  if (resp.status === 401 && token && !path.startsWith("/v1/auth/login")) {
    window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  }
  if (!resp.ok) {
    const msg = json?.error?.message || json?.error_description || json?.detail || `HTTP ${resp.status}`;
    throw new Error(typeof msg === "string" ? msg : "Something in the form is not valid. Check it and try again.");
  }
  return (json.data !== undefined ? json.data : json) as T;
}

export const API_URL = API_BASE;
export const MCP_URL = process.env.NEXT_PUBLIC_MCP_URL || "http://localhost:8001/mcp";
