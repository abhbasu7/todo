# DES-19 — Back bar implementation

Implements REQ-19. The button already sat above #detailContent in
the markup; only its presentation changes.

## Mechanism

- #backBtn content: an inline SVG left arrow (shaft + head,
  stroke-width 3.2, round caps/joins, currentColor) followed by
  the "Back to tasks" label. A drawn arrow keeps its weight in
  every font, unlike the ← glyph.
- Base .back rule unchanged (hidden on desktop). Inside the
  max-width:43.75em media block, .back becomes a flex bar:
  width 100%, min-height 2.75rem, padding .625rem .875rem,
  font-size 1.0625rem, font-weight 700, background var(--panel)
  (contrasts with the detail pane's var(--panel2)), 1px
  var(--border), radius .625rem, margin-bottom 1rem.

## Follow-through

- sw.js cache bumps todo-v3-10 -> todo-v3-11.
- Tests: smoke section 29.
- Branch feat/back-bar is stacked on fix/pin-color (PR #9) and
  merges after it.
