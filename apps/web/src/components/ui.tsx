import React from "react";
import { clsx } from "clsx";

export function Card({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={clsx("tile rise p-5", className)}>{children}</div>;
}

export function Button({
  children,
  variant = "primary",
  size = "md",
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
  size?: "sm" | "md";
}) {
  return (
    <button
      {...props}
      className={clsx(
        "inline-flex items-center justify-center gap-1.5 rounded-control font-semibold transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed",
        size === "sm" ? "px-3 py-1.5 text-xs" : "px-5 py-2.5 text-sm",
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

export function Badge({
  children,
  tone = "neutral",
}: {
  children: React.ReactNode;
  tone?: "neutral" | "blue" | "green" | "amber" | "red";
}) {
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-medium",
        tone === "neutral" && "bg-raised text-soft",
        tone === "blue" && "bg-raised text-ink",
        tone === "green" && "bg-accent/12 text-accent",
        tone === "amber" && "bg-amber-400/10 text-amber-200",
        tone === "red" && "bg-rose-400/10 text-rose-300"
      )}
    >
      {children}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  const tone = ["verified", "completed", "indexed", "accepted", "active", "approved", "consolidated", "done"].includes(s)
    ? "green"
    : ["proposed", "pending", "queued", "processing", "running", "blocked"].includes(s)
    ? "amber"
    : ["disputed", "rejected", "failed", "revoked"].includes(s)
    ? "red"
    : "neutral";
  return <Badge tone={tone}>{status}</Badge>;
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx("field w-full px-3 py-2 text-sm", props.className)} />;
}

export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={clsx("field px-2.5 py-1.5 text-sm", props.className)} />;
}
