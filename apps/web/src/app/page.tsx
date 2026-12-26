"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Activity, Boxes, BrainCircuit, FileText, ListTodo, PlugZap, Scale, Share2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function OverviewPage() {
  const { workspaceId, projectId, projects } = useAppContext();

  const usageQ = useQuery({
    queryKey: ["usage", workspaceId],
    queryFn: () => apiFetch<any>("/v1/usage", { workspaceId }),
    enabled: Boolean(workspaceId),
  });
  const tasksQ = useQuery({
    queryKey: ["tasks", workspaceId, projectId],
    queryFn: () => apiFetch<any[]>(`/v1/tasks?project_id=${projectId}`, { workspaceId }),
    enabled: Boolean(workspaceId && projectId),
  });

  const counts = usageQ.data?.counts || {};
  const recentDocs: any[] = usageQ.data?.recent_documents || [];
  const openTasks = (tasksQ.data || []).filter((t) => t.status === "active" || t.status === "blocked");

  const tiles = [
    { label: "Documents", note: "Files and code you added", value: counts.documents ?? 0, href: "/knowledge", icon: FileText },
    { label: "Facts", note: "Statements with a source", value: counts.facts ?? 0, href: "/explore", icon: BrainCircuit },
    { label: "Decisions", note: "What was chosen, and why", value: counts.decisions ?? 0, href: "/explore", icon: Scale },
    { label: "Entities", note: "Things and how they connect", value: counts.entities ?? 0, href: "/graph", icon: Share2 },
    { label: "Open tasks", note: "Work waiting to be resumed", value: openTasks.length, href: "/tasks", icon: ListTodo },
    { label: "Agents", note: "Connected over MCP", value: counts.active_mcp_connections ?? 0, href: "/connect", icon: PlugZap },
    { label: "Queries", note: "Times memory was asked", value: usageQ.data?.retrieval?.total_queries ?? 0, href: "/analytics", icon: Activity },
    { label: "Projects", note: "Separate bodies of memory", value: counts.projects ?? projects.length, href: "/projects", icon: Boxes },
  ];
  const verbs = [
    { word: "Remember", href: "/knowledge" },
    { word: "Recall", href: "/explore" },
    { word: "Resume", href: "/tasks" },
  ];

  return (
    <AppShell title="Your agents' memory" subtitle="Add knowledge once. Every agent and every session can find it again.">
      <div className="grid grid-cols-1 sm:grid-cols-3">
        {verbs.map((v) => (
          <Link key={v.word} href={v.href} className="display stop rounded-tile py-10 text-center text-4xl transition-colors hover:bg-surface lg:text-6xl">
            {v.word}
          </Link>
        ))}
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles.map((t) => {
          const Icon = t.icon;
          return (
            <Link key={t.label} href={t.href} className="tile group p-4 transition-colors hover:bg-raised">
              <div className="flex items-start justify-between">
                <span className="rounded-[10px] border border-line bg-raised p-2 text-muted group-hover:text-accent">
                  <Icon className="h-4 w-4" strokeWidth={1.6} />
                </span>
                <span className="display text-3xl">{t.value}</span>
              </div>
              <h3 className="mt-5 text-[13px] font-semibold">{t.label}</h3>
              <p className="mt-0.5 text-[13px] text-faint">{t.note}</p>
            </Link>
          );
        })}
      </div>

      <div className="grid gap-10 pt-10 lg:grid-cols-2">
        <section className="space-y-3">
          <h2 className="display stop text-2xl">Pick up where you left off</h2>
          {openTasks.length === 0 && <p className="text-sm text-muted">No open tasks in this project.</p>}
          {openTasks.slice(0, 4).map((t) => (
            <Link key={t.id} href="/tasks" className="tile block p-4 hover:bg-raised">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-sm font-semibold">{t.title}</span>
                <span className="font-mono text-xs text-faint">
                  {t.steps_done}/{t.steps_total}
                </span>
              </div>
              <div className="mt-3 h-1 overflow-hidden rounded-full bg-raised">
                <div className="h-full bg-accent" style={{ width: `${t.steps_total ? (t.steps_done / t.steps_total) * 100 : 0}%` }} />
              </div>
            </Link>
          ))}
        </section>

        <section className="space-y-3">
          <h2 className="display stop text-2xl">Recently added</h2>
          {recentDocs.length === 0 && <p className="text-sm text-muted">Nothing uploaded yet.</p>}
          {recentDocs.slice(0, 5).map((d) => (
            <div key={d.id} className="tile flex items-center gap-3 p-4">
              <FileText className="h-4 w-4 text-faint" strokeWidth={1.6} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-semibold">{d.title}</div>
                <div className="truncate font-mono text-[11px] text-faint">{d.filename}</div>
              </div>
              <StatusBadge status={d.status} />
            </div>
          ))}
        </section>
      </div>
    </AppShell>
  );
}
