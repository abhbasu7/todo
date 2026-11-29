# REQ-12 — Completion settle animation

Requested by Abhi 2026-11-29: when a task or subtask is marked
complete it should slide smoothly down ("float down"); incomplete
items bubble up.

## Requirement

- Ordering: completed items live below incomplete ones. Tasks:
  pinned-active, pinned-done, active, done (extends REQ-10's ranks
  to unpinned tasks). Subtasks: open first, done below, each group
  keeping its manual order.
- Motion: on a completion toggle (either direction), rows glide to
  their new positions (~0.38s ease) instead of jumping. An item
  that leaves the current view (e.g. completing in the Active view)
  shrinks and fades out in place rather than vanishing.
- Only completion toggles animate — filtering, searching and other
  re-renders stay instant.
- prefers-reduced-motion: no animation.

## Acceptance

- Ranks and subtask ordering pinned by smoke checks (section 18);
  FLIP machinery present with the reduced-motion guard.
