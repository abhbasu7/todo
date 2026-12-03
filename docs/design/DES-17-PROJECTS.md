# DES-17 — Projects implementation

Implements REQ-17 on branch V3.

## Data

- state.projects: [{id, name}]; load() defaults it to [] for old
  saves; the empty-state factory includes it.
- task.projectId: project id or null (Inbox); normalize backfills.
- state.projectScope: 'all' | 'inbox' | project id; persisted in
  state like the other UI choices.

## UI

- .proj-row above the add row: #projectSel + ＋ / ✎ / × buttons
  (rename/delete disabled unless a real project is selected).
  Options are rebuilt only when a signature of ids, names and
  open counts changes, so re-renders never disturb the control.
- render() filters by scope before the All/Active/Done filter.
- Rows show a "📁 name" tag in All scope only.
- Detail .fields gains a Project select (Inbox + projects).
- Create/rename use prompt, delete uses confirm — consistent
  with the import flow already in the app.

## Follow-through

- sw.js cache becomes todo-v3-1 (new line, new cache name).
- Tests: smoke section 22.
- Next phases on this branch: views, reminders, recurrence,
  labels — each its own REQ.
