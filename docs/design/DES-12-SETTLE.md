# DES-12 — Completion settle implementation

Implements REQ-12.

## Ordering

- Tasks: pinRank becomes pinned?(done?1:0):(done?3:2).
- Subtasks render from a stable-sorted copy: open (0) before done
  (1). State order is untouched, so drag reorder (by id) still
  works; the sort is display-only.

## Animation (FLIP)

- Rows carry data-id. Checkbox handlers (task + subtask) set
  animateFlip=true before render(); render captures each list's
  current positions (captureRects) before rebuilding, then
  flipSettle() inverts: each surviving row starts translated by
  (old top - new top) and transitions to 0 over .38s with a soft
  cubic-bezier.
- Rows that left the view get a "ghost": a clone inserted at the
  old index, animated to height 0 + opacity 0, removed after the
  transition. Ghosts ignore pointer events.
- The flag is consumed by the render that uses it; all other
  renders are instant. matchMedia('(prefers-reduced-motion:
  reduce)') short-circuits flipSettle.

## Follow-through

- sw.js cache bumps todo-v2-20 -> todo-v2-21.
- Tests: smoke section 18.
