# DES-14 — Swipe-back implementation

Implements REQ-14. Wiring lives next to the Back button handler.

## Mechanism

- Touch handlers on #detailPanel, active only while
  body.show-detail is set (the mobile detail state).
- touchstart records the point, unless the touch began inside an
  input / textarea / select.
- touchmove decides intent: horizontal wins when dx > 12px and
  |dx| > 1.5 x |dy|; a vertical-dominant move cancels the gesture
  so scrolling is untouched. Once claimed, the move is
  preventDefaulted and the panel gets transform: translateX(dx)
  (clamped at 0 — no leftward drag).
- touchend / touchcancel: past 70px, the panel transitions to
  translateX(100%) and show-detail is removed as it lands; short
  of that, the transform clears and the pane snaps back (.25s).

## Follow-through

- sw.js cache bumps todo-v2-23 -> todo-v2-24.
- Tests: smoke section 21.
