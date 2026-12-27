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
  title?: string;
  taskId?: string;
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

  /** The short answer an agent gets: the best records, whole, and how well they match. */
  async ask(projectId: string, query: string, maxTokens = 1500): Promise<Record<string, unknown>> {
    return this.request("POST", "/v1/search", {
      project_id: projectId,
      query,
      max_tokens: maxTokens,
      output_mode: "agent",
    });
  }

  /** What a newcomer needs first: work in progress, latest decisions, rules and problems. */
  async getBrief(projectId: string, maxTokens = 1500): Promise<Record<string, unknown>> {
    return this.request("GET", `/v1/projects/${projectId}/brief?max_tokens=${maxTokens}`);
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
        title: opts.title,
        task_id: opts.taskId,
        content: opts.content,
        evidence: opts.evidence ?? [],
        metadata: opts.metadata ?? {},
      },
      headers
    );
  }

  async updateMemory(
    memoryId: string,
    opts: { operation: string; replacementContent?: string; title?: string; reason?: string }
  ): Promise<Record<string, unknown>> {
    return this.request("PATCH", `/v1/memory/${memoryId}`, {
      operation: opts.operation,
      replacement_content: opts.replacementContent,
      title: opts.title,
      reason: opts.reason ?? "",
    });
  }

  /** filters: q, kind, status (live, approved, review, retired), sort, limit, offset. */
  async listRecords(projectId: string, filters: Record<string, string> = {}): Promise<Record<string, unknown>> {
    return this.request("GET", `/v1/records?${new URLSearchParams({ project_id: projectId, ...filters })}`);
  }

  async getRecord(recordId: string): Promise<Record<string, unknown>> {
    return this.request("GET", `/v1/records/${recordId}`);
  }

  /** filters: kind, author, flagged, limit, offset. */
  async reviewQueue(projectId: string, filters: Record<string, string> = {}): Promise<Record<string, unknown>> {
    return this.request("GET", `/v1/review?${new URLSearchParams({ project_id: projectId, ...filters })}`);
  }

  /** Approve or reject many records at once. Needs an admin key. */
  async review(ids: string[], operation: "approve" | "reject", reason = ""): Promise<Record<string, unknown>> {
    return this.request("POST", "/v1/review", { ids, operation, reason });
  }

  async listTasks(projectId: string, status = "open"): Promise<Array<Record<string, unknown>>> {
    return this.request("GET", `/v1/tasks?${new URLSearchParams({ project_id: projectId, status })}`);
  }

  /** fields: goal, scope, steps, refs. */
  async createTask(projectId: string, title: string, fields: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
    return this.request("POST", "/v1/tasks", { project_id: projectId, title, ...fields });
  }

  /** Everything needed to take the task over. */
  async getTask(taskId: string): Promise<Record<string, unknown>> {
    return this.request("GET", `/v1/tasks/${taskId}`);
  }

  /** changes: status, step_updates, add_steps, note, kind, resolve_blockers, refs. */
  async updateTask(taskId: string, changes: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.request("PATCH", `/v1/tasks/${taskId}`, changes);
  }

  async getSessions(projectId: string, sessionId?: string): Promise<Array<Record<string, unknown>>> {
    const qs = new URLSearchParams({ project_id: projectId });
    if (sessionId) qs.set("session_id", sessionId);
    return this.request("GET", `/v1/memory/sessions?${qs.toString()}`);
  }
}
