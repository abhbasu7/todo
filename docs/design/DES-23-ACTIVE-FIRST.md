# DES-23 — Active-first ordering

## Change

One line in the render comparator in index.html. The rank
function becomes:

    const pinRank=t=>t.done?(t.pinned?2:3):(t.pinned?0:1);

Group order is now: pinned active (0), active (1), pinned
completed (2), completed (3). The existing sort key (due,
priority, newest, manual priority) still applies inside
each group, unchanged.

## Notes

- Supersedes the cross-group half of REQ-10's ranking; the
  within-group pin behavior is unchanged.
- REQ-20 (PR #11, pinned order within the pinned group) is
  unaffected in spirit: its pinSeq ordering applies inside
  the pinned active group and inside the pinned completed
  group separately when it merges.
- Cache bumped to todo-v3-15.
