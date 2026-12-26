import React from "react";
import { clsx } from "clsx";

export function Card({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={clsx(
        "rounded-lg border border-[#232933] bg-[#12151a] p-4",
        className
      )}
    >
      {children}
    </div>
  );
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
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer",
        size === "sm" ? "px-2.5 py-1 text-xs" : "px-3.5 py-1.5 text-sm",
        variant === "primary" && "bg-[#3b82f6] text-white hover:bg-[#2563eb]",
        variant === "secondary" &&
          "border border-[#2b323e] bg-[#171b22] text-[#e6ebf2] hover:bg-[#1f242d]",
        variant === "danger" &&
          "border border-red-900/60 bg-red-950/60 text-red-300 hover:bg-red-900/60",
        variant === "ghost" && "text-[#8b95a5] hover:text-[#e6ebf2] hover:bg-[#171b22]",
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
        "inline-flex items-center rounded px-2 py-0.5 text-[11px] font-medium border",
        tone === "neutral" && "border-[#2a313d] bg-[#171b22] text-[#a0aab8]",
        tone === "blue" && "border-blue-800/60 bg-blue-950/50 text-blue-300",
        tone === "green" && "border-emerald-800/60 bg-emerald-950/50 text-emerald-300",
        tone === "amber" && "border-amber-800/60 bg-amber-950/50 text-amber-300",
        tone === "red" && "border-red-800/60 bg-red-950/50 text-red-300"
      )}
    >
      {children}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  const tone =
    s === "verified" || s === "completed" || s === "indexed" || s === "accepted" || s === "active" || s === "approved" || s === "consolidated"
      ? "green"
      : s === "proposed" || s === "pending" || s === "queued" || s === "processing" || s === "running"
      ? "amber"
      : s === "disputed" || s === "rejected" || s === "failed" || s === "revoked"
      ? "red"
      : "neutral";
  return <Badge tone={tone}>{status}</Badge>;
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...props}
      className={clsx(
        "w-full rounded-md border border-[#2a313d] bg-[#0d1014] px-3 py-1.5 text-sm text-[#e6ebf2] placeholder-[#636e7d] focus:border-[#3b82f6] focus:outline-none",
        props.className
      )}
    />
  );
}

export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      {...props}
      className={clsx(
        "rounded-md border border-[#2a313d] bg-[#0d1014] px-2.5 py-1.5 text-sm text-[#e6ebf2] focus:border-[#3b82f6] focus:outline-none",
        props.className
      )}
    />
  );
}
