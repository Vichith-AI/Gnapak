"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { clsx } from "clsx";
import {
  BookOpen, Check, ChevronDown, CornerDownLeft, GitFork, Home, LayoutGrid, ListTree, LogOut, MessageCircleQuestion,
  Plus, Search, ShieldCheck, X,
} from "lucide-react";
import { useAppContext } from "@/components/Providers";
import { apiFetch } from "@/lib/api";

export const NAV = [
  { href: "/", label: "Home", icon: Home },
  { href: "/knowledge", label: "Knowledge", icon: BookOpen },
  { href: "/review", label: "Review", icon: ShieldCheck },
  { href: "/tasks", label: "Tasks", icon: ListTree },
  { href: "/ask", label: "Ask", icon: MessageCircleQuestion },
  { href: "/map", label: "Map", icon: GitFork },
];
const MORE = [
  { href: "/settings", label: "Projects" },
  { href: "/settings/agents", label: "Connect an agent" },
  { href: "/settings/people", label: "People" },
  { href: "/settings/usage", label: "Usage" },
  { href: "/settings/account", label: "Account" },
];

function isHere(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname.startsWith(href);
}

/** How many records wait for a person. Shown in the bar so review does not get forgotten. */
export function useWaiting(): number {
  const { workspaceId, projectId } = useAppContext();
  const q = useQuery({
    queryKey: ["review-count", workspaceId, projectId],
    queryFn: () => apiFetch<any>(`/v1/review?project_id=${projectId}&limit=1`),
    enabled: Boolean(workspaceId && projectId),
    refetchInterval: 60_000,
  });
  return q.data?.waiting ?? 0;
}

function ProjectSwitcher() {
  const { workspaces, workspaceId, setWorkspaceId, projects, projectId, setProjectId } = useAppContext();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const current = projects.find((p) => p.id === projectId);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const escape = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("mousedown", away);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("mousedown", away);
      window.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div ref={box} className="relative min-w-0">
      <button
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-haspopup="true"
        aria-label={`Project: ${current?.name || "none"}. Change project`}
        className="flex min-h-10 max-w-full cursor-pointer items-center gap-1.5 rounded-[10px] px-2.5 text-sm font-semibold hover:bg-surface"
      >
        <span className="truncate">{current?.name || "No project"}</span>
        <ChevronDown className="h-4 w-4 shrink-0 text-faint" />
      </button>
      {open && (
        <div className="absolute left-0 top-12 z-50 w-72 max-w-[calc(100vw-32px)] rounded-tile border border-line bg-surface p-2">
          {workspaces.map((w) => (
            <div key={w.id} className="pb-1">
              <div className="truncate px-3 pb-1 pt-2 text-xs text-faint">{w.name}</div>
              {w.id === workspaceId ? (
                projects.map((p) => (
                  <button
                    key={p.id}
                    onClick={() => {
                      setProjectId(p.id);
                      setOpen(false);
                    }}
                    className="flex min-h-10 w-full cursor-pointer items-center justify-between gap-2 rounded-xl px-3 text-left text-sm hover:bg-raised"
                  >
                    <span className="truncate">{p.name}</span>
                    {p.id === projectId && <Check className="h-4 w-4 shrink-0 text-accent" />}
                  </button>
                ))
              ) : (
                <button
                  onClick={() => setWorkspaceId(w.id)}
                  className="min-h-10 w-full cursor-pointer rounded-xl px-3 text-left text-sm text-muted hover:bg-raised hover:text-ink"
                >
                  Open this workspace
                </button>
              )}
            </div>
          ))}
          <Link
            href="/settings?new=1"
            onClick={() => setOpen(false)}
            className="mt-1 flex min-h-10 items-center gap-2 rounded-xl border-t border-line px-3 text-sm text-muted hover:text-ink"
          >
            <Plus className="h-4 w-4" /> New project
          </Link>
        </div>
      )}
    </div>
  );
}

function CommandPalette({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const [text, setText] = useState("");
  const [index, setIndex] = useState(0);
  const needle = text.trim();
  const actions = [
    ...(needle
      ? [
          { label: `Find records about “${needle}”`, href: `/knowledge?q=${encodeURIComponent(needle)}` },
          { label: `Ask “${needle}”`, href: `/ask?q=${encodeURIComponent(needle)}` },
        ]
      : []),
    ...[...NAV, ...MORE].filter((n) => n.label.toLowerCase().includes(needle.toLowerCase())),
  ];
  const run = (i: number) => {
    if (!actions[i]) return;
    router.push(actions[i].href);
    onClose();
  };
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/70 p-3 pt-[12vh]" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-label="Search"
        className="w-full max-w-xl overflow-hidden rounded-tile border border-line bg-surface"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 border-b border-line px-5">
          <Search className="h-4 w-4 shrink-0 text-accent" />
          <input
            autoFocus
            value={text}
            placeholder="Search this project, or go to a page"
            aria-label="Search this project, or go to a page"
            className="w-full bg-transparent py-4 text-base outline-none placeholder:text-faint"
            onChange={(e) => {
              setText(e.target.value);
              setIndex(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "Enter") run(index);
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                setIndex((i) => Math.min(Math.max(i + (e.key === "ArrowDown" ? 1 : -1), 0), actions.length - 1));
              }
            }}
          />
        </div>
        <div className="max-h-80 overflow-y-auto p-2">
          {actions.map((a, i) => (
            <button
              key={a.href}
              onMouseEnter={() => setIndex(i)}
              onClick={() => run(i)}
              className={clsx(
                "flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-xl px-3 text-left text-sm",
                i === index ? "bg-raised text-ink" : "text-muted"
              )}
            >
              <span className="flex-1 truncate">{a.label}</span>
              {i === index && <CornerDownLeft className="h-3.5 w-3.5 text-faint" />}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

export function AppShell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const { logout } = useAppContext();
  const waiting = useWaiting();
  const [palette, setPalette] = useState(false);
  const [menu, setMenu] = useState(false);

  useEffect(() => {
    document.title = `${title} · Gnapak`;
  }, [title]);
  useEffect(() => setMenu(false), [pathname]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
      if (e.key === "Escape") setMenu(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const count = (href: string) =>
    href === "/review" && waiting > 0 ? (
      <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-accent px-1 text-center text-[10px] font-bold leading-4 tabular-nums text-night">
        {waiting > 99 ? "99+" : waiting}
      </span>
    ) : null;
  const here = NAV.findIndex((n) => isHere(pathname, n.href));

  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:bg-accent focus:p-3 focus:text-night">
        Skip to content
      </a>
      <header className="sticky top-0 z-40 bg-night/95">
        <div className="mx-auto flex h-16 max-w-[1400px] items-center gap-1 px-4 sm:px-10">
          <Link href="/" aria-label="Gnapak home" className="flex shrink-0 items-center gap-2.5">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/logo.png" alt="" className="h-9 w-9" />
            <span className="display hidden text-xl sm:inline">gnapak</span>
          </Link>
          <span aria-hidden className="mx-1.5 text-xl font-light text-line sm:mx-2.5">/</span>
          <ProjectSwitcher />
          <button
            onClick={() => setPalette(true)}
            className="ml-auto flex min-h-10 cursor-pointer items-center gap-3 border-b border-line px-1 text-sm text-faint hover:border-accent hover:text-ink sm:w-64"
            aria-label="Search"
          >
            <Search className="h-4 w-4" />
            <span className="hidden flex-1 text-left sm:inline">Search or jump</span>
            <kbd className="hidden font-mono text-[11px] sm:inline">Ctrl K</kbd>
          </button>
        </div>
      </header>

      {menu && (
        <div className="rise fixed inset-x-0 bottom-0 top-16 z-30 overflow-y-auto bg-night px-5 pb-32 pt-8 sm:px-10">
          <div className="mx-auto max-w-[1400px]">
            <nav aria-label="Settings">
              {MORE.map((item) => (
                <Link key={item.href} href={item.href} className="display group flex items-baseline gap-4 border-t border-line py-4 text-3xl hover:border-accent sm:text-6xl">
                  {item.label}
                </Link>
              ))}
            </nav>
            <button onClick={logout} className="mt-8 flex min-h-11 cursor-pointer items-center gap-2 text-[15px] text-muted hover:text-ink">
              <LogOut className="h-4 w-4" /> Sign out
            </button>
          </div>
        </div>
      )}

      <main id="main" className="mx-auto max-w-[1400px] px-4 pb-36 sm:px-10">
        <div className="pb-7 pt-5 sm:pt-7">
          <div className="eyebrow mb-2 flex items-center gap-3">
            <span className="text-accent">{here >= 0 ? String(here + 1).padStart(2, "0") : "··"}</span>
            <span className="h-px w-10 bg-line" />
            <span>{here >= 0 ? NAV[here].label : "Settings"}</span>
          </div>
          <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
            <div className="min-w-0">
              <h1 className="display stop break-words text-[clamp(38px,6vw,72px)]">{title}</h1>
              {subtitle && <p className="mt-3 max-w-xl text-[15px] leading-relaxed text-muted">{subtitle}</p>}
            </div>
            {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
          </div>
        </div>
        <div className="rise">{children}</div>
      </main>

      {/* the dock */}
      <nav aria-label="Main" className="fixed inset-x-0 bottom-3 z-40 flex justify-center px-2 sm:bottom-5">
        <div className="flex items-center gap-0.5 rounded-full border border-line bg-surface p-1.5">
          {NAV.map(({ href, label, icon: Icon }) => {
            const on = isHere(pathname, href) && !menu;
            return (
              <Link
                key={href}
                href={href}
                aria-label={label}
                aria-current={on ? "page" : undefined}
                className={clsx(
                  "group relative flex h-11 min-w-11 items-center justify-center gap-2 rounded-full px-2.5 text-sm font-semibold transition-colors sm:px-3",
                  on ? "bg-accent text-night" : "text-muted hover:bg-raised hover:text-ink"
                )}
              >
                <Icon className="h-[18px] w-[18px]" strokeWidth={1.7} />
                {on ? (
                  <span className="hidden sm:inline">{label}</span>
                ) : (
                  <span className="pointer-events-none absolute -top-9 hidden whitespace-nowrap rounded-md bg-raised px-2 py-1 text-xs text-ink group-hover:block group-focus-visible:block">
                    {label}
                  </span>
                )}
                {!on && count(href)}
              </Link>
            );
          })}
          <span aria-hidden className="mx-1 h-5 w-px bg-line" />
          <button
            onClick={() => setMenu((m) => !m)}
            aria-label={menu ? "Close menu" : "Open menu"}
            aria-expanded={menu}
            className={clsx("flex h-11 w-11 cursor-pointer items-center justify-center rounded-full", menu ? "bg-raised text-ink" : "text-muted hover:bg-raised hover:text-ink")}
          >
            {menu ? <X className="h-[18px] w-[18px]" /> : <LayoutGrid className="h-[18px] w-[18px]" strokeWidth={1.7} />}
          </button>
        </div>
      </nav>

      {palette && <CommandPalette onClose={() => setPalette(false)} />}
    </div>
  );
}
