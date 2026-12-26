export interface ContextSearchOptions {
  projectId: string;
  query: string;
  maxTokens?: number;
  temporalMode?: "current" | "current_with_history" | "historical";
  outputMode?: "compact" | "standard" | "detailed" | "evidence_only";
  includeSources?: boolean;
  filters?: Record<string, unknown>;
}

export interface ContextSearchResponse {
  query: string;
  intent: string;
  temporal_mode: string;
  output_mode: string;
  answer: string;
  tokens_used: number;
  facts: Array<Record<string, unknown>>;
  decisions: Array<Record<string, unknown>>;
  excerpts: Array<Record<string, unknown>>;
  relationships: Array<Record<string, unknown>>;
  session_memories: Array<Record<string, unknown>>;
  historical_context: Array<Record<string, unknown>>;
  contradictions: string[];
  missing_information: string[];
  citations: Array<Record<string, unknown>>;
}

export interface RecordMemoryOptions {
  projectId: string;
  content: string;
  memoryType?: "episodic" | "semantic" | "decision" | "issue" | "task";
  sessionId?: string;
  evidence?: Array<Record<string, unknown>>;
  metadata?: Record<string, unknown>;
  idempotencyKey?: string;
}

export class ContextClient {
  private readonly apiKey: string;
  private readonly baseUrl: string;
  private readonly workspaceId?: string;

  constructor(opts: { apiKey: string; baseUrl?: string; workspaceId?: string }) {
    this.apiKey = opts.apiKey;
    this.baseUrl = (opts.baseUrl ?? "http://localhost:8000").replace(/\/$/, "");
    this.workspaceId = opts.workspaceId;
  }

  private async request<T>(method: string, path: string, body?: unknown, extraHeaders?: Record<string, string>): Promise<T> {
    const headers: Record<string, string> = {
      Authorization: `Bearer ${this.apiKey}`,
      "Content-Type": "application/json",
      ...extraHeaders,
    };
    if (this.workspaceId) {
      headers["X-Workspace-Id"] = this.workspaceId;
    }
    const resp = await fetch(`${this.baseUrl}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    if (!resp.ok) {
      const text = await resp.text();
      throw new Error(`Gnapak API error ${resp.status}: ${text}`);
    }
    const json = (await resp.json()) as { data?: T };
    return (json.data ?? json) as T;
  }

  async search(opts: ContextSearchOptions): Promise<ContextSearchResponse> {
    return this.request<ContextSearchResponse>("POST", "/v1/search", {
      project_id: opts.projectId,
      query: opts.query,
      max_tokens: opts.maxTokens ?? 4000,
      temporal_mode: opts.temporalMode,
      output_mode: opts.outputMode ?? "standard",
      include_sources: opts.includeSources ?? true,
      filters: opts.filters ?? {},
    });
  }

  async getProjectContext(projectId: string, refresh = false): Promise<Record<string, unknown>> {
    return this.request("GET", `/v1/projects/${projectId}/snapshot?refresh=${refresh}`);
  }

  async getEntity(projectId: string, entity: string): Promise<Record<string, unknown>> {
    return this.request("GET", `/v1/projects/${projectId}/entities/${encodeURIComponent(entity)}`);
  }

  async getDecisions(projectId: string, topic?: string): Promise<Array<Record<string, unknown>>> {
    const qs = topic ? `?topic=${encodeURIComponent(topic)}` : "";
    return this.request("GET", `/v1/projects/${projectId}/decisions${qs}`);
  }

  async recordMemory(opts: RecordMemoryOptions): Promise<Record<string, unknown>> {
    const headers = opts.idempotencyKey ? { "Idempotency-Key": opts.idempotencyKey } : undefined;
    return this.request(
      "POST",
      "/v1/memory",
      {
        project_id: opts.projectId,
        session_id: opts.sessionId,
        memory_type: opts.memoryType ?? "semantic",
        content: opts.content,
        evidence: opts.evidence ?? [],
        metadata: opts.metadata ?? {},
      },
      headers
    );
  }

  async updateMemory(
    memoryId: string,
    opts: { operation: string; replacementContent?: string; reason?: string }
  ): Promise<Record<string, unknown>> {
    return this.request("PATCH", `/v1/memory/${memoryId}`, {
      operation: opts.operation,
      replacement_content: opts.replacementContent,
      reason: opts.reason ?? "",
    });
  }

  async getSessions(projectId: string, sessionId?: string): Promise<Array<Record<string, unknown>>> {
    const qs = new URLSearchParams({ project_id: projectId });
    if (sessionId) qs.set("session_id", sessionId);
    return this.request("GET", `/v1/memory/sessions?${qs.toString()}`);
  }
}
