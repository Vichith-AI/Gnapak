"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Brain,
  Database,
  FolderGit2,
  GitBranch,
  Layers,
  LayoutDashboard,
  LogOut,
  Plug,
  Search,
} from "lucide-react";
import { clsx } from "clsx";
import { useAppContext } from "@/components/Providers";
import { Select } from "@/components/ui";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/workspaces", label: "Workspaces", icon: Layers },
  { href: "/projects", label: "Projects", icon: FolderGit2 },
  { href: "/knowledge", label: "Knowledge", icon: Database },
  { href: "/memory", label: "Memory Explorer", icon: Brain },
  { href: "/graph", label: "Knowledge Graph", icon: GitBranch },
  { href: "/playground", label: "Retrieval Playground", icon: Search },
  { href: "/mcp", label: "MCP Connections", icon: Plug },
  { href: "/analytics", label: "Analytics", icon: Activity },
];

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
  const { workspaces, workspaceId, setWorkspaceId, projects, projectId, setProjectId, logout } =
    useAppContext();

  return (
    <div className="min-h-screen flex bg-[#0b0d10] text-[#e6ebf2]">
      <aside className="w-60 shrink-0 border-r border-[#232933] bg-[#0e1116] flex flex-col">
        <div className="px-4 py-3.5 border-b border-[#232933]">
          <div className="flex items-center justify-between">
            <span className="font-semibold tracking-tight text-sm">Gnapak</span>
            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#171b22] border border-[#2a313d] text-[#8b95a5]">
              v0.1
            </span>
          </div>
          <div className="text-[11px] text-[#8b95a5] mt-0.5">Context Engine</div>
        </div>

        <div className="p-3 space-y-2 border-b border-[#232933]">
          <div>
            <div className="text-[10px] uppercase tracking-wider text-[#6e7787] mb-1">Workspace</div>
            <Select
              value={workspaceId || ""}
              onChange={(e) => setWorkspaceId(e.target.value)}
              className="w-full text-xs"
            >
              {workspaces.map((ws) => (
                <option key={ws.id} value={ws.id}>
                  {ws.name}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <div className="text-[10px] uppercase tracking-wider text-[#6e7787] mb-1">Project</div>
            <Select
              value={projectId || ""}
              onChange={(e) => setProjectId(e.target.value)}
              className="w-full text-xs"
            >
              {projects.length === 0 && <option value="">No projects</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          </div>
        </div>

        <nav className="flex-1 p-2 space-y-0.5 overflow-y-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={clsx(
                  "flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors",
                  active
                    ? "bg-[#192231] text-[#60a5fa] border border-[#273852]"
                    : "text-[#9ca5b4] hover:text-[#e6ebf2] hover:bg-[#151921] border border-transparent"
                )}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="p-2 border-t border-[#232933]">
          <button
            onClick={logout}
            className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-xs text-[#8b95a5] hover:text-[#e6ebf2] hover:bg-[#151921] cursor-pointer"
          >
            <LogOut className="h-3.5 w-3.5" />
            <span>Sign out</span>
          </button>
        </div>
      </aside>

      <main className="flex-1 min-w-0 flex flex-col">
        <header className="px-6 py-4 border-b border-[#232933] bg-[#0e1116]/60 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-base font-semibold tracking-tight">{title}</h1>
            {subtitle && <p className="text-xs text-[#8b95a5] mt-0.5">{subtitle}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
        <div className="p-6 flex-1 overflow-y-auto space-y-5">{children}</div>
      </main>
    </div>
  );
}
