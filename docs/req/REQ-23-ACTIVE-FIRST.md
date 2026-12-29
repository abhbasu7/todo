# REQ-23 — Active tasks always above completed

Requested by Abhi 2026-12-28: in the All view, active tasks
should bubble to the top and completed tasks sit struck out
below them. Under REQ-10's ranking, a pinned task that was
later completed kept rank above unpinned active tasks, so
struck out items could appear inside the active part of the
list.

## Requirement

- Every active task renders above every completed task, in
  every list view and sort mode.
- Pinning still orders tasks within the active group and
  within the completed group; a pin never lifts a completed
  task above an active one.

## Acceptance

- Smoke checks section 32; judged by Abhi on the preview
  before merge.

## Addition (Abhi, 2026-12-28) — newest completion first

- Within the completed subset, the most recently completed
  task sits on top.
- Tasks completed before this change carry no completion
  timestamp; they keep the current sort order among
  themselves, below any task completed afterwards.
