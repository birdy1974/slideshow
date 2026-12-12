/**
 * The pointer ↔ seconds maths of the collage's per-photo timing lane, kept out of
 * the component so it can be measured (`backend/tests/collage_lane_math.mjs` runs
 * it under node, and `backend/tests/test_collage_photo_window.py` compares the
 * answers with what the lane needs them to be).
 *
 * There are two reasons this file exists instead of six lines inside the
 * component. The first is the bug it was written for: a lane's outer box also
 * holds the photo name and the seconds column, so mapping the pointer through it
 * shifted every drag by the width of the name column and scaled it by the ratio of
 * the two widths — the block answered to a click ~230 px away from where the ruler
 * said it should be. The mapping has to be computed from the *track* the pointer is
 * actually over, and a pure function makes that a fact you can assert instead of a
 * habit. The second is that a drag needs the geometry captured when it began: a
 * `getBoundingClientRect()` read on every pointer move jitters when the row under
 * the cursor re-renders, and it goes to zero if a scroll re-parents the element
 * mid-drag.
 */

/** What the lane needs from the track under the pointer: a horizontal ruler, and
 *  nothing about it vertical. */
export interface LaneRect { left: number; width: number }

/** The clock the lane writes on — the *output* frame rate, because a time between two
 *  frames is not a choice but a surprise: the browser changes on the number and FFmpeg on
 *  the frame, so a lane that snapped to something else could show a boundary the MP4
 *  never draws. 30 is what the renderer assumes when the project says nothing
 *  (`frameRate` in `backend/app/renderer.py`), and the popup overrides it by passing its
 *  own `fps` to every function below. `quantise_seconds()` in `backend/app/collage.py` is
 *  the same rule on the render's side. */
export const LANE_FPS = 30
/** The narrowest window worth writing: below it the entrance has no room and the
 *  engine refuses the stop anyway (see `exit_start` in `backend/app/collage.py`). */
export const MIN_WINDOW = 0.12

export function snapSeconds (t: number, fps: number = LANE_FPS): number {
  if (!Number.isFinite(t)) return 0
  return Math.round(t * fps) / fps
}

/** A lane with no usable track (hidden popup, zero width, a row mid-mount) maps
 *  to the start of time rather than to a division by a missing number. A type
 *  predicate, so the callers below stay honest about `rect` without repeating the
 *  whole list of checks. */
function usable (rect: LaneRect | null | undefined, span: number): rect is LaneRect {
  return !!rect && Number.isFinite(rect.left) && Number.isFinite(rect.width) && rect.width > 8 && span > 0
}

/** Seconds at the pointer, measured across this track alone. */
export function secondsAt (rect: LaneRect | null | undefined, span: number, clientX: number): number {
  if (!usable(rect, span)) return 0
  return Math.max(0, Math.min(span, ((clientX - rect.left) / rect.width) * span))
}

/** How far the pointer travelled, in seconds of this track. Independent of
 *  `rect.left` on purpose: a row that scrolls sideways mid-drag must not jump. */
export function deltaSeconds (rect: LaneRect | null | undefined, span: number, fromX: number, toX: number): number {
  if (!usable(rect, span)) return 0
  return ((toX - fromX) / rect.width) * span
}

/** Dragging the middle of a block: the width is the person's, so only the whole
 *  window moves, and it never leaves the lane. */
export function moveWindow (
  rect: LaneRect | null | undefined, span: number, fromX: number, toX: number, at: number, until: number,
  fps: number = LANE_FPS,
): { at: number; until: number } {
  const width = Math.max(MIN_WINDOW, until - at)
  const from = snapSeconds(Math.max(0, Math.min(span - width, at + deltaSeconds(rect, span, fromX, toX))), fps)
  return { at: from, until: from + width }
}

/** Shift-click: pin the arrival where the pointer is. It cannot pass the stop, and
 *  it cannot eat the window the photo needs to be seen arriving. */
export function pinStart (
  rect: LaneRect | null | undefined, span: number, clientX: number, until: number, fps: number = LANE_FPS,
): number {
  const t = snapSeconds(secondsAt(rect, span, clientX), fps)
  return Math.max(0, Math.min(t, until - MIN_WINDOW))
}

/** Ctrl/⌘-click: pin the *departure* — the instant the photo is fully gone, which
 *  is where the exit's own fly ends, not where it starts. */
export function pinStop (
  rect: LaneRect | null | undefined, span: number, clientX: number, at: number, fps: number = LANE_FPS,
): number {
  const t = snapSeconds(secondsAt(rect, span, clientX), fps)
  return Math.min(span, Math.max(t, at + MIN_WINDOW))
}

/**
 * How a click changes the *selection*. Three verbs, one implementation, because the
 * lane's checkbox, its number cell, the photo strip's number and the preview's
 * picture all have to answer the same question the same way — a UI where one control
 * toggles and another replaces is a riddle. `single` means "this one only", and
 * clicking the photo that is already the only one selected lets it go again; `toggle`
 * is the checkbox and Ctrl/⌘; `range` is Shift, measured from the last thing clicked.
 *
 * It lives here rather than in each component for the same reason the drag maths
 * does: `backend/tests/collage_lane_math.mjs` can run it, so the modifier rules are
 * a fact a test holds rather than a habit four call sites drift apart from. The
 * module imports nothing on purpose, which is what makes it measurable under node.
 */
export type SelectionMode = 'single' | 'toggle' | 'range'

export function nextSelection (current: number[], index: number, mode: SelectionMode, count: number): number[] {
  const n = Math.max(0, Math.floor(Number(count) || 0))
  const list = (current || []).filter(i => Number.isInteger(i) && i >= 0 && i < n)
  if (!Number.isInteger(index) || index < 0 || index >= n) return list
  if (mode === 'single') return list.length === 1 && list[0] === index ? [] : [index]
  if (mode === 'toggle') return list.includes(index) ? list.filter(i => i !== index) : [...list, index].sort((a, b) => a - b)
  const anchor = list.length ? list[list.length - 1] : index
  const lo = Math.min(anchor, index)
  const hi = Math.max(anchor, index)
  const next = [...list]
  for (let i = lo; i <= hi; i++) if (!next.includes(i)) next.push(i)
  return next.sort((a, b) => a - b)
}

/**
 * Every photo of the selection moved by the *same* shift as the one being dragged: a
 * group is set against the ruler together, and each photo keeps its own width. The
 * delta is taken from the dragged row *after* its own clamp, so pushing a group
 * against the start of the lane stops the group — it does not let the other rows slide
 * into negative time while the anchor stands still.
 */
export function groupShift (
  rect: LaneRect | null | undefined, span: number, fromX: number, toX: number,
  anchor: { at: number; until: number }, others: { at: number; until: number }[], fps: number = LANE_FPS,
): { at: number; until: number }[] {
  const moved = moveWindow(rect, span, fromX, toX, anchor.at, anchor.until, fps)
  const delta = moved.at - anchor.at
  return (others || []).map(o => {
    const width = Math.max(MIN_WINDOW, o.until - o.at)
    const from = snapSeconds(Math.max(0, Math.min(span - width, o.at + delta)), fps)
    return { at: from, until: from + width }
  })
}

/**
 * One photo's window as the timing bar draws it: four instants, in order.
 *
 * `start` is the arrival, `land` the instant the entrance is over, `leave` where the
 * departure begins and `gone` where it ends. The engine already knows all four
 * (`photo_window()` in `backend/app/collage.py`, `photoEdges()` in `collageCore.ts`);
 * this is the shape the bar drags.
 */
export interface LaneWindow { start: number; land: number; leave: number; gone: number }

/** Which boundary a pointer is holding. Named for what the person sees, not for the
 *  field: `start` writes `at`, `land` writes `land`, `leave` writes `leave`, `gone`
 *  writes `until`. */
export type LaneEdge = 'start' | 'land' | 'leave' | 'gone'

/** The gap a dragged boundary must leave its neighbour: the entrance floor on the left
 *  pair, the fly floor on the right pair (0 when the photo leaves on a cut, because a cut
 *  has no span to protect). */
export function edgeGap (edge: LaneEdge, minGap = MIN_WINDOW): number {
  return Math.max(0, Number(minGap) || 0)
}

/** One boundary dragged, with the other three held where they are. Every boundary is
 *  clamped between its neighbours — a window dragged shut stops at the floor rather than
 *  crossing over, because a `land` before its `at` or a `leave` after the `until` is not a
 *  timing and both gates drop it, which would make the handle snap back for no reason the
 *  person can see. */
export function dragBoundary (
  rect: LaneRect | null | undefined, span: number, fromX: number, toX: number,
  win: LaneWindow, edge: LaneEdge, fps: number = LANE_FPS, gap = MIN_WINDOW,
): LaneWindow {
  const g = Math.max(0, Number(gap) || 0)
  const next = { ...win }
  const moved = snapSeconds(win[edge] + deltaSeconds(rect, span, fromX, toX), fps)
  if (edge === 'start') next.start = Math.max(0, Math.min(moved, win.land - g))
  else if (edge === 'land') next.land = Math.min(span, Math.max(moved, win.start + g))
  else if (edge === 'leave') next.leave = Math.min(win.gone - g, Math.max(moved, win.land))
  else next.gone = Math.min(span, Math.max(moved, win.leave + g))
  return next
}

/** The body of a bar dragged: the whole window slides, every span inside it kept, because
 *  that is what "move this photo later" means and not "retime its entrance". */
export function slideWindow (
  rect: LaneRect | null | undefined, span: number, fromX: number, toX: number,
  win: LaneWindow, fps: number = LANE_FPS,
): LaneWindow {
  const width = Math.max(0, win.gone - win.start)
  const from = snapSeconds(Math.max(0, Math.min(span - width, win.start + deltaSeconds(rect, span, fromX, toX))), fps)
  const delta = from - win.start
  return { start: from, land: win.land + delta, leave: win.leave + delta, gone: win.gone + delta }
}

/** Every selected row shifted by the same amount as the one being held, each keeping its
 *  own four spans — the group version of `slideWindow`, and the reason a bar can be dragged
 *  on a five-photo collage without retiming four of them by hand. */
export function slideGroup (
  rect: LaneRect | null | undefined, span: number, fromX: number, toX: number,
  anchor: LaneWindow, others: LaneWindow[], fps: number = LANE_FPS,
): LaneWindow[] {
  const moved = slideWindow(rect, span, fromX, toX, anchor, fps)
  const delta = moved.start - anchor.start
  return (others || []).map(win => {
    const width = Math.max(0, win.gone - win.start)
    const from = snapSeconds(Math.max(0, Math.min(span - width, win.start + delta)), fps)
    const shift = from - win.start
    return { start: from, land: win.land + shift, leave: win.leave + shift, gone: win.gone + shift }
  })
}

/** Click-to-pin at the pointer, the four-boundary version of `pinStart`/`pinStop`: a click
 *  on a boundary line puts that boundary there and pushes nothing else past it. */
export function pinBoundary (
  rect: LaneRect | null | undefined, span: number, clientX: number,
  win: LaneWindow, edge: LaneEdge, fps: number = LANE_FPS, gap = MIN_WINDOW,
): LaneWindow {
  const g = Math.max(0, Number(gap) || 0)
  const t = snapSeconds(secondsAt(rect, span, clientX), fps)
  if (edge === 'start') return { ...win, start: Math.max(0, Math.min(t, win.land - g)) }
  if (edge === 'land') return { ...win, land: Math.min(span, Math.max(t, win.start + g)) }
  if (edge === 'leave') return { ...win, leave: Math.min(win.gone - g, Math.max(t, win.land)) }
  return { ...win, gone: Math.min(span, Math.max(t, win.leave + g)) }
}

/** One edge, dragged: the same clamp as the pin, from a delta instead of a
 *  position, because grabbing an edge you cannot see the far end of. */
export function dragEdge (
  rect: LaneRect | null | undefined, span: number, fromX: number, toX: number, at: number, until: number,
  edge: 'start' | 'end', fps: number = LANE_FPS,
): number {
  const delta = deltaSeconds(rect, span, fromX, toX)
  if (edge === 'start') return Math.max(0, Math.min(snapSeconds(at + delta, fps), until - MIN_WINDOW))
  return Math.min(span, Math.max(snapSeconds(until + delta, fps), at + MIN_WINDOW))
}
/**
 * One write-ahead slot, for a popup that patches a spec it was *handed*.
 *
 * React does not re-render in the middle of an event handler, so a burst of
 * writes — a group edit that visits every selected photo, a lane drag that
 * writes the entrance and then the exit, a slider that patches on each move —
 * would otherwise compute every one of those patches from the same snapshot. The
 * parent applies them in order, each carrying a whole `photos` array, so the last
 * write wins and every earlier one is silently reverted: "apply to the selection"
 * ends up applying to one photo. A popup that keeps its writes in this slot
 * instead lets the next write build on the previous one, and drops the slot as
 * soon as the item carries what was written (a new `source` identity), which is
 * also what keeps an untouched slide from being rewritten at all.
 */
/**
 * May this photo's field be written by the edit in progress?
 *
 * A lock is a *group* thing: it keeps `Shuffle`, `Copy to all`, the checked rows and the
 * look-across copy from touching a photo the person asked to have left alone. It was implemented as
 * an inline `!photoLocked(...)` inside the writer, which meant the button that operates the lock was
 * itself refused by the lock — a locked photo could never be unlocked again. Two exemptions, both of
 * which the feature needs to make any sense:
 *
 * * **the `locked` key itself** — the way out always works;
 * * **a write with one target** — when the photo is the only target, the panel is editing the photo
 *   the person is standing on, and refusing that left a locked photo with no editable field at all.
 */
export function fieldEditable (opts: { locked: boolean, group: boolean, key: string }): boolean {
  if (opts.key === 'locked') return true
  return !opts.group || !opts.locked
}

/**
 * The `arrived` values that give every photo the same number of arrival seconds.
 *
 *  The new interface sets the arrival by writing each photo's own `land` rather than by a speed
 *  multiplier, because `entranceLength()` — in both engines — lets an authored `land` outrank that
 *  multiplier. Kept as arithmetic on starts, so the numbers can be answered by the lane driver and
 *  asserted against the render's own reading, and so a caller that has already decided *which*
 *  photos may be written (the shared `fieldEditable()` rule) owns that decision alone.
 *
 *  `seconds` is measured from each photo's own start, which is what makes a pile of staggered
 *  arrivals arrive *equally long* rather than at one shared instant.
 */
export function authorArrivals (opts: { starts: number[], seconds: number, min: number, max?: number }): number[] {
  const ceiling = opts.max ?? 20
  // A cleared or unparseable field is not "no arrival"; it is the shortest one that still runs.
  const want = Number.isFinite(opts.seconds) ? opts.seconds : opts.min
  return opts.starts.map(start => {
    const from = Number.isFinite(start) ? Math.max(0, start) : 0
    return Math.round(Math.min(from + ceiling, Math.max(from + opts.min, from + want)) * 1000) / 1000
  })
}

/** How a pile-wide control names the photo it just measured. `authorArrivals()` writes every editable
 *  photo, and the row reads one of them back — the first it is allowed to move. Naming it is the
 *  difference between a note that is true and one that quietly describes a locked photo. */
export function arrivalLabel (index: number): string {
  return index <= 0 ? 'the first photo lands' : `photo ${index + 1} lands`
}

export interface BurstSlot<T> { source: unknown; spec: T }

/** The spec to edit right now, and the slot to keep for the next write. */
export function beginWrite<T> (
  slot: BurstSlot<T> | null, source: unknown, spec: T,
): { slot: BurstSlot<T>; spec: T } {
  if (slot && slot.source === source) return { slot, spec: slot.spec }
  return { slot: { source, spec }, spec }
}

/** Fold one write in, so the next write in the same burst builds on it. */
export function recordWrite<T> (
  slot: BurstSlot<T>, source: unknown, spec: T,
): { slot: BurstSlot<T>; spec: T } {
  return { slot: { source, spec }, spec }
}
