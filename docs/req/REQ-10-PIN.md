# REQ-10 — Pin tasks to the top

Requested by Abhi 2026-11-28. First of three in his sequence:
pin -> Reminders section -> Projects section.

## Requirement

- Some tasks are daily and never end; they should stay visible at
  the top of the list every day.
- Every task row gets a pin icon (📌). Tapping it pins the task;
  tapping again unpins.
- Pinned tasks render above unpinned ones. Within the pinned group:
  active pinned first, completed pinned below them, then everything
  else. Each group keeps its existing order (manual drag order, or
  the active sort mode applied inside the group).
- The flag persists with the task data (and through export/import).

## Acceptance

- Pin button on every row, visually distinct on/off states, toggle
  saves immediately; pinned-first ordering in all filter views and
  sort modes; smoke checks section 16.
