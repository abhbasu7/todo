# REQ-11 — Frozen, collapsible list controls

Requested by Abhi 2026-11-28 (mobile screenshot): the add / search /
filter block at the top of the list scrolls away with the tasks.

## Requirement

- Freeze the controls: only the task list scrolls; the add row,
  search, filters and sort stay put. (His ask was mobile; the fix is
  structural and applies on desktop too — same benefit there.)
- Collapsible: a slim chevron toggle under the filter row hides the
  search + filters + sort, giving the space back to tasks. The Add
  row always stays — adding is the primary action. The collapsed
  state is remembered per device.

## Acceptance

- List panel itself no longer scrolls; #taskList is the scroll area
  (with the themed scrollbar, at the panel edge).
- Toggle flips state, persists, chevron reflects it; smoke checks
  section 17.

## Amendment (2026-11-29, Abhi)

Freeze reverted — the panel scrolls as one block again, as before
REQ-11. The collapsible part stays, and widens: the toggle now
hides the whole top section (Add row, search, filters, sort), not
just search/filters. The requirement title is now simply
"Collapsible list controls."
