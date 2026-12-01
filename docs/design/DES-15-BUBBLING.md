# DES-15 — Bubbling implementation

Implements REQ-15.

## Tasks

One-line change: the Manual branch of sortKey returns the
priority weight (w[a.priority]-w[b.priority]) instead of 0, so the
existing (pinRank, sortKey) sort bubbles high priority inside
every group. Due / Priority / Newest modes untouched.

## Subtasks

- Data: subtask.priority, default 'med' (normalize backfills;
  the add-subtask path sets it explicitly). Carries through
  duplicate and export/import like other fields.
- Row: a .prio dot (same styling as task rows) before the title.
  Click cycles high -> med -> low, save + render. stopPropagation
  so it never triggers row editing.
- Order: stable sort by (done, priority weight) — done remains
  the primary key from REQ-12; section 18's pin updated to match.

## Follow-through

- sw.js cache bumps todo-v2-24 -> todo-v2-25.
- Tests: smoke section 22 (new), section 18 (updated).
