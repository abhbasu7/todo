# DES-21 — Urgent highlight implementation

Implements REQ-21. Ported exactly from the preview-slot build of
2026-12-24; the resulting index.html is byte-identical to the file
the preview served.

## Mechanism

- State: `task.urgent` (boolean). `normalize` backfills
  `t.urgent=!!t.urgent`, so the flag rides through the existing
  save/load and export/import paths with no migration.
- Row markup: an `icon-btn urgent-btn` button with "!" sits
  immediately before the pin button; it carries the `on` class
  when the task is urgent, and its title flips between "Mark
  urgent" and "Remove urgent highlight".
- Handler: click stops propagation (so it does not open the
  detail pane), toggles `t.urgent`, then `save(); render();`.
- CSS: the button is red (#dc2626), weight 800, opacity .45 at
  rest, full opacity on hover; `.urgent-btn.on` fills red with
  white text. `.task.urgent .title` is #dc2626, weight 800,
  font-size 1.35em. The row element gains the `urgent` class in
  the render className.

## Follow-through

- sw.js cache bumps todo-v3-13 -> todo-v3-14.
- Tests: smoke section 31.
