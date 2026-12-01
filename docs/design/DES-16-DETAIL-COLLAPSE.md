# DES-16 — Detail collapse implementation

Implements REQ-16.

## Changes

- The detail template wraps the title h2 in .title-row (flex)
  with #detailToggle at its end; the glyph renders from
  state.detailCollapsed (⌄ collapsed, ⌃ open).
- render() toggles .meta-collapsed on #detailContent from the
  persisted flag before painting; CSS hides .fields and
  #notesInput under that class.
- The toggle flips the flag, saves, re-renders. Double-click
  title editing is untouched.

## Follow-through

- sw.js cache bumps todo-v2-25 -> todo-v2-26 (stacked on the
  REQ-15 build).
- Tests: smoke section 23.
