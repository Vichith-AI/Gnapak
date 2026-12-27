"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Check, ChevronDown, CornerDownLeft, LogOut, Menu, Plus, Search, Settings, X } from "lucide-react";
import { useAppContext } from "@/components/Providers";
import { apiFetch } from "@/lib/api";

export const NAV = [
  { href: "/", label: "Home" },
  { href: "/knowledge", label: "Knowledge" },
  { href: "/review", label: "Review" },
  { href: "/tasks", label: "Tasks" },
  { href: "/ask", label: "Ask" },
  { href: "/map", label: "Map" },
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
      <span className="ml-1.5 rounded-full bg-accent/15 px-1.5 py-0.5 text-[11px] font-semibold tabular-nums text-accent">
        {waiting > 999 ? "999+" : waiting}
      </span>
    ) : null;

  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:bg-accent focus:p-3 focus:text-night">
        Skip to content
      </a>
      <header className="sticky top-0 z-40 border-b border-line bg-night">
        <div className="mx-auto flex h-16 max-w-[1280px] items-center gap-1 px-4 sm:px-8">
          <Link href="/" aria-label="Gnapak home" className="flex shrink-0 items-center gap-2.5">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/logo.png" alt="" className="h-9 w-9" />
            <span className="display hidden text-xl sm:inline">gnapak</span>
          </Link>
          <span aria-hidden className="mx-1.5 text-xl font-light text-line sm:mx-2.5">/</span>
          <ProjectSwitcher />
          <nav aria-label="Main" className="ml-4 hidden items-center gap-0.5 lg:flex">
            {NAV.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                aria-current={isHere(pathname, item.href) ? "page" : undefined}
                className={clsx(
                  "flex min-h-9 items-center rounded-[10px] px-3 text-sm font-medium transition-colors",
                  isHere(pathname, item.href) ? "bg-surface text-ink" : "text-muted hover:text-ink"
                )}
              >
                {item.label}
                {count(item.href)}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-1">
            <button
              onClick={() => setPalette(true)}
              aria-label="Search"
              className="flex min-h-10 cursor-pointer items-center gap-2 rounded-[10px] px-3 text-sm text-muted hover:bg-surface hover:text-ink"
            >
              <Search className="h-4 w-4" />
              <kbd className="hidden font-mono text-[11px] text-faint xl:inline">Ctrl K</kbd>
            </button>
            <Link
              href="/settings"
              aria-label="Settings"
              className={clsx(
                "hidden min-h-10 items-center rounded-[10px] px-3 hover:bg-surface hover:text-ink lg:flex",
                pathname.startsWith("/settings") ? "bg-surface text-ink" : "text-muted"
              )}
            >
              <Settings className="h-4 w-4" />
            </Link>
            <button
              onClick={() => setMenu((m) => !m)}
              aria-label={menu ? "Close menu" : "Open menu"}
              aria-expanded={menu}
              className="cursor-pointer rounded-[10px] p-2.5 text-muted hover:text-ink lg:hidden"
            >
              {menu ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>
      </header>

      {menu && (
        <div className="fixed inset-x-0 bottom-0 top-16 z-30 overflow-y-auto bg-night px-5 py-6 lg:hidden">
          <nav aria-label="Main">
            {NAV.map((item) => (
              <Link key={item.href} href={item.href} className="display flex min-h-14 items-center text-3xl">
                {item.label}
                {count(item.href)}
              </Link>
            ))}
          </nav>
          <nav aria-label="Settings" className="mt-6 border-t border-line pt-4">
            {MORE.map((item) => (
              <Link key={item.href} href={item.href} className="flex min-h-11 items-center text-[15px] text-muted">
                {item.label}
              </Link>
            ))}
            <button onClick={logout} className="flex min-h-11 cursor-pointer items-center gap-2 text-[15px] text-muted">
              <LogOut className="h-4 w-4" /> Sign out
            </button>
          </nav>
        </div>
      )}

      <main id="main" className="mx-auto max-w-[1280px] px-4 pb-24 sm:px-8">
        <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4 pb-7 pt-9 sm:pt-12">
          <div className="min-w-0">
            <h1 className="display stop text-[34px] sm:text-5xl">{title}</h1>
            {subtitle && <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-muted">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
        {children}
      </main>

      {palette && <CommandPalette onClose={() => setPalette(false)} />}
    </div>
  );
}
