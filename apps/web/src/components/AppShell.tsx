"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BrainCircuit,
  Boxes,
  CornerDownLeft,
  FlaskConical,
  Library,
  ListTodo,
  LogOut,
  Menu,
  Orbit,
  PlugZap,
  Search,
  Share2,
  Sparkles,
  Telescope,
  UserRound,
  UsersRound,
  X,
} from "lucide-react";
import { clsx } from "clsx";
import { useAppContext } from "@/components/Providers";
import { Select } from "@/components/ui";

export const NAV_ITEMS = [
  { href: "/", label: "Home", icon: Orbit },
  { href: "/explore", label: "Explore", icon: Telescope },
  { href: "/graph", label: "Graph", icon: Share2 },
  { href: "/tasks", label: "Tasks", icon: ListTodo },
  { href: "/knowledge", label: "Knowledge", icon: Library },
  { href: "/memory", label: "Memory", icon: BrainCircuit },
  { href: "/playground", label: "Playground", icon: FlaskConical },
  { href: "/projects", label: "Projects", icon: Boxes },
  { href: "/workspaces", label: "Workspaces", icon: UsersRound },
  { href: "/connect", label: "Connect agents", icon: PlugZap },
  { href: "/analytics", label: "Analytics", icon: Activity },
  { href: "/account", label: "Account", icon: UserRound },
];

export const SEARCH_EVENT = "gnapak:search";
export const SEARCH_KEY = "gnapak_pending_search";

function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const [text, setText] = useState("");
  const [index, setIndex] = useState(0);

  useEffect(() => {
    if (open) {
      setText("");
      setIndex(0);
    }
  }, [open]);

  if (!open) return null;

  const needle = text.trim().toLowerCase();
  const pages = NAV_ITEMS.filter((n) => n.label.toLowerCase().includes(needle));
  const actions = [
    ...(needle
      ? [
          {
            key: "search",
            label: `Search memory for “${text.trim()}”`,
            icon: Sparkles,
            run: () => {
              sessionStorage.setItem(SEARCH_KEY, text.trim());
              window.dispatchEvent(new Event(SEARCH_EVENT));
              router.push("/explore");
            },
          },
        ]
      : []),
    ...pages.map((p) => ({ key: p.href, label: p.label, icon: p.icon, run: () => router.push(p.href) })),
  ];

  const run = (i: number) => {
    actions[i]?.run();
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/70 p-4 pt-[12vh]" onMouseDown={onClose}>
      <div className="tile rise w-full max-w-xl overflow-hidden border border-line" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-line px-5">
          <Search className="h-4 w-4 text-accent" />
          <input
            autoFocus
            value={text}
            placeholder="Jump to a page, or search everything you remember…"
            aria-label="Command search"
            className="w-full bg-transparent py-4 text-sm outline-none placeholder:text-faint"
            onChange={(e) => {
              setText(e.target.value);
              setIndex(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "Enter") run(index);
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setIndex((i) => Math.min(i + 1, actions.length - 1));
              }
              if (e.key === "ArrowUp") {
                e.preventDefault();
                setIndex((i) => Math.max(i - 1, 0));
              }
            }}
          />
        </div>
        <div className="max-h-80 overflow-y-auto p-2">
          {actions.map((a, i) => {
            const Icon = a.icon;
            return (
              <button
                key={a.key}
                onMouseEnter={() => setIndex(i)}
                onClick={() => run(i)}
                className={clsx(
                  "flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm cursor-pointer",
                  i === index ? "bg-raised text-ink" : "text-muted"
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="flex-1 truncate">{a.label}</span>
                {i === index && <CornerDownLeft className="h-3.5 w-3.5 text-faint" />}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

// the pages used all day sit in the bar; everything else is one click away in the menu
const PRIMARY = ["/", "/explore", "/graph", "/tasks", "/connect"];

export function AppShell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const { workspaces, workspaceId, setWorkspaceId, projects, projectId, setProjectId, logout } = useAppContext();
  const [palette, setPalette] = useState(false);
  const [menu, setMenu] = useState(false);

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

  const pickers = (
    <>
      <Select aria-label="Workspace" value={workspaceId || ""} onChange={(e) => setWorkspaceId(e.target.value)} className="max-w-44 text-xs">
        {workspaces.map((ws) => (
          <option key={ws.id} value={ws.id}>
            {ws.name}
          </option>
        ))}
      </Select>
      <Select aria-label="Project" value={projectId || ""} onChange={(e) => setProjectId(e.target.value)} className="max-w-44 text-xs">
        {projects.length === 0 && <option value="">No projects</option>}
        {projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </Select>
    </>
  );

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-40 border-b border-line bg-night">
        <div className="mx-auto flex h-16 max-w-[1280px] items-center gap-2 px-4 sm:px-8">
          <Link href="/" className="mr-4 flex items-center gap-2.5">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/logo.png" alt="" className="h-9 w-9" />
            <span className="display text-xl">gnapak</span>
          </Link>
          <nav aria-label="Main" className="hidden items-center gap-1 lg:flex">
            {NAV_ITEMS.filter((n) => PRIMARY.includes(n.href)).map((item) => (
              <Link
                key={item.href}
                href={item.href}
                aria-current={pathname === item.href ? "page" : undefined}
                className={clsx(
                  "rounded-[10px] px-3 py-1.5 text-[13px] font-medium transition-colors",
                  pathname === item.href ? "bg-surface text-ink" : "text-muted hover:text-ink"
                )}
              >
                {item.label}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <div className="hidden items-center gap-2 md:flex">{pickers}</div>
            <button
              onClick={() => setPalette(true)}
              className="flex cursor-pointer items-center gap-2 rounded-full bg-accent px-3.5 py-2 text-xs font-semibold text-night hover:bg-[#4ad6c2]"
            >
              <Search className="h-3.5 w-3.5" />
              <span>Search</span>
              <kbd className="hidden font-mono text-[10px] opacity-70 sm:inline">Ctrl K</kbd>
            </button>
            <button
              onClick={() => setMenu((m) => !m)}
              aria-label={menu ? "Close menu" : "Open menu"}
              aria-expanded={menu}
              className="cursor-pointer rounded-[10px] p-2 text-muted hover:text-ink"
            >
              {menu ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>
      </header>

      {menu && (
        <div className="fixed inset-x-0 bottom-0 top-16 z-30 overflow-y-auto bg-night">
          <div className="rise mx-auto max-w-[1280px] space-y-6 px-4 py-8 sm:px-8">
            <div className="flex flex-wrap gap-2 md:hidden">{pickers}</div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMenu(false)}
                    className={clsx("tile flex items-center gap-4 p-4 hover:bg-raised", pathname === item.href && "bg-raised")}
                  >
                    <span className="rounded-[10px] border border-line bg-raised p-2 text-muted">
                      <Icon className="h-4 w-4" strokeWidth={1.6} />
                    </span>
                    <span className="display text-lg">{item.label}</span>
                  </Link>
                );
              })}
            </div>
            <button onClick={logout} className="flex cursor-pointer items-center gap-2 text-sm text-muted hover:text-ink">
              <LogOut className="h-4 w-4" />
              Sign out
            </button>
          </div>
        </div>
      )}

      <main className="mx-auto max-w-[1280px] px-4 pb-20 sm:px-8">
        <div className="flex flex-wrap items-end justify-between gap-4 pb-8 pt-12">
          <div>
            <h1 className="display stop text-4xl sm:text-5xl">{title}</h1>
            {subtitle && <p className="mt-3 max-w-2xl text-base text-muted">{subtitle}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </div>
        <div className="space-y-5">{children}</div>
      </main>

      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </div>
  );
}
