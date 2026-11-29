# DES-13 — Header tidy implementation

Implements REQ-13.

## Clear completed

- Button element and its click wiring are removed outright (not
  just hidden), so nothing references a missing element. The
  done-filter view still shows completed tasks; nothing else
  changes. Archive will be a new feature (REQ of its own) — it
  should move done tasks out of the list without deleting them,
  unlike Clear completed which deleted after a confirm.

## One line

- header and header .actions: flex-wrap: nowrap; the title gets
  white-space: nowrap and the actions group flex: none.
- Inside the 43.75em media query: header padding .75rem, title
  1.25rem, buttons .375rem/.625rem padding at .8125rem — the row
  (title + three buttons) fits a 360px phone with room to spare.

## Follow-through

- sw.js cache bumps todo-v2-21 -> todo-v2-22.
- Tests: smoke section 19.
