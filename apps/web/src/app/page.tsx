"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Empty, ErrorNote, Loading, Progress, ago } from "@/components/ui";
import { apiFetch } from "@/lib/api";

/** "1a2b3c4d 2026-03-04 Title" as the brief writes it, taken apart again */
function line(text: string) {
  const m = /^([0-9a-f]{8}) (?:(\d{4}-\d{2}-\d{2}) )?(.*)$/s.exec(text);
  return { id: m?.[1] ?? "", date: m?.[2], title: m?.[3] ?? text };
}

function Section({ title, href, link, children }: { title: string; href?: string; link?: string; children: React.ReactNode }) {
  return (
    <section>
      <div className="mb-3 flex items-baseline justify-between gap-4">
        <h2 className="display text-xl">{title}</h2>
        {href && (
          <Link href={href} className="shrink-0 text-[13px] text-muted underline-offset-4 hover:text-ink hover:underline">{link}</Link>
        )}
      </div>
      {children}
    </section>
  );
}

function Lines({ items }: { items: string[] }) {
  return (
    <ul className="tile divide-y divide-line px-5">
      {items.map((text) => {
        const { id, date, title } = line(text);
        return (
          <li key={text}>
            <Link href={`/knowledge?id=${id}`} className="group flex items-baseline justify-between gap-4 py-3.5">
              <span className="text-[15px] leading-snug text-soft group-hover:text-ink">{title.charAt(0).toUpperCase() + title.slice(1)}</span>
              {date && <span className="shrink-0 text-[13px] tabular-nums text-faint">{date}</span>}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

function FirstSteps({ hasProject }: { hasProject: boolean }) {
  const steps = [
    ...(hasProject ? [] : [{ title: "Make a project", text: "One project per product or piece of work.", href: "/settings?new=1" }]),
    { title: "Connect your agent", text: "Copy one command into Claude Code, Cursor or another agent.", href: "/settings/agents" },
    { title: "Add what you know", text: "Write a record, or drop in the files you already have.", href: "/knowledge?new=1" },
    { title: "Ask a question", text: "See the same answer your agents get.", href: "/ask" },
  ];
  return (
    <ol className="grid gap-3 md:grid-cols-3">
      {steps.map((s, i) => (
        <li key={s.title}>
          <Link href={s.href} className="tile group flex h-full flex-col p-6 transition-colors hover:bg-raised">
            <span className="display text-4xl text-accent">{i + 1}</span>
            <span className="mt-8 text-lg font-semibold">{s.title}</span>
            <span className="mt-1 text-sm leading-relaxed text-muted">{s.text}</span>
          </Link>
        </li>
      ))}
    </ol>
  );
}

export default function HomePage() {
  const { workspaceId, projectId, projects, loading } = useAppContext();
  const project = projects.find((p) => p.id === projectId);
  const q = useQuery({
    queryKey: ["brief", workspaceId, projectId],
    queryFn: () => apiFetch<any>(`/v1/projects/${projectId}/brief?max_tokens=3000`),
    enabled: Boolean(workspaceId && projectId),
  });
  const b = q.data;
  const counts = b?.counts;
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
    { value: waiting, label: waiting === 1 ? "record waits for you" : "records wait for you", href: "/review", loud: waiting > 0 },
    { value: open, label: open === 1 ? "task in progress" : "tasks in progress", href: "/tasks" },
    { value: counts?.records ?? 0, label: "records in total", href: "/knowledge" },
    { value: counts?.saved_this_week ?? 0, label: "saved this week", href: "/knowledge" },
  ];

  return (
    <AppShell title={project?.name || "Home"} subtitle={project?.description || undefined}>
      <ErrorNote error={q.error} />
      {q.isLoading && <Loading />}
      {empty && <FirstSteps hasProject />}
      {b && !empty && (
        <div className="space-y-12">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {stats.map((s) => (
              <Link key={s.label} href={s.href} className="tile group p-5 transition-colors hover:bg-raised">
                <div className={`display text-4xl tabular-nums ${s.loud ? "text-accent" : ""}`}>{s.value.toLocaleString()}</div>
                <div className="mt-2 flex items-center justify-between gap-2 text-sm text-muted group-hover:text-ink">
                  {s.label}
                  <ArrowRight className="hidden h-4 w-4 shrink-0 text-faint sm:block" />
                </div>
              </Link>
            ))}
          </div>

          <div className="grid gap-12 lg:grid-cols-2 lg:gap-8">
            <Section title="In progress" href="/tasks" link="All tasks">
              {!b.active_tasks && <Empty title="Nothing in progress">Agents add a task here when they start longer work.</Empty>}
              <div className="space-y-2">
                {(b.active_tasks || []).map((t: any) => {
                  const [done, total] = t.progress.split("/").map(Number);
                  return (
                    <Link key={t.id} href={`/tasks?id=${t.id}`} className="tile block p-5 transition-colors hover:bg-raised">
                      <div className="flex items-start justify-between gap-3">
                        <span className="text-[15px] font-semibold leading-snug">{t.title}</span>
                        {t.blocked ? <Badge tone="red">Blocked</Badge> : t.stale ? <Badge tone="amber">Gone quiet</Badge> : null}
                      </div>
                      {t.next && <p className="mt-1.5 line-clamp-2 text-sm leading-relaxed text-muted">Next: {t.next}</p>}
                      <div className="mt-4"><Progress done={done} total={total} /></div>
                      <div className="mt-2 flex justify-between gap-3 text-[13px] text-faint">
                        <span>{done} of {total} steps</span>
                        <span className="truncate">{t.worker ? `${t.worker}, ` : ""}{ago(`${t.last_activity}Z`)}</span>
                      </div>
                    </Link>
                  );
                })}
              </div>
            </Section>

            <Section title="Latest decisions" href="/knowledge?kind=decision" link="All decisions">
              {b.decisions ? <Lines items={b.decisions.slice(0, 7)} /> : <Empty title="No decisions yet">They appear here with their date and reason.</Empty>}
            </Section>

            {b.open_issues && (
              <Section title="Problems" href="/knowledge?kind=issue" link="All problems"><Lines items={b.open_issues.slice(0, 6)} /></Section>
            )}
            {(b.rules || b.about) && (
              <Section title="What agents read first" href="/ask" link="Try a question">
                <Lines items={[...(b.rules || []), ...(b.about || [])].map((r: any) => `${r.id} ${r.title}`)} />
              </Section>
            )}
          </div>
        </div>
      )}
    </AppShell>
  );
}
