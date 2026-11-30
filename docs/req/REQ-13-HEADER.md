# REQ-13 — Header tidy: one line, no Clear completed

Requested by Abhi 2026-11-29.

## Requirement

- Remove the Clear completed button for now. It returns later as
  "Archive done" (a different behavior — archiving, not deleting —
  to be specced when built).
- The header buttons (theme, Export, Import) sit on one line with
  the title, on phone and desktop alike — no wrapping to a second
  row.

## Acceptance

- No clearDoneBtn in markup or wiring; header and its action group
  are nowrap, with compact padding/type on small screens so the
  single line fits; smoke checks section 19.
