"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Button, Card, Input, Select, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function TasksPage() {
  const { workspaceId, projectId } = useAppContext();
  const [openId, setOpenId] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [goal, setGoal] = useState("");
  const [steps, setSteps] = useState("");
  const [note, setNote] = useState("");
  const [kind, setKind] = useState("progress");

  const tasks = useQuery({
    queryKey: ["tasks", workspaceId, projectId],
    queryFn: () => apiFetch<any[]>(`/v1/tasks?project_id=${projectId}`, { workspaceId }),
    enabled: Boolean(workspaceId && projectId),
  });
  const brief = useQuery({
    queryKey: ["task", openId],
    queryFn: () => apiFetch<any>(`/v1/tasks/${openId}?max_tokens=8000`, { workspaceId }),
    enabled: Boolean(openId),
  });

  const create = useMutation({
    mutationFn: () =>
      apiFetch<any>("/v1/tasks", {
        method: "POST",
        workspaceId,
        body: JSON.stringify({ project_id: projectId, title, goal, steps: steps.split("\n") }),
      }),
    onSuccess: (data) => {
      setTitle("");
      setGoal("");
      setSteps("");
      setOpenId(data.id);
      tasks.refetch();
    },
  });
  const update = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch(`/v1/tasks/${openId}`, { method: "PATCH", workspaceId, body: JSON.stringify(body) }),
    onSuccess: () => {
      setNote("");
      brief.refetch();
      tasks.refetch();
    },
  });

  const t = brief.data;

  return (
    <AppShell title="Tasks" subtitle="Long work that any session can pick up where the last one stopped.">
      <Card className="space-y-2">
        <Input placeholder="New task title" value={title} onChange={(e) => setTitle(e.target.value)} />
        <Input placeholder="Goal: what does done look like?" value={goal} onChange={(e) => setGoal(e.target.value)} />
        <textarea
          className="field w-full min-h-20 p-3 text-sm"
          placeholder="Steps, one per line"
          value={steps}
          onChange={(e) => setSteps(e.target.value)}
        />
        <Button size="sm" disabled={!title.trim() || !projectId} onClick={() => create.mutate()}>
          Create task
        </Button>
      </Card>

      {(create.error || update.error) && (
        <div className="text-xs text-red-400">{((create.error || update.error) as Error).message}</div>
      )}

      {tasks.data?.map((task) => (
        <Card key={task.id} className="space-y-3">
          <button className="w-full flex items-center justify-between gap-2 cursor-pointer" onClick={() => setOpenId(openId === task.id ? null : task.id)}>
            <span className="text-sm font-medium text-left">{task.title}</span>
            <span className="flex items-center gap-2">
              <Badge>
                {task.steps_done}/{task.steps_total} steps
              </Badge>
              <StatusBadge status={task.status} />
            </span>
          </button>

          {openId === task.id && t && (
            <div className="space-y-3 text-sm">
              {t.goal && <div className="text-xs text-muted">{t.goal}</div>}

              {t.open_blockers.map((b: any) => (
                <div key={b.id} className="flex items-center justify-between gap-2 text-xs text-amber-200">
                  <span>Blocked: {b.content}</span>
                  <Button size="sm" variant="secondary" onClick={() => update.mutate({ resolve_blockers: [b.id] })}>
                    Resolve
                  </Button>
                </div>
              ))}

              <ol>
                {t.steps.map((s: any, i: number) => (
                  <li key={s.id} className="relative flex items-center gap-3 pb-4 last:pb-0">
                    {i < t.steps.length - 1 && (
                      <span className={`absolute left-[9px] top-5 h-full w-px ${s.status === "done" ? "bg-accent" : "bg-line"}`} />
                    )}
                    <span
                      className={`z-10 h-5 w-5 shrink-0 rounded-full border-2 ${
                        s.status === "done"
                          ? "border-accent bg-accent"
                          : s.status === "in_progress"
                          ? "border-accent bg-accent/25"
                          : "border-line bg-night"
                      }`}
                    />
                    <span className={`flex-1 text-sm ${s.status === "done" || s.status === "skipped" ? "text-faint line-through" : ""}`}>
                      {s.title}
                    </span>
                    <Select
                      aria-label={`Status of ${s.title}`}
                      className="text-xs"
                      value={s.status}
                      onChange={(e) => update.mutate({ step_updates: [{ id: s.id, status: e.target.value }] })}
                    >
                      {["pending", "in_progress", "done", "skipped"].map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </Select>
                  </li>
                ))}
              </ol>

              <div className="flex flex-wrap gap-2">
                <Select className="text-xs" value={kind} onChange={(e) => setKind(e.target.value)}>
                  {["progress", "decision", "blocker", "handoff"].map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </Select>
                <div className="flex-1 min-w-52">
                  <Input placeholder="Add a note for the next session" value={note} onChange={(e) => setNote(e.target.value)} />
                </div>
                <Button size="sm" disabled={!note.trim()} onClick={() => update.mutate({ note, kind })}>
                  Add
                </Button>
                {t.status !== "done" && (
                  <Button size="sm" variant="secondary" onClick={() => update.mutate({ status: "done" })}>
                    Mark done
                  </Button>
                )}
              </div>

              {[...t.decisions, ...t.recent_progress].map((e: any) => (
                <div key={e.id} className="text-xs border-l-2 border-line pl-2.5">
                  <span className="text-muted">
                    {new Date(e.at).toLocaleString()} · {e.kind}
                  </span>
                  <div className="whitespace-pre-wrap">{e.content}</div>
                </div>
              ))}
            </div>
          )}
        </Card>
      ))}
    </AppShell>
  );
}
