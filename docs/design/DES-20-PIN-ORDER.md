# DES-20 — Pinned-group ordering implementation

Implements REQ-20.

## Mechanism

- task.pinSeq (number, default 0). normalize backfills it. On
  load, if any pinned task lacks a sequence, all pinned tasks
  get sequences reproducing the pre-REQ-20 rendered order
  (pin rank, then priority weight, then list order).
- Pin toggle: pinning sets pinSeq = max(existing) + 1 (newest
  pin renders first); unpinning sets 0. Duplicating a pinned
  task gives the copy a fresh top sequence.
- Render comparator: after pinRank, a pinned-vs-pinned pair is
  ordered by pinSeq descending (list index breaks ties), ahead
  of the view/sort-mode keys.
- Drop handler: when both dragged and target tasks are pinned
  with the same pinRank, the group is taken in rendered order,
  the dragged item is moved to the target's slot, and sequences
  are rewritten n..1 along the new order. All other drops keep
  the existing list splice.

## Follow-through

- sw.js cache bumps todo-v3-12 -> todo-v3-13.
- Tests: smoke section 30.
