# DES-11 — Frozen, collapsible controls implementation

Implements REQ-11.

## Freeze

- .left becomes display:flex; flex-direction:column; overflow:hidden
  (it no longer scrolls as a whole).
- #taskList: flex:1; min-height:0; overflow-y:auto, with negative
  side/bottom margins (-1rem) cancelling the panel padding so the
  scroll area reaches the panel's right and bottom edges — the
  themed scrollbar (same rules/values as REQ-9) sits at the edge,
  content keeps its 1rem inset via padding on #taskList itself.
- The detail pane keeps its own .panel scrolling, unchanged.

## Collapse

- A .controls-toggle button (⌃ / ⌄) sits between the filter row and
  the list. .left.collapsed hides .search and .row2 (search, filter
  chips, sort) — the Add row and the toggle always remain.
- State: state.controlsCollapsed (boolean, rides save()/load());
  applyControls() runs at startup and on every toggle.

## Follow-through

- sw.js cache bumps todo-v2-18 -> todo-v2-19.
- Tests: smoke section 17.
