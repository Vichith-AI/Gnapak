"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Constellation, Moment, RINGS, linkTo, ringOf } from "@/components/Constellation";
import { Landing } from "@/components/landing/Landing";
import { useAppContext, useSignedIn } from "@/components/Providers";
import { Empty, ErrorNote, Loading, ago } from "@/components/ui";
import { apiFetch } from "@/lib/api";

function FirstSteps({ hasProject }: { hasProject: boolean }) {
  const steps = [
    ...(hasProject ? [] : [{ title: "Make a project", text: "One project per product or piece of work.", href: "/settings?new=1" }]),
    { title: "Connect your agent", text: "Copy one command into Claude Code, Cursor or another agent.", href: "/settings/agents" },
    { title: "Add what you know", text: "Write a record, or drop in the files you already have.", href: "/knowledge?new=1" },
    { title: "Ask a question", text: "See the same answer your agents get.", href: "/ask" },
  ];
  return (
    <ol>
      {steps.map((s, i) => (
        <li key={s.title}>
          <Link href={s.href} className="tile group flex items-baseline gap-6 py-7">
            <span className="display w-10 shrink-0 text-4xl text-accent">{i + 1}</span>
            <span className="min-w-0 flex-1">
              <span className="display block text-2xl sm:text-4xl">{s.title}</span>
              <span className="mt-2 block text-sm text-muted">{s.text}</span>
            </span>
            <ArrowUpRight className="h-6 w-6 shrink-0 text-faint group-hover:text-accent" />
          </Link>
        </li>
      ))}
    </ol>
  );
}

function Heading({ label, href, link }: { label: string; href?: string; link?: string }) {
  return (
    <div className="mb-5 flex items-center gap-4">
      <h2 className="eyebrow shrink-0">{label}</h2>
      <span className="h-px flex-1 bg-line" />
      {href && <Link href={href} className="text-xs text-muted hover:text-accent">{link}</Link>}
    </div>
  );
}

function Lane({ task }: { task: any }) {
  const [done, total] = task.progress.split("/").map(Number);
  return (
    <Link href={`/tasks?id=${task.id}`} className="tile group block py-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <span className="display text-xl leading-snug group-hover:text-accent sm:text-2xl">{task.title}</span>
        <span className="text-xs text-faint">
          {task.blocked ? <span className="text-rose-300">blocked · </span> : task.stale ? <span className="text-amber-200">gone quiet · </span> : null}
          {task.worker ? `${task.worker} · ` : ""}{ago(`${task.last_activity}Z`)}
        </span>
      </div>
      {/* one bead per step */}
      {total > 0 && (
        <div className="mt-4 flex items-center" aria-label={`${done} of ${total} steps done`}>
          {Array.from({ length: Math.min(total, 24) }, (_, i) => (
            <span key={i} className="flex flex-1 items-center last:flex-none">
              <span className={`h-2.5 w-2.5 shrink-0 rounded-full border ${i < done ? "border-accent bg-accent" : i === done ? "animate-pulse border-accent" : "border-line"}`} />
              {i < Math.min(total, 24) - 1 && <span className={`h-px flex-1 ${i < done ? "bg-accent" : "bg-line"}`} />}
            </span>
          ))}
        </div>
      )}
      {task.next && <p className="mt-3 max-w-3xl text-sm text-muted">Next: {task.next}</p>}
    </Link>
  );
}

/** What moved, newest first, on one line through time. */
function Pulse({ moments }: { moments: Moment[] }) {
  const days = new Map<string, Moment[]>();
  for (const m of moments.slice(0, 24)) {
    const day = new Date(m.at).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    days.set(day, [...(days.get(day) || []), m]);
  }
  return (
    <div>
      {[...days].map(([day, items]) => (
        <div key={day} className="grid gap-x-6 sm:grid-cols-[120px_minmax(0,1fr)]">
          <div className="eyebrow py-2 sm:sticky sm:top-20 sm:self-start">{day}</div>
          <ol className="relative ml-1 border-l border-line pb-4">
            {items.map((m) => (
              <li key={`${m.id}-${m.at}-${m.kind}`} className="relative pl-6">
                <span aria-hidden className="absolute -left-[5px] top-4 h-2.5 w-2.5 rounded-full border-2 border-night" style={{ background: RINGS[ringOf(m.kind)].color }} />
                <Link href={linkTo(m)} className="group block py-2.5">
                  <span className="text-[15px] leading-snug text-soft group-hover:text-ink">{m.title}</span>
                  <span className="ml-2 whitespace-nowrap text-xs text-faint">
                    {m.kind.replace("task_", "").replace("semantic", "note")}{m.by ? ` · ${m.by.replace(/^(user|key|api_key):/, "").slice(0, 28)}` : ""}
                  </span>
                  {m.text && <span className="mt-1 line-clamp-2 block text-sm text-muted">{m.text}</span>}
                </Link>
              </li>
            ))}
          </ol>
        </div>
      ))}
    </div>
  );
}

/** Visitors see what Gnapak is. People who are signed in see their project. */
export default function RootPage() {
  return useSignedIn() ? <HomePage /> : <div className="visitor"><Landing /></div>;
}

function HomePage() {
  const { workspaceId, projectId, projects, loading } = useAppContext();
  const project = projects.find((p) => p.id === projectId);
  const q = useQuery({
    queryKey: ["brief", workspaceId, projectId],
    queryFn: () => apiFetch<any>(`/v1/projects/${projectId}/brief?max_tokens=3000`),
    enabled: Boolean(workspaceId && projectId),
  });
  const news = useQuery({
    queryKey: ["changes", workspaceId, projectId],
    queryFn: () => apiFetch<{ events: Moment[] }>(`/v1/projects/${projectId}/changes?since=520w`),
    enabled: Boolean(workspaceId && projectId),
    refetchInterval: 60_000,
  });
  const b = q.data;
  const counts = b?.counts;
  const moments = news.data?.events || [];
  const empty = counts && !counts.records && !counts.files && !b.active_tasks;

  if (!loading && !project)
    return (
      <AppShell title="Welcome" subtitle="Gnapak remembers what your agents learn, so the next one does not start from zero.">
        <FirstSteps hasProject={false} />
      </AppShell>
    );

  const waiting = counts?.waiting_for_review ?? 0;
  const open = counts?.open_tasks ?? 0;
  const stats = [
    { value: waiting, label: "waiting for you", href: "/review", loud: waiting > 0 },
    { value: open, label: open === 1 ? "task in progress" : "tasks in progress", href: "/tasks" },
    { value: counts?.records ?? 0, label: "records", href: "/knowledge" },
    { value: counts?.saved_this_week ?? 0, label: "saved this week", href: "/knowledge" },
  ];

  return (
    <AppShell title={project?.name || "Home"} subtitle={project?.description || undefined}>
      <ErrorNote error={q.error || news.error} />
      {q.isLoading && <Loading />}
      {empty && <FirstSteps hasProject />}
      {b && !empty && (
        <div className="space-y-20">
          <div className="grid items-center gap-8 lg:grid-cols-[minmax(0,1fr)_380px]">
            <Constellation name={project?.name || ""} moments={moments} />
            <ul className="grid grid-cols-2 gap-x-6">
              {stats.map((s) => (
                <li key={s.label}>
                  <Link href={s.href} className="tile group flex flex-col py-5">
                    <span className={`display text-5xl tabular-nums lg:text-6xl ${s.loud ? "text-accent" : ""}`}>{s.value.toLocaleString()}</span>
                    <span className="mt-1 text-sm text-muted group-hover:text-ink">{s.label}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>

          <section>
            <Heading label="In progress" href="/tasks" link="All tasks" />
            {b.active_tasks ? b.active_tasks.map((t: any) => <Lane key={t.id} task={t} />) : <Empty title="Nothing in progress">Agents add a task here when they start longer work.</Empty>}
          </section>

          <section>
            <Heading label="Pulse" href="/knowledge" link="Everything saved" />
            {moments.length ? <Pulse moments={moments} /> : <Empty title="Nothing yet">Whatever your agents save shows up here.</Empty>}
          </section>
        </div>
      )}
    </AppShell>
  );
}
