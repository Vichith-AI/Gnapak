"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { clsx } from "clsx";
import { AppShell } from "@/components/AppShell";

const PAGES = [
  { href: "/settings", label: "Projects" },
  { href: "/settings/agents", label: "Agents" },
  { href: "/settings/people", label: "People" },
  { href: "/settings/usage", label: "Usage" },
  { href: "/settings/account", label: "Account" },
];

export function SettingsShell({ title, subtitle, actions, children }: { title: string; subtitle?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode }) {
  const pathname = usePathname();
  return (
    <AppShell title={title} subtitle={subtitle} actions={actions}>
      <div className="grid gap-6 lg:grid-cols-[180px_1fr] lg:gap-10">
        <nav aria-label="Settings" className="-mx-4 flex gap-1 overflow-x-auto px-4 [scrollbar-width:none] lg:mx-0 lg:flex-col lg:px-0">
          {PAGES.map((p) => (
            <Link key={p.href} href={p.href} aria-current={pathname === p.href ? "page" : undefined} className={clsx("flex min-h-10 shrink-0 items-center rounded-[10px] px-3 text-sm font-medium", pathname === p.href ? "bg-surface text-ink" : "text-muted hover:text-ink")}>
              {p.label}
            </Link>
          ))}
        </nav>
        <div className="min-w-0 space-y-8">{children}</div>
      </div>
    </AppShell>
  );
}
