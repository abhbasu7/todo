# REQ-19 — Prominent back bar on small screens

Requested by Abhi 2026-12-03: in the phone / small-screen detail
view, the "Back to tasks" control should be more prominent, sit
above the task name, and its arrow should not be skinny.

## Requirement

- On small screens (the max-width:43.75em layout), the back control
  is a full-width bar at the top of the detail pane, above the task
  title: panel background, hairline border, bold 1.0625rem label,
  at least 2.75rem tall — an obvious tap target, not a text link.
- The arrow is a drawn SVG arrow with a thick (3.2) round-capped
  stroke, replacing the thin "←" text glyph.
- Desktop is unchanged: the control stays hidden there (the list
  is always visible), and the swipe-right-to-go-back gesture
  (REQ-14) is untouched.

## Acceptance

- Smoke checks section 29; look and feel judged by Abhi on the
  preview.
