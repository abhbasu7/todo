# REQ-20 — Ordering inside the pinned group

Requested by Abhi 2026-12-09: pinned items could not be reordered
among themselves. By default the pinned group is ordered however
the items were pinned; dragging within the group must let him set
the order (e.g. pinned item A to the top, or second).

## Requirement

- Every pinned task carries a pin sequence (pinSeq). Pinning
  assigns the next sequence, so by default the most recently
  pinned task sits at the top of the pinned group; unpinning
  clears it.
- Inside the pinned group (open pins, and done pins separately),
  rendering follows pinSeq — in every view and sort mode. The
  REQ-15 priority bubbling no longer reorders pinned items.
- Dragging a pinned task onto another pinned task in the same
  group rewrites the group's sequences to the dragged order.
- Tasks pinned before this feature keep their current visual
  order (legacy order is converted to sequences on load).
- Unpinned ordering is unchanged, including priority bubbling.

## Acceptance

- Smoke checks section 30; behavior judged by Abhi on the preview.
