"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, Minus, Plus } from "lucide-react";

export interface GraphNode {
  id: string;
  label: string;
  group: string;
  size?: number;
}
export interface GraphLink {
  source: string;
  target: string;
  label?: string;
}

const PALETTE = ["#35c7b2", "#f5f6f5", "#8fe3d6", "#e3b778", "#a7acad", "#6f7678"];
// common groups get fixed colours so neighbours stay easy to tell apart
const FIXED: Record<string, string> = {
  component: "#35c7b2", service: "#f5f6f5", framework: "#8fe3d6", model: "#e3b778", person: "#e3b778",
};
export function groupColor(group: string): string {
  if (FIXED[group]) return FIXED[group];
  let h = 0;
  for (const ch of group) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

interface Body {
  x: number;
  y: number;
  vx: number;
  vy: number;
}

/** Small force-directed graph: drag nodes, drag the background to pan, +/- or Ctrl+wheel to zoom. */
export function ForceGraph({
  nodes,
  links,
  selected,
  onSelect,
  className = "h-[560px]",
}: {
  nodes: GraphNode[];
  links: GraphLink[];
  selected?: string | null;
  onSelect?: (id: string) => void;
  className?: string;
}) {
  const bodies = useRef(new Map<string, Body>());
  const heat = useRef(1);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ id: string | null; x: number; y: number; moved: boolean } | null>(null);
  const [, setFrame] = useState(0);
  const [hover, setHover] = useState<string | null>(null);
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  // drawing units match screen pixels, so a phone gets full-size dots and labels
  const [box, setBox] = useState({ w: 800, h: 560 });
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const watch = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width && height) setBox({ w: width, h: height });
    });
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  const signature = nodes.map((n) => n.id).join() + "|" + links.length;

  const neighbours = useMemo(() => {
    const map = new Map<string, Set<string>>();
    for (const l of links) {
      if (!map.has(l.source)) map.set(l.source, new Set());
      if (!map.has(l.target)) map.set(l.target, new Set());
      map.get(l.source)!.add(l.target);
      map.get(l.target)!.add(l.source);
    }
    return map;
  }, [links]);

  useEffect(() => {
    const map = bodies.current;
    nodes.forEach((n, i) => {
      // golden-angle spiral: an even, repeatable starting layout
      const angle = i * 2.39996;
      const r = 28 * Math.sqrt(i + 1);
      if (!map.has(n.id)) map.set(n.id, { x: Math.cos(angle) * r, y: Math.sin(angle) * r, vx: 0, vy: 0 });
    });
    for (const id of [...map.keys()]) if (!nodes.some((n) => n.id === id)) map.delete(id);
    touched.current = false;
    heat.current = 1;

    const step = () => {
      const list = nodes.map((n) => map.get(n.id)!);
      const a = heat.current;
      for (let i = 0; i < list.length; i++) {
        const p = list[i];
        for (let j = i + 1; j < list.length; j++) {
          const q = list[j];
          let dx = p.x - q.x;
          let dy = p.y - q.y;
          const d2 = Math.max(dx * dx + dy * dy, 80);
          const f = (14000 * a) / d2;
          const d = Math.sqrt(d2);
          dx /= d;
          dy /= d;
          p.vx += dx * f;
          p.vy += dy * f;
          q.vx -= dx * f;
          q.vy -= dy * f;
        }
        p.vx -= p.x * 0.009 * a;
        p.vy -= p.y * 0.015 * a;
      }
      for (const l of links) {
        const s = map.get(l.source);
        const t = map.get(l.target);
        if (!s || !t) continue;
        const dx = t.x - s.x;
        const dy = t.y - s.y;
        const d = Math.hypot(dx, dy) || 1;
        const f = ((d - 140) / d) * 0.045 * a;
        s.vx += dx * f;
        s.vy += dy * f;
        t.vx -= dx * f;
        t.vy -= dy * f;
      }
      nodes.forEach((n) => {
        const b = map.get(n.id)!;
        if (drag.current?.id === n.id) {
          b.vx = b.vy = 0;
          return;
        }
        b.vx *= 0.82;
        b.vy *= 0.82;
        b.x += b.vx;
        b.y += b.vy;
      });
      heat.current *= 0.985;
    };

    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      for (let i = 0; i < 300; i++) step();
      setFrame((f) => f + 1);
      return;
    }
    let raf = 0;
    const loop = () => {
      if (heat.current > 0.02) {
        step();
        setFrame((f) => f + 1);
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature]);

  const touched = useRef(false);
  const fit = () => {
    const list = [...bodies.current.values()];
    if (!list.length) return { x: 0, y: 0, k: 1 };
    const xs = list.map((b) => b.x);
    const ys = list.map((b) => b.y);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const k = Math.max(0.55, Math.min(1.7, (box.w - 40) / (x1 - x0 + 90), (box.h - 40) / (y1 - y0 + 90)));
    return { x: -((x0 + x1) / 2) * k, y: -((y0 + y1) / 2) * k, k };
  };
  const shownView = touched.current ? view : fit();

  const zoom = (factor: number) => {
    const from = touched.current ? null : fit();
    touched.current = true;
    setView((v) => {
      const base = from ?? v;
      return { ...base, k: Math.min(3, Math.max(0.2, base.k * factor)) };
    });
  };
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;

  // plain wheel keeps scrolling the page; Ctrl+wheel (or pinch) zooms the graph
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      zoomRef.current(e.deltaY < 0 ? 1.1 : 0.9);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  /** pointer position in the svg's own units */
  const local = (e: React.PointerEvent) => {
    const m = svg.current!.getScreenCTM()!.inverse();
    return new DOMPoint(e.clientX, e.clientY).matrixTransform(m);
  };

  const down = (e: React.PointerEvent, id: string | null) => {
    e.stopPropagation();
    svg.current!.setPointerCapture(e.pointerId);
    const p = local(e);
    if (id && !touched.current) {
      setView(fit());
      touched.current = true;
    }
    drag.current = { id, x: p.x, y: p.y, moved: false };
  };

  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const p = local(e);
    const dx = p.x - d.x;
    const dy = p.y - d.y;
    if (Math.abs(dx) + Math.abs(dy) > 2) d.moved = true;
    if (!d.moved) return;
    if (d.id) {
      const b = bodies.current.get(d.id)!;
      b.x += dx / shownView.k;
      b.y += dy / shownView.k;
      heat.current = Math.max(heat.current, 0.3);
      setFrame((f) => f + 1);
    } else {
      const base = touched.current ? view : fit();
      touched.current = true;
      setView({ ...base, x: base.x + dx, y: base.y + dy });
    }
    d.x = p.x;
    d.y = p.y;
  };

  const up = () => {
    const d = drag.current;
    if (d?.id && !d.moved) onSelect?.(d.id);
    drag.current = null;
  };

  const focus = hover || selected || null;
  const radius = (id: string) => 7 + Math.min(17, (neighbours.get(id)?.size || 0) * 2.4);
  const lit = (id: string) => !focus || id === focus || neighbours.get(focus)?.has(id);

  return (
    <div className={`relative ${className}`}>
      <div aria-hidden className="dotgrid absolute inset-0" />
      <svg
        ref={svg}
        viewBox={`${-box.w / 2} ${-box.h / 2} ${box.w} ${box.h}`}
        role="img"
        aria-label={`Graph of ${nodes.length} nodes and ${links.length} links`}
        className="relative h-full w-full touch-none select-none cursor-grab active:cursor-grabbing"
        onPointerDown={(e) => down(e, null)}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
      >
        <g transform={`translate(${shownView.x} ${shownView.y}) scale(${shownView.k})`}>
          {links.map((l, i) => {
            const s = bodies.current.get(l.source);
            const t = bodies.current.get(l.target);
            if (!s || !t) return null;
            const on = focus && (l.source === focus || l.target === focus);
            const mx = (s.x + t.x) / 2 - (t.y - s.y) * 0.14;
            const my = (s.y + t.y) / 2 + (t.x - s.x) * 0.14;
            // stop short of the target so the arrowhead is visible
            const dx = t.x - mx;
            const dy = t.y - my;
            const len = Math.hypot(dx, dy) || 1;
            const gap = radius(l.target) + 4;
            const ex = t.x - (dx / len) * gap;
            const ey = t.y - (dy / len) * gap;
            const angle = (Math.atan2(dy, dx) * 180) / Math.PI;
            const path = `M${s.x},${s.y} Q${mx},${my} ${ex},${ey}`;
            return (
              <g key={i} opacity={focus && !on ? (hover ? 0.12 : 0.55) : 1}>
                <path d={path} fill="none" stroke={on ? "#35c7b2" : "#3a4143"} strokeWidth={on ? 1.5 : 1} />
                <path d="M-7,-4 L0,0 L-7,4 z" transform={`translate(${ex} ${ey}) rotate(${angle})`} fill={on ? "#35c7b2" : "#3a4143"} />
                {on && (
                  <>
                    {/* a dot that travels the way the sentence reads */}
                    <circle r="2.4" fill="#35c7b2">
                      <animateMotion dur="1.8s" repeatCount="indefinite" path={path} />
                    </circle>
                    {l.label && (
                      <text x={(s.x + 2 * mx + ex) / 4} y={(s.y + 2 * my + ey) / 4 - 4} fill="#8fe3d6" fontSize="10" textAnchor="middle" paintOrder="stroke" stroke="#050505" strokeWidth="3">
                        {l.label}
                      </text>
                    )}
                  </>
                )}
              </g>
            );
          })}
          {nodes.map((n) => {
            const b = bodies.current.get(n.id);
            if (!b) return null;
            const color = groupColor(n.group);
            const r = radius(n.id);
            return (
              <g
                key={n.id}
                transform={`translate(${b.x} ${b.y})`}
                opacity={lit(n.id) ? 1 : hover ? 0.22 : 0.6}
                className="cursor-pointer outline-none"
                tabIndex={0}
                role="button"
                aria-label={n.label}
                onKeyDown={(e) => e.key === "Enter" && onSelect?.(n.id)}
                onPointerDown={(e) => down(e, n.id)}
                onPointerEnter={() => setHover(n.id)}
                onPointerLeave={() => setHover(null)}
                onFocus={() => setHover(n.id)}
                onBlur={() => setHover(null)}
              >
                <circle r={r + 8} fill="none" stroke={color} strokeDasharray="2 4" opacity={selected === n.id ? 0.9 : 0} />
                <circle r={r} fill={selected === n.id ? color : "#050505"} stroke={color} strokeWidth={1.6} />
                <circle r={r * 0.3} fill={selected === n.id ? "#050505" : color} />
                <text y={r + 15} fill="#f5f6f5" fontSize={(neighbours.get(n.id)?.size || 0) > 2 ? 13 : 10.5} fontWeight={selected === n.id ? 700 : 500} textAnchor="middle" paintOrder="stroke" stroke="#050505" strokeWidth="3">
                  {n.label.length > 26 ? n.label.slice(0, 25) + "…" : n.label}
                </text>
              </g>
            );
          })}
        </g>
      </svg>
      <div className="absolute right-0 top-0 flex gap-1 rounded-full border border-line bg-night p-1">
        {[
          { label: "Zoom in", icon: Plus, run: () => zoom(1.25) },
          { label: "Zoom out", icon: Minus, run: () => zoom(0.8) },
          { label: "Reset view", icon: Maximize2, run: () => { touched.current = false; setFrame((f) => f + 1); } },
        ].map(({ label, icon: Icon, run }) => (
          <button key={label} onClick={run} title={label} aria-label={label} className="cursor-pointer rounded-lg p-1.5 text-muted hover:bg-white/10 hover:text-ink">
            <Icon className="h-3.5 w-3.5" />
          </button>
        ))}
      </div>
    </div>
  );
}
