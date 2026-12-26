"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { RefreshCw, Trash2, Upload } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { useAppContext } from "@/components/Providers";
import { Badge, Button, Card, StatusBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";

export default function KnowledgePage() {
  const { workspaceId, projectId } = useAppContext();
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);

  const docsQ = useQuery({
    queryKey: ["documents", workspaceId, projectId],
    queryFn: () =>
      apiFetch<any[]>(`/v1/documents?project_id=${projectId}`, { workspaceId }),
    enabled: Boolean(workspaceId && projectId),
    refetchInterval: 4000,
  });

  const detailQ = useQuery({
    queryKey: ["document-detail", workspaceId, selectedDocId],
    queryFn: () => apiFetch<any>(`/v1/documents/${selectedDocId}`, { workspaceId }),
    enabled: Boolean(workspaceId && selectedDocId),
  });

  const contentQ = useQuery({
    queryKey: ["document-content", workspaceId, selectedDocId],
    queryFn: () => apiFetch<any>(`/v1/documents/${selectedDocId}/content`, { workspaceId }),
    enabled: Boolean(workspaceId && selectedDocId),
  });

  const chunksQ = useQuery({
    queryKey: ["document-chunks", workspaceId, selectedDocId],
    queryFn: () => apiFetch<any[]>(`/v1/documents/${selectedDocId}/chunks`, { workspaceId }),
    enabled: Boolean(workspaceId && selectedDocId),
  });

  async function handleFiles(files: FileList | null) {
    if (!files || !projectId || !workspaceId) return;
    setUploadStatus(`Uploading ${files.length} file(s)...`);
    for (const file of Array.from(files)) {
      const form = new FormData();
      form.append("project_id", projectId);
      form.append("file", file);
      await apiFetch("/v1/documents/upload", {
        method: "POST",
        workspaceId,
        body: form,
      });
    }
    setUploadStatus(`Queued ${files.length} file(s) for background ingestion.`);
    docsQ.refetch();
  }

  const reprocess = useMutation({
    mutationFn: (docId: string) =>
      apiFetch(`/v1/documents/${docId}/process`, { method: "POST", workspaceId }),
    onSuccess: () => docsQ.refetch(),
  });

  const removeDoc = useMutation({
    mutationFn: (docId: string) =>
      apiFetch(`/v1/documents/${docId}`, { method: "DELETE", workspaceId }),
    onSuccess: () => {
      setSelectedDocId(null);
      docsQ.refetch();
    },
  });

  const docs = docsQ.data || [];

  return (
    <AppShell
      title="Knowledge"
      subtitle="Upload, inspect versions, preview parsed documents, and monitor async chunking."
    >
      <Card
        className={`border-dashed transition-colors ${
          dragActive ? "border-[#3b82f6] bg-[#141d2b]" : "border-[#2e3644]"
        }`}
      >
        <label
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            handleFiles(e.dataTransfer.files);
          }}
          className="flex flex-col items-center justify-center py-6 cursor-pointer text-center gap-2"
        >
          <Upload className="h-5 w-5 text-[#3b82f6]" />
          <div className="text-sm font-medium">
            Drag & drop PDF, Markdown, DOCX, HTML, JSON, CSV, or Code files
          </div>
          <div className="text-xs text-[#8b95a5]">
            Multiple files supported · Enqueued asynchronously via Redis/Dramatiq
          </div>
          <input
            type="file"
            multiple
            className="hidden"
            onChange={(e) => handleFiles(e.target.files)}
          />
        </label>
        {uploadStatus && (
          <div className="text-xs text-blue-300 text-center pb-1">{uploadStatus}</div>
        )}
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card className="space-y-2">
          <h2 className="text-sm font-semibold">Documents ({docs.length})</h2>
          <div className="space-y-1.5 max-h-[540px] overflow-y-auto">
            {docs.map((d) => (
              <div
                key={d.id}
                onClick={() => setSelectedDocId(d.id)}
                className={`rounded border px-3 py-2 cursor-pointer ${
                  d.id === selectedDocId
                    ? "border-[#3b82f6] bg-[#162032]"
                    : "border-[#232933] bg-[#0d1014] hover:border-[#343d4b]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium truncate">{d.title}</span>
                  <StatusBadge status={d.status} />
                </div>
                <div className="text-[11px] font-mono text-[#8b95a5] truncate mt-0.5">{d.filename}</div>
              </div>
            ))}
          </div>
        </Card>

        <Card className="lg:col-span-2 space-y-4">
          {!selectedDocId ? (
            <div className="text-xs text-[#8b95a5] py-12 text-center">
              Select a document to inspect metadata, versions, content preview, and hierarchical chunks.
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232933] pb-3">
                <div>
                  <h2 className="text-sm font-semibold">
                    {detailQ.data?.document?.title || "Loading..."}
                  </h2>
                  <div className="text-xs font-mono text-[#8b95a5]">
                    {detailQ.data?.document?.filename} · {detailQ.data?.versions?.length || 0} version(s)
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => reprocess.mutate(selectedDocId)}
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> Reprocess
                  </Button>
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={() => removeDoc.mutate(selectedDocId)}
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Delete
                  </Button>
                </div>
              </div>

              <div>
                <div className="text-[10px] uppercase text-[#8b95a5] mb-1">Content / Summary Preview</div>
                <pre className="max-h-56 overflow-y-auto rounded border border-[#232933] bg-[#0d1014] p-3 text-xs whitespace-pre-wrap">
                  {contentQ.data?.content || contentQ.data?.summary || "No preview available"}
                </pre>
              </div>

              <div>
                <div className="text-[10px] uppercase text-[#8b95a5] mb-1">
                  Indexed Hierarchical Chunks ({chunksQ.data?.length || 0})
                </div>
                <div className="max-h-64 overflow-y-auto space-y-2">
                  {(chunksQ.data || []).map((c: any) => (
                    <div key={c.id} className="rounded border border-[#232933] bg-[#0d1014] p-2.5 text-xs space-y-1">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-1.5">
                          <Badge tone="blue">{c.chunk_level}</Badge>
                          <span className="font-mono text-[11px] text-[#8b95a5]">
                            {(c.heading_path || []).join(" > ")}
                          </span>
                        </div>
                        <span className="font-mono text-[11px] text-[#6e7787]">{c.token_count} tok</span>
                      </div>
                      <div className="text-[#cbd5e1] line-clamp-3">{c.content}</div>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </Card>
      </div>
    </AppShell>
  );
}
