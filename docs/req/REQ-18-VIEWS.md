# REQ-18 — Views: Today and Upcoming (V3, Phase 2)

Requested by Abhi 2026-12-02 as part of the Todoist-ward
roadmap (multiple views). Builds on V3 after main was merged
into it (PR #7 features + Projects together).

## Requirement

- A View selector beside Sort: List / Today / Upcoming,
  persisted across sessions (state.viewMode).
- List: today's behavior — project scope + All/Active/Done
  chips + sort.
- Today: active tasks due today or overdue, in the selected
  project scope, ordered by due date then priority. Chips hide
  (done tasks never appear here).
- Upcoming: active tasks due tomorrow through the next 7 days,
  grouped under date headers, same ordering and scope.
- Empty states say so plainly ("Nothing due today.").

## Acceptance

- Selector, windows, grouping and persistence pinned by smoke
  checks (section 27). Feel is judged on the preview.
