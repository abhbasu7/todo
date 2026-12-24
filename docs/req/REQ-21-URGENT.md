# REQ-21 — Urgent highlight

Requested by Abhi 2026-12-24: a way to make a task jump out of the
list as urgent. Built first on the preview slot the same day; Abhi
then ordered it pushed to production.

## Requirement

- Every task row carries a red "!" button immediately to the left
  of the pin (📌) button.
- Clicking it marks the task urgent: its title renders bold, red,
  and bigger (1.35x), and the button flips to a filled-red active
  state.
- Clicking it again clears the highlight.
- The flag persists per task in the saved state and survives
  reloads.

## Acceptance

- Smoke checks section 31; look and feel judged by Abhi on the
  preview (approved there 2026-12-24, then ordered to prod).
