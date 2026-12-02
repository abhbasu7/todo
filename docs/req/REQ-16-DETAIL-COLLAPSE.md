# REQ-16 — Collapse date / priority / notes in the detail view

Requested by Abhi 2026-12-01: in the subtask (detail) view, put
an expand/collapse arrow at the end of the task-name line — the
double-click-to-edit title — toggling the fields below it, to
give the subtask list more room on the phone. Scope confirmed by
Abhi: hide date + priority + notes (subtask add box and list
stay).

## Requirement

- A ⌃/⌄ arrow button sits at the end of the title line.
- Collapsed: the fields row (due date, priority) and the notes
  box hide; title, hint, progress, subtask add/list and the
  action bar remain.
- The choice persists across tasks and sessions
  (state.detailCollapsed), same pattern as the list-pane
  collapse (REQ-11).

## Acceptance

- Toggle, hiding rules and persistence pinned by smoke checks
  (section 23).
