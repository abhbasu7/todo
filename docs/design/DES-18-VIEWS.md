# DES-18 — Views implementation

Implements REQ-18 on branch V3.

## Mechanism

- #viewSel (static options) in the filter row; state.viewMode
  persists; render() mirrors it into the select and onto
  .left[data-vm], which hides the All/Active/Done chips outside
  List view.
- The visibility filter gains inWindow(t): List delegates to the
  existing chip filter; Today = active && due && due <= today;
  Upcoming = active && due in (today, today+7].
- Sorting outside List: due asc, then priority weight; pin rank
  still applies first.
- Upcoming inserts a .group-head element whenever the due date
  changes during the row loop (label: weekday, month, day).
- Project scope composes with every view.

## Follow-through

- sw.js cache bumps todo-v3-2 -> todo-v3-3.
- Tests: smoke section 27.
- Known inherited wart: todayStr() is UTC-based (backlog B02);
  the windows use it consistently, so Today can roll over a few
  hours early/late near midnight — B02 stays its own fix.
