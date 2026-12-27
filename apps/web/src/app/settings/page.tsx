"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { Plus } from "lucide-react";
import { useAppContext } from "@/components/Providers";
import { SettingsShell } from "@/components/SettingsShell";
import { Badge, Button, Dialog, Empty, ErrorNote, Field, Input, Textarea } from "@/components/ui";
import { send } from "@/lib/api";
import { useUrlState } from "@/lib/url";

type Project = { id: string; name: string; description: string };

function ProjectForm({ project, onDone }: { project?: Project; onDone: (id?: string) => void }) {
  const { workspaceId, refreshAll } = useAppContext();
  const [name, setName] = useState(project?.name || "");
  const [description, setDescription] = useState(project?.description || "");
  const save = useMutation({
    mutationFn: () =>
      project
        ? send<Project>("PATCH", `/v1/projects/${project.id}`, { name, description })
        : send<Project>("POST", "/v1/projects", { name, description, workspace_id: workspaceId }),
    onSuccess: (p) => {
      refreshAll();
      onDone(p.id);
    },
  });
  return (
    <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <Field label="Name"><Input required autoFocus maxLength={255} value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="What is it?" hint="One or two sentences. Every agent reads this first.">
        <Textarea rows={3} maxLength={4000} value={description} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      <ErrorNote error={save.error} />
      <Button type="submit" disabled={!name.trim() || save.isPending}>{project ? "Save" : "Create project"}</Button>
    </form>
  );
}

function Remove({ project, onDone }: { project: Project; onDone: () => void }) {
  const { refreshAll } = useAppContext();
  const [typed, setTyped] = useState("");
  const remove = useMutation({
    mutationFn: () => send("DELETE", `/v1/projects/${project.id}`),
    onSuccess: () => {
      refreshAll();
      onDone();
    },
  });
  return (
    <div className="space-y-5">
      <p className="text-sm leading-relaxed text-muted">People and agents can no longer open this project, its records, files or tasks.</p>
      <Field label={`Type ${project.name} to confirm`}><Input value={typed} onChange={(e) => setTyped(e.target.value)} /></Field>
      <ErrorNote error={remove.error} />
      <Button variant="danger" disabled={typed !== project.name || remove.isPending} onClick={() => remove.mutate()}>Delete project</Button>
    </div>
  );
}

export default function ProjectsPage() {
  const { projects, projectId, setProjectId, canEdit, canManage, workspaces, workspaceId } = useAppContext();
  const [params, setUrl] = useUrlState();
  const [edit, setEdit] = useState<Project | null>(null);
  const [remove, setRemove] = useState<Project | null>(null);
  const router = useRouter();
  const workspace = workspaces.find((w) => w.id === workspaceId);
  return (
    <SettingsShell
      title="Projects"
      subtitle={`Each project keeps its own records, files and tasks.${workspace ? ` These belong to ${workspace.name}.` : ""}`}
      actions={canEdit ? <Button onClick={() => setUrl({ new: "1" })}><Plus className="h-4 w-4" /> New project</Button> : undefined}
    >
      {projects.length === 0 && <Empty title="No projects yet">Make one per product or piece of work.</Empty>}
      <ul className="space-y-2">
        {projects.map((p) => (
          <li key={p.id} className="tile flex flex-wrap items-start justify-between gap-4 p-5">
            <div className="min-w-0 flex-1 basis-64">
              <div className="flex items-center gap-2 text-[15px] font-semibold">{p.name}{p.id === projectId && <Badge tone="green">Open now</Badge>}</div>
              <p className="mt-1 text-sm leading-relaxed text-muted">{p.description || "No description yet. Agents read it first, so it is worth writing."}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {p.id !== projectId && <Button size="sm" variant="secondary" onClick={() => { setProjectId(p.id); router.push("/"); }}>Open</Button>}
              {canEdit && <Button size="sm" variant="secondary" onClick={() => setEdit(p)}>Edit</Button>}
              {canManage && <Button size="sm" variant="ghost" onClick={() => setRemove(p)}>Delete</Button>}
            </div>
          </li>
        ))}
      </ul>
      <Dialog open={params.get("new") === "1"} onClose={() => setUrl({ new: null }, true)} title="New project">
        <ProjectForm onDone={(id) => { if (id) setProjectId(id); router.push("/"); }} />
      </Dialog>
      <Dialog open={Boolean(edit)} onClose={() => setEdit(null)} title="Edit project">
        {edit && <ProjectForm project={edit} onDone={() => setEdit(null)} />}
      </Dialog>
      <Dialog open={Boolean(remove)} onClose={() => setRemove(null)} title={`Delete ${remove?.name || ""}`}>
        {remove && <Remove project={remove} onDone={() => setRemove(null)} />}
      </Dialog>
    </SettingsShell>
  );
}
