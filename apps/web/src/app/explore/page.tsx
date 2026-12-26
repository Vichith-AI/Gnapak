"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AppShell, SEARCH_EVENT, SEARCH_KEY } from "@/components/AppShell";
import { ForceGraph } from "@/components/ForceGraph";
import { useAppContext } from "@/components/Providers";
import { Badge, Button, Card, Input, Select, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

const TYPES = ["fact", "decision", "document", "memory", "session", "task"];

interface Item {
  type: string;
  id: string;
  title: string;
  snippet: string;
  content: string;
  edit_text?: string;
  status: string;
  updated_at: string;
  actions: string[];
}

export default function ExplorePage() {
  const { workspaceId, projectId } = useAppContext();
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const [type, setType] = useState("");
  const [sort, setSort] = useState("relevance");
  const [history, setHistory] = useState(false);
  const [limit, setLimit] = useState(30);
  const [editing, setEditing] = useState<{ item: Item; text: string } | null>(null);
  const [historyFor, setHistoryFor] = useState<Item | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [mapView, setMapView] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);

  // searches started from the command palette
  useEffect(() => {
    const take = () => {
      const pending = sessionStorage.getItem(SEARCH_KEY);
      if (!pending) return;
      sessionStorage.removeItem(SEARCH_KEY);
      setDraft(pending);
      setQuery(pending);
      setType("");
    };
    take();
    window.addEventListener(SEARCH_EVENT, take);
    return () => window.removeEventListener(SEARCH_EVENT, take);
  }, []);

  const results = useQuery({
    queryKey: ["explore", workspaceId, projectId, query, type, sort, history, limit],
    queryFn: () => {
      const qs = new URLSearchParams({ project_id: projectId!, q: query, sort, limit: String(limit) });
      if (type) qs.set("types", type);
      if (history) qs.set("include_history", "true");
      return apiFetch<any>(`/v1/explore?${qs}`, { workspaceId });
    },
    enabled: Boolean(workspaceId && projectId),
  });

  const versions = useQuery({
    queryKey: ["history", historyFor?.id],
    queryFn: () => apiFetch<any>(`/v1/explore/${historyFor!.type}/${historyFor!.id}/history`, { workspaceId }),
    enabled: Boolean(historyFor),
  });

  const act = useMutation({
    mutationFn: async ({ item, action, text }: { item: Item; action: string; text?: string }) => {
      const send = (path: string, method: string, body?: unknown) =>
        apiFetch(path, { method, workspaceId, body: body ? JSON.stringify(body) : undefined });
      if (item.type === "document") {
        if (action === "remove") return send(`/v1/documents/${item.id}`, "DELETE");
        return send(`/v1/documents/${item.id}/content`, "PUT", { content: text });
      }
      if (item.type === "session") return send(`/v1/memory/sessions/${item.id}`, "PATCH", { summary: text });
      if (action === "flag_stale")
        return send(`/v1/memory/${item.id}/stale`, "POST", { explanation: text || "Flagged as out of date" });
      const operation = action === "edit" ? "supersede" : action === "remove" ? "retract" : "verify";
      return send(`/v1/memory/${item.id}`, "PATCH", {
        operation,
        replacement_content: text,
        reason: "Changed in Explore",
      });
    },
    onSuccess: (_data, vars) => {
      setEditing(null);
      setNotice(
        vars.item.type === "document" && vars.action === "edit"
          ? "Saved. The new version is searchable once the worker has indexed it."
          : "Saved."
      );
      results.refetch();
    },
    onError: (err: Error) => setNotice(err.message),
  });

  async function startEdit(item: Item) {
    let text = item.edit_text ?? item.content;
    if (item.type === "document") {
      try {
        // the card shows one passage; editing needs the whole file
        const doc = await apiFetch<any>(`/v1/documents/${item.id}/source`, { workspaceId });
        text = doc.content;
      } catch (err: any) {
        setNotice(err.message);
        return;
      }
    }
    setEditing({ item, text });
  }

  const data = results.data;
  const items: Item[] = data?.items || [];
  const present = TYPES.filter((t) => items.some((i) => i.type === t));
  const mapNodes = [
    { id: "root", label: query || "Project memory", group: "root", size: 18 },
    ...present.map((t) => ({ id: `type:${t}`, label: t, group: t, size: 12 })),
    ...items.map((i) => ({ id: i.id, label: i.type === "document" ? i.title : i.snippet, group: i.type, size: 7 })),
  ];
  const mapLinks = [
    ...present.map((t) => ({ source: "root", target: `type:${t}` })),
    ...items.map((i) => ({ source: `type:${i.type}`, target: i.id })),
  ];
  // in map view only the selected node's card is listed, so it can be read and edited
  const listed = mapView ? items.filter((i) => i.id === picked) : items;

  return (
    <AppShell title="Explore" subtitle="Search everything this project remembers, and correct what is out of date.">
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery(draft);
          setLimit(30);
        }}
      >
        <div className="flex-1 min-w-60">
          <Input placeholder="Search for a topic, component or decision…" value={draft} onChange={(e) => setDraft(e.target.value)} />
        </div>
        <Button type="submit">Search</Button>
        <Select value={sort} onChange={(e) => setSort(e.target.value)} className="text-xs">
          <option value="relevance">Most relevant</option>
          <option value="recent">Most recent</option>
        </Select>
        <label className="flex items-center gap-1.5 text-xs text-muted">
          <input type="checkbox" checked={history} onChange={(e) => setHistory(e.target.checked)} />
          Show replaced and removed
        </label>
      </form>

      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant={type === "" ? "primary" : "secondary"} onClick={() => setType("")}>
          All
        </Button>
        {TYPES.map((t) => (
          <Button key={t} size="sm" variant={type === t ? "primary" : "secondary"} onClick={() => setType(t)}>
            {t}
            {!type && data ? ` (${data.counts[t]})` : ""}
          </Button>
        ))}
      </div>

      <div className="flex gap-2">
        <Button size="sm" variant={mapView ? "secondary" : "primary"} onClick={() => setMapView(false)}>
          List
        </Button>
        <Button size="sm" variant={mapView ? "primary" : "secondary"} onClick={() => setMapView(true)}>
          Map
        </Button>
      </div>

      {notice && <div className="text-xs text-accent">{notice}</div>}
      {results.error && <div className="text-xs text-red-400">{(results.error as Error).message}</div>}

      {data?.related?.length > 0 && (
        <Card className="space-y-1.5">
          <div className="display text-base">Connected to your search</div>
          {data.related.map((r: any) => (
            <div key={r.name} className="text-xs text-muted">
              <span className="text-ink">{r.name}</span>
              {r.links.length > 0 && <> — {r.links.join(" · ")}</>}
            </div>
          ))}
        </Card>
      )}

      {data && data.total === 0 && <div className="text-sm text-muted">Nothing matches.</div>}

      {mapView && items.length > 0 && (
        <Card>
          <ForceGraph nodes={mapNodes} links={mapLinks} selected={picked} onSelect={setPicked} />
          <p className="mt-2 text-xs text-muted">Select a node to open it below.</p>
        </Card>
      )}

      <div className="space-y-2">
        {listed.map((item) => (
          <Card key={`${item.type}-${item.id}`} className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <Badge tone="blue">{item.type}</Badge>
                <StatusBadge status={item.status} />
                <span className="text-sm font-medium truncate">{item.title}</span>
                <span className="text-[11px] text-faint">{new Date(item.updated_at).toLocaleString()}</span>
              </div>
              <div className="flex gap-1.5">
                {(item.type === "fact" || item.type === "decision") && (
                  <Button size="sm" variant="ghost" onClick={() => setHistoryFor(historyFor?.id === item.id ? null : item)}>
                    History
                  </Button>
                )}
                {item.actions.includes("edit") && (
                  <Button size="sm" variant="secondary" onClick={() => startEdit(item)}>
                    Edit
                  </Button>
                )}
                {item.actions.includes("verify") && (
                  <Button size="sm" variant="secondary" onClick={() => act.mutate({ item, action: "verify" })}>
                    Verify
                  </Button>
                )}
                {item.actions.includes("flag_stale") && (
                  <Button size="sm" variant="secondary" onClick={() => act.mutate({ item, action: "flag_stale" })}>
                    Mark stale
                  </Button>
                )}
                {item.actions.includes("remove") && (
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={() => {
                      if (window.confirm(`Remove this ${item.type} from the project's context?`))
                        act.mutate({ item, action: "remove" });
                    }}
                  >
                    Remove
                  </Button>
                )}
              </div>
            </div>

            {editing?.item.id === item.id ? (
              <div className="space-y-2">
                <textarea
                  className="field w-full min-h-32 p-3 text-sm font-mono"
                  value={editing.text}
                  onChange={(e) => setEditing({ item, text: e.target.value })}
                />
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    disabled={!editing.text.trim() || act.isPending}
                    onClick={() => act.mutate({ item, action: "edit", text: editing.text })}
                  >
                    Save
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => setEditing(null)}>
                    Cancel
                  </Button>
                </div>
              </div>
            ) : (
              <div className="text-sm text-soft whitespace-pre-wrap">{item.snippet}</div>
            )}

            {historyFor?.id === item.id && versions.data && (
              <div className="border-l-2 border-line pl-2.5 space-y-1 text-xs text-muted">
                {versions.data.versions.map((v: any) => (
                  <div key={v.id}>
                    {new Date(v.valid_from).toLocaleDateString()} · {v.status} · {v.text}
                  </div>
                ))}
                {versions.data.evidence.map((e: any, i: number) => (
                  <div key={i}>
                    Source ({e.stance}): {e.excerpt}
                  </div>
                ))}
              </div>
            )}
          </Card>
        ))}
      </div>

      {data && data.total > data.items.length && limit < 200 && (
        <Button variant="secondary" onClick={() => setLimit(limit + 30)}>
          Show more ({data.total - data.items.length} left)
        </Button>
      )}
    </AppShell>
  );
}
