# Refinement security review

Reviewed locally on 2026-12-26. This is an application review and regression run, not an
independent penetration test or a guarantee of safety.

## Checks

- New record, brief, source and review routes authorize workspace and project access before
  returning content. Short-id resolution remains workspace-bound, with project checks afterward.
- Read-only keys cannot write; project-bound keys cannot reach another project. Viewers can
  read without approval or task-write controls. Anonymous and revoked credentials are refused.
- Bulk review requires a person with write permission or an admin key; each id is authorized
  independently. A denied id is reported without stopping the other changes.
- Flagging approved knowledge preserves its trust history. Ordinary writers cannot then reject,
  retract or supersede it. Agent corrections of pending knowledge remain pending.
- Independent file facts/decisions use the same mutation service and reviewer checks. Review
  counts do not imply that the underlying statements have been verified.
- Rich text renders React text nodes and restricted HTTP links, without raw HTML. Task refs
  validate HTTP link schemes. Retrieved records are evidence, not executable instructions.
- Tests cover tenant isolation, document/source access, OAuth project binding and revocation,
  password/token behavior and the new library paths. Browser checks additionally exercised a
  viewer in a disposable local workspace.

## Operational and residual risks

Migration 0003 marks a built-in text-match function LEAKPROOF so the planner can use indexed
FTS through RLS. This changes planner trust database-wide, needs superuser review, and is not
undone by downgrade. See [deployment.md](deployment.md). RLS is defense against missing
filters, not SQL injection: the runtime role can set its own bypass session variable.

The console keeps its bearer token in localStorage; an XSS bug could expose it. Existing
security headers and escaped text help, but do not replace a broader XSS review. There is
no password-reset/email-verification flow, refresh-token flow or per-account usage quota.
Agent-supplied names and evidence are assertions, not verified identities. Conflict detection
and graph extraction are heuristics and must not authorize actions. The graph now requires
current supporting evidence and withholds explicitly denied links, but the grammar is
conservative and does not resolve arbitrary paraphrases or prove a source statement true.

The graph continuation adds checks for cross-workspace/project access, retired record and file
sources, independent support, explicit denials, invented model links and bounded graph views.
Legacy repair is an operator-only script; it is not exposed as a read or write API shortcut.
Source links are local ids built into Knowledge URLs; excerpts are rendered as React text.

Local release rehearsal on 2026-12-27 also checked actual API/MCP/worker/console integration
under production settings, a limited runtime role, closed registration, key revocation, denied
read-only writes and trusted-knowledge changes, and isolated-database interruption recovery.
Health now returns 503 on dependency failure. Fresh-install migration and backup/restore checks
passed. See [LOCAL_DEPLOYMENT_VALIDATION.md](LOCAL_DEPLOYMENT_VALIDATION.md) for the boundary.

No external attack against the live service was run, no live records or approvals changed,
and no infrastructure settings changed. Real model/provider behavior, Docker and production
load/security still need deployment-specific validation. npm audit is only a dependency check,
not a security assessment of this application.
