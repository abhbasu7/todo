# DES-10 — Pin implementation

Implements REQ-10.

## Data

- task.pinned (boolean). normalize() adds t.pinned=!!t.pinned, so
  existing data and imports gain the field with a false default.

## Ordering

Render computes pinRank: pinned & active = 0, pinned & done = 1,
unpinned = 2. The visible list is sorted by (pinRank, sortKey) where
sortKey is the existing sort mode's key (due / priority / newest;
0 in manual mode). Array.prototype.sort is stable, so manual drag
order is preserved inside each group, and drag reorder (which works
on state.tasks by id) is unaffected.

## UI

- Row button: <button class="icon-btn pin">📌</button> before Edit.
  Off state: opacity .35 + grayscale, so the row stays quiet; on
  state (.on): full opacity and color. Hover always shows it fully
  (desktop affordance); on touch it remains faintly visible and
  tappable at the standard 2rem target.
- Click toggles t.pinned, save(), render(). stopPropagation keeps
  the row-select handler out of it.

## Follow-through

- sw.js cache bumps todo-v2-17 -> todo-v2-18 (commit 1 of the
  package; the REQ-11 commit bumps again to todo-v2-19).
- Tests: smoke section 16.
