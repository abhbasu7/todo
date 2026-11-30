# REQ-14 — Swipe right to go back (mobile)

Requested by Abhi 2026-11-29, direction confirmed with him: the
list is to the left, so a rightward swipe on the detail (subtask)
view goes back to it — the iOS convention.

## Requirement

- On mobile, inside a task's detail view, dragging right moves the
  pane with the finger; releasing past ~70px completes the trip
  back to the list; releasing short of it snaps the pane back.
- Vertical scrolling of the detail view is unaffected (the gesture
  only claims clearly-horizontal drags).
- Touches that start in text fields (notes, inputs, selects) never
  start the gesture — editing text wins.
- The Back button stays.

## Acceptance

- Handlers present with the 70px threshold and show-detail removal;
  smoke checks section 21. Feel (threshold, snap timing) is tuned
  on the preview with Abhi.
