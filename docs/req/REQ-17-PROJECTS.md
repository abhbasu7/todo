# REQ-17 — Projects (V3, Phase 1)

Requested by Abhi 2026-12-02: evolve the app toward Todoist.
Phase 1 of the V3 roadmap is projects — the foundation the
views, reminders, recurrence and labels phases hang off.
Branch: V3, off main (todo-v2-24). PR #7 (REQ-15/16) is NOT in
this line, per Abhi's do-not-promote instruction.

## Requirement

- Tasks belong to a project; no project = Inbox.
- A project switcher at the top of the list pane: All projects /
  Inbox / each project, with open-task counts. The All / Active /
  Done filter applies inside the selected scope.
- Create (＋), rename (✎), delete (×) projects from the switcher
  row. Deleting a project moves its tasks to Inbox — never
  deletes tasks.
- New tasks are created in the currently selected project
  (Inbox when scope is All).
- The detail pane gains a Project field to move a task.
- In All-projects scope, a task row shows its project tag.
- The switcher row collapses with the other list controls
  (REQ-11 toggle).

## Acceptance

- Data backfilled by normalize (projectId null = Inbox); projects
  ride through export/import in state. Smoke checks section 22.
