# REQ-15 — High-priority bubbling

Requested by Abhi 2026-12-01 — explicitly over Moose's advice
(major apps keep priority as flag + explicit sort; auto-bubbling
fights manual order and invites priority inflation). His call;
recorded here so the trade-off is on the record.

## Requirement

- Tasks: in Manual sort mode, high priority floats above med and
  low inside each existing group (pinned-active, pinned-done,
  active, done). Other sort modes unchanged (Priority mode already
  did this globally). Same-priority tasks keep their relative
  manual order (stable sort), so drag still works inside a tier —
  a dragged high task will not stay below a med one.
- Subtasks gain a priority (they had none): shown as the same
  colored dot as task rows; tapping the dot cycles
  high -> med -> low. Among open subtasks, high bubbles first;
  completed subtasks stay below all open ones (REQ-12 order kept
  as the primary key).

## Acceptance

- Defaults backfilled by normalize (med); new subtasks start med;
  ordering and the cycle pinned by smoke checks (section 22).
