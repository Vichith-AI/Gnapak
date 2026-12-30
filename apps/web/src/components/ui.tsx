"use client";

import React, { useEffect, useRef } from "react";
import { clsx } from "clsx";
import { X } from "lucide-react";

export function Card({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={clsx("tile p-5", className)}>{children}</div>;
}

export function Button({
  children,
  variant = "primary",
  size = "md",
  className,
  type = "button",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
  size?: "sm" | "md";
}) {
  return (
    <button
      type={type}
      {...props}
      className={clsx(
        "inline-flex cursor-pointer items-center justify-center gap-1.5 whitespace-nowrap rounded-control font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        size === "sm" ? "min-h-9 px-3 text-[13px]" : "min-h-11 px-5 text-sm",
        variant === "primary" && "bg-accent text-night enabled:hover:bg-[#4ad6c2]",
        variant === "secondary" && "bg-raised text-ink enabled:hover:bg-[#25292a]",
        variant === "danger" && "bg-raised text-rose-300 enabled:hover:bg-rose-950",
        variant === "ghost" && "text-muted hover:text-ink",
        className
      )}
    >
      {children}
    </button>
  );
}

type Tone = "neutral" | "green" | "amber" | "red";

export function Badge({ children, tone = "neutral" }: { children: React.ReactNode; tone?: Tone | "blue" }) {
  return (
    <span
      className={clsx(
        "inline-flex items-center whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium",
        (tone === "neutral" || tone === "blue") && "bg-raised text-soft",
        tone === "green" && "bg-accent/12 text-accent",
        tone === "amber" && "bg-amber-400/10 text-amber-200",
        tone === "red" && "bg-rose-400/10 text-rose-300"
      )}
    >
      {children}
    </span>
  );
}

// One plain word per state, the same everywhere
const STATES: Record<string, [string, Tone]> = {
  approved: ["Approved", "green"],
  pending: ["Waiting for review", "amber"],
  disputed: ["Reported", "red"],
  superseded: ["Replaced", "neutral"],
  rejected: ["Rejected", "neutral"],
  active: ["In progress", "green"],
  blocked: ["Blocked", "red"],
  done: ["Done", "neutral"],
  completed: ["Done", "neutral"],
  abandoned: ["Dropped", "neutral"],
  indexed: ["Ready", "green"],
  queued: ["Reading", "amber"],
  processing: ["Reading", "amber"],
  running: ["Reading", "amber"],
  failed: ["Could not be read", "red"],
  revoked: ["Revoked", "neutral"],
};
const ALIASES: Record<string, string> = {
  verified: "approved", accepted: "approved", consolidated: "approved", proposed: "pending", retracted: "rejected",
};

export function StatusBadge({ status }: { status: string }) {
  const key = status.toLowerCase();
  const [label, tone] = STATES[ALIASES[key] || key] || [status, "neutral"];
  return <Badge tone={tone}>{label}</Badge>;
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx("field min-h-11 w-full px-3.5 text-[15px] sm:text-sm", props.className)} />;
}

export function Textarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={clsx("field w-full p-3.5 text-[15px] leading-relaxed sm:text-sm", props.className)} />;
}

export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={clsx("field min-h-9 px-2.5 text-[13px]", props.className)} />;
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="text-[13px] font-medium text-soft">{label}</span>
      {hint && <span className="mt-0.5 block text-[13px] text-faint">{hint}</span>}
      <span className="mt-2 block">{children}</span>
    </label>
  );
}

/** A row of choices where one is active. */
export function Tabs<T extends string>({
  value,
  onChange,
  items,
  label,
}: {
  value: T;
  onChange: (v: T) => void;
  items: { value: T; label: string; count?: number }[];
  label: string;
}) {
  return (
    <div role="tablist" aria-label={label} className="-mx-1 flex gap-1 overflow-x-auto px-1 py-1 [scrollbar-width:none]">
      {items.map((item) => (
        <button
          key={item.value}
          role="tab"
          aria-selected={value === item.value}
          onClick={() => onChange(item.value)}
          className={clsx(
            "min-h-9 cursor-pointer whitespace-nowrap rounded-[10px] px-3 text-[13px] font-medium transition-colors",
            value === item.value ? "bg-raised text-ink" : "text-muted hover:text-ink"
          )}
        >
          {item.label}
          {item.count !== undefined && <span className="ml-1.5 tabular-nums text-faint">{item.count.toLocaleString()}</span>}
        </button>
      ))}
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="tile px-6 py-14 text-center">
      <p className="display text-xl">{title}</p>
      {children && <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-muted">{children}</p>}
      {action && <div className="mt-6 flex justify-center">{action}</div>}
    </div>
  );
}

export function Loading({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-2">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-16 animate-pulse rounded-control bg-surface" />
      ))}
    </div>
  );
}

export function Notice({ children, tone = "red" }: { children: React.ReactNode; tone?: "red" | "green" | "amber" }) {
  return (
    <div
      role={tone === "red" ? "alert" : "status"}
      className={clsx(
        "rounded-control px-4 py-3 text-sm",
        tone === "red" && "bg-rose-400/10 text-rose-200",
        tone === "amber" && "bg-amber-400/10 text-amber-100",
        tone === "green" && "bg-accent/12 text-accent"
      )}
    >
      {children}
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  return error ? <Notice>{(error as Error).message}</Notice> : null;
}

export function Dialog({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) {
      el.showModal();
      el.querySelector<HTMLElement>("input, textarea, select")?.focus();
    }
    if (!open && el.open) el.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onMouseDown={(e) => e.target === ref.current && onClose()}
      aria-label={title}
      className="m-auto max-h-[92dvh] w-[min(640px,calc(100vw-24px))] overflow-y-auto rounded-tile border border-line bg-surface p-0 text-ink backdrop:bg-black/70"
    >
      {open && (
        <div className="p-5 sm:p-7">
          <div className="mb-6 flex items-start justify-between gap-4">
            <h2 className="display text-2xl">{title}</h2>
            <button aria-label="Close" onClick={onClose} className="-mr-2 -mt-1 cursor-pointer rounded-lg p-2 text-muted hover:text-ink">
              <X className="h-5 w-5" />
            </button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}

export function Progress({ done, total }: { done: number; total: number }) {
  return (
    <div className="h-1 overflow-hidden rounded-full bg-white/8" aria-hidden>
      <div className="h-full rounded-full bg-accent" style={{ width: `${total ? (done / total) * 100 : 0}%` }} />
    </div>
  );
}

export function ago(iso?: string | null): string {
  if (!iso) return "never";
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`;
  const days = Math.round(minutes / 1440);
  if (days < 14) return days === 1 ? "yesterday" : `${days} days ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
