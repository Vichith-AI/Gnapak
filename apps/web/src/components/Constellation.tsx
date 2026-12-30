"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

export type Moment = {
  at: string;
  kind: string;
  id: string;
  title: string;
  text?: string;
  by?: string;
  state?: string;
};

// inner to outer
export const RINGS = [
  { key: "decision", label: "Decisions", color: "#35c7b2" },
  { key: "semantic", label: "Notes", color: "#f5f6f5" },
  { key: "procedural", label: "How-tos", color: "#8fe3d6" },
  { key: "issue", label: "Problems", color: "#e3b778" },
  { key: "task", label: "Task work", color: "#a7acad" },
  { key: "file", label: "Files", color: "#6f7678" },
];
export const ringOf = (kind: string) => {
  const i = RINGS.findIndex((r) => r.key === (kind.startsWith("task") ? "task" : kind));
  return i < 0 ? 1 : i;
};
export const linkTo = (m: Moment) =>
  m.kind === "file" ? `/knowledge?tab=files&id=${m.id}` : m.kind.startsWith("task") ? `/tasks?id=${m.id}` : `/knowledge?id=${m.id}`;

/** The project's memory as a sky: one dot per thing saved, one orbit per kind, newest at the top. */
export function Constellation({ name, moments }: { name: string; moments: Moment[] }) {
  const router = useRouter();
  const [over, setOver] = useState<Moment | null>(null);
  const rings = RINGS.map((ring, i) => ({ ...ring, i, items: moments.filter((m) => ringOf(m.kind) === i) })).filter((r) => r.items.length);

  return (
    <figure className="sky relative">
      <div aria-hidden className="dotgrid absolute inset-0" />
      <svg viewBox="-300 -300 600 600" className="relative mx-auto block w-full max-w-[520px]" role="group" aria-label="Recent memory, one dot per item">
        {rings.map((ring, slot) => {
          const radius = 74 + slot * (206 / Math.max(rings.length - 1, 1));
          return (
            <g key={ring.key}>
              <circle r={radius} fill="none" stroke="#1c2021" />
              <g className="orbit" style={{ animationDuration: `${140 + slot * 60}s`, animationDirection: slot % 2 ? "reverse" : "normal" }}>
                {ring.items.map((m, n) => {
                  const angle = -Math.PI / 2 + (n / ring.items.length) * Math.PI * 2 + slot * 0.7;
                  const x = Math.cos(angle) * radius;
                  const y = Math.sin(angle) * radius;
                  const waiting = m.state === "pending";
                  const active = over === m;
                  return (
                    <g
                      key={`${m.id}-${m.at}`}
                      transform={`translate(${x} ${y})`}
                      tabIndex={0}
                      role="link"
                      aria-label={`${ring.label}: ${m.title}`}
                      className="cursor-pointer outline-none"
                      onMouseEnter={() => setOver(m)}
                      onFocus={() => setOver(m)}
                      onClick={() => router.push(linkTo(m))}
                      onKeyDown={(e) => e.key === "Enter" && router.push(linkTo(m))}
                    >
                      <circle r="13" fill="transparent" />
                      {active && <line x1="0" y1="0" x2={-x} y2={-y} stroke={ring.color} strokeOpacity="0.45" />}
                      <circle r={active ? 8 : 4.5} fill={waiting ? "#050505" : ring.color} stroke={ring.color} strokeWidth="1.6" />
                    </g>
                  );
                })}
              </g>
            </g>
          );
        })}
        <circle r="50" fill="#050505" stroke="#35c7b2" strokeWidth="1.5" />
        <text textAnchor="middle" y="6" fill="#f5f6f5" fontSize={name.length > 9 ? 13 : 19} className="display">
          {name.length > 13 ? `${name.slice(0, 12)}…` : name}
        </text>
      </svg>
      <figcaption className="relative min-h-16 text-center">
        {over ? (
          <>
            <span className="eyebrow">{over.kind.replace("_", " ")}{over.state === "pending" ? " · waiting for review" : ""}</span>
            <span className="mx-auto mt-1 line-clamp-2 block max-w-lg text-[15px] text-ink">{over.title}</span>
          </>
        ) : (
          <span className="flex flex-wrap justify-center gap-x-5 gap-y-1 text-xs text-faint">
            {rings.map((r) => (
              <span key={r.key} className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full" style={{ background: r.color }} />
                {r.label}
              </span>
            ))}
          </span>
        )}
      </figcaption>
    </figure>
  );
}
