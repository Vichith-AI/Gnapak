"use client";

import { useId } from "react";

type Node = { id: string; name: string; entity_type: string };
type Edge = { source_id: string; target_id: string; relation_type: string };
const words = (value: string) => value.toLowerCase().replaceAll("_", " ");

/** A stable neighbourhood, with readable cards and explicit arrow direction. */
export function ConnectionDiagram({ nodes, edges, selected, onSelect }: {
  nodes: Node[]; edges: Edge[]; selected: string; onSelect: (id: string) => void;
}) {
  const marker = useId().replaceAll(":", "");
  const mine = edges.filter((e) => e.source_id === selected || e.target_id === selected);
  const neighbours = nodes.filter((n) => n.id !== selected && mine.some((e) => e.source_id === n.id || e.target_id === n.id));
  const incoming = neighbours.filter((n) => mine.some((e) => e.source_id === n.id && e.target_id === selected));
  const left = incoming.slice(0, 4);
  const right = neighbours.filter((n) => !incoming.some((l) => l.id === n.id)).slice(0, 4);
  const height = Math.max(280, Math.max(left.length, right.length) * 96 + 48);
  const positions = new Map<string, { x: number; y: number }>();
  positions.set(selected, { x: 380, y: height / 2 });
  for (const [list, x] of [[left, 112], [right, 648]] as const) {
    list.forEach((node, i) => positions.set(node.id, { x, y: height / 2 + (i - (list.length - 1) / 2) * 96 }));
  }
  const shown = nodes.filter((n) => positions.has(n.id));
  return (
    <div>
      <div className="overflow-x-auto rounded-control bg-well" tabIndex={0} aria-label="Connection diagram. Scroll horizontally on smaller screens.">
        <svg role="group" aria-label={`Connections for ${nodes.find((n) => n.id === selected)?.name}`} viewBox={`0 0 760 ${height}`} className="w-full min-w-[760px]" style={{ maxHeight: 1000 }}>
          <defs><marker id={marker} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#35c7b2" /></marker></defs>
          {mine.map((e, i) => {
            const a = positions.get(e.source_id), b = positions.get(e.target_id);
            if (!a || !b) return null;
            const forward = b.x > a.x;
            const x1 = a.x + (forward ? 96 : -96), x2 = b.x + (forward ? -102 : 102);
            const reciprocal = mine.some((o) => o.source_id === e.target_id && o.target_id === e.source_id);
            const dy = reciprocal ? (forward ? -13 : 13) : 0;
            return <g key={`${e.source_id}-${e.target_id}-${i}`} aria-hidden="true">
              <path d={`M ${x1} ${a.y + dy} C ${(x1 + x2) / 2} ${a.y + dy}, ${(x1 + x2) / 2} ${b.y + dy}, ${x2} ${b.y + dy}`} fill="none" stroke="#35c7b2" strokeOpacity=".6" strokeWidth="1.5" markerEnd={`url(#${marker})`} />
              <text x={(x1 + x2) / 2} y={(forward ? b.y : a.y) + dy - 12} textAnchor="middle" fill="#a7acad" fontSize="12">{words(e.relation_type)}</text>
            </g>;
          })}
          {shown.map((n) => {
            const p = positions.get(n.id)!;
            return <foreignObject key={n.id} x={p.x - 96} y={p.y - 38} width="192" height="76">
              <button onClick={() => onSelect(n.id)} aria-pressed={n.id === selected} className={`h-full w-full cursor-pointer rounded-control px-3 text-left focus-visible:outline-2 focus-visible:outline-offset-[-3px] focus-visible:outline-accent ${n.id === selected ? "bg-accent text-night" : "bg-raised text-ink"}`}>
                <span className={`block text-[11px] capitalize ${n.id === selected ? "text-night/75" : "text-muted"}`}>{n.entity_type}</span>
                <span className="mt-1 line-clamp-2 block break-words text-sm font-semibold leading-tight">{n.name}</span>
              </button>
            </foreignObject>;
          })}
        </svg>
      </div>
      {neighbours.length > left.length + right.length && <p className="mt-3 text-sm text-muted">Showing the first {left.length + right.length} neighbours. Every connection is listed below.</p>}
    </div>
  );
}
