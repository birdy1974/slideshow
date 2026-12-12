// Four boundaries a photo, one row each: appears → arrived → leaves → gone.
//
// This is the timing bar of the second collage editor. The lane it grows out of
// (`CollageTimingLanes.tsx`) could only pin a photo's first and last instant, which left
// two things unsayable: how long the entrance should take once the photo is on screen,
// and where a departure begins once its length is set. Both engines already answer all
// four (`photo_window()` in `backend/app/collage.py`, `photoEdges()` in
// `collageCore.ts`) — the render clips each overlay to exactly these numbers — so the bar
// is drawn from them rather than from anything it remembers, and a row can only ever show
// what the MP4 will do.
//
// There is deliberately no colour key under these rows: the popup's settings column is the
// scarce space, and the four words above the ruler (appears · arrived · leaves · gone) name the
// only parts of a row a person is asked to touch. What the hatching and the amber tail mean is
// in each element's own `title`.
//
// The one rule that makes this safe to put next to a working editor: a row nobody touches
// writes nothing. The first drag *freezes* that photo — all four boundaries are written as
// absolute seconds, because a bar whose left edge is authored but whose arrival still
// comes from the pile's running total would move on its own the moment a neighbour's bar
// was dragged. Double-click hands the whole window back to the schedule and the cascade
// owns the photo again.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { MotionClock } from './textMotionScene'
import type { CollageSpec } from './collageCore'
import { entranceLength, exitChoice, exitFlyLength, exitMode, moveSpan, photoAt, photoCurve, COLLAGE_CURVE_LABELS, photoLand, photoLeave, photoStart, photoUntil, photoEdges } from './collageCore'
import { LANE_FPS, MIN_WINDOW, dragBoundary, nextSelection, pinBoundary, slideGroup, slideWindow } from './CollageLaneMath'
import type { LaneEdge, LaneRect, LaneWindow } from './CollageLaneMath'

export type BarLane = 'at' | 'land' | 'leave' | 'until'

/** Which field each boundary of the bar writes. One table, because the drag, the click,
 *  the number cells and the release-on-double-click all have to agree about it. */
export const BAR_FIELD: Record<LaneEdge, BarLane> = { start: 'at', land: 'land', leave: 'leave', gone: 'until' }

/** What each draggable boundary is called, in the legend under the ruler. `BAR_FIELD` says what
 *  a boundary writes; this says what it means to the person dragging it. */
export const BAR_EDGE_WORD: Record<LaneEdge, string> = { start: 'appears', land: 'arrived', leave: 'leaves', gone: 'gone' }

export interface CollageTimingBarsProps {
  spec: CollageSpec
  /** Seconds the ruler spans: the slide's own duration when that is longer than the
   *  timings imply, so a boundary written past the end is still on screen. */
  duration: number
  /** Every photo the popup is editing, in index order. A bar per photo, but a drag on a
   *  checked row moves the whole checked group. */
  selected: number[]
  onSelected: (next: number[]) => void
  /** '' clears the field, which is the same thing as "the schedule owns this boundary". */
  onChange: (index: number, lane: BarLane, seconds: string) => void
  /** The output frame rate, so every value the bar writes is a whole frame of the MP4. */
  fps?: number
  /** The preview's clock, so a boundary can be snapped to what is on screen right now. */
  playhead?: number
  /** The preview's *running* clock. Given, the playhead line is live: this component subscribes to
   *  the same MotionClock the photos are drawn with and writes one CSS variable on the root, which
   *  every `.collage-bar-playhead` reads. A variable rather than a prop because the alternative is a
   *  React render per frame in a component that is otherwise all drag state — and because it is the
   *  only way the line can be in two places (the ruler and every row) at once and still agree. */
  clock?: MotionClock
  /** A click on the ruler's ground asks the popup to move the preview there. */
  onSeek?: (seconds: number) => void
  /** Row order, as indices into `spec.photos`: the bar follows the strip above it, which
   *  is the order the photos arrive in. Defaults to index order. */
  order?: number[]
  /** Seconds of outgoing transition handle that follow the slide's own content. The join
   *  renders them (`collage_graph` derives them) and a crossfade dissolves inside them, so
   *  a bar that stopped at the content end would hide the one stretch of the timeline where
   *  a departure is *seen* rather than merely finished. Shaded, and a drag snaps to its edge. */
  tail?: number
}

interface Held {
  index: number
  edge: LaneEdge | null
  win: LaneWindow
  x0: number
  rect: LaneRect | null
  /** The rest of the checked rows, snapshotted the same way, so a group drag shifts the
   *  group by the distance the anchor actually moved instead of re-reading rows mid-flight. */
  group: { index: number; win: LaneWindow }[]
  /** Whether the anchor row was already frozen when the drag began: a row the schedule
   *  owns has to be written whole on the first move, then only the held boundary changes. */
  froze: boolean
}

/** The window as the engine computes it, ordered and floored so a bar always has width. */
function windowOf (spec: CollageSpec, i: number): LaneWindow {
  const win = photoEdges(spec, i, 0)
  const start = Math.max(0, win.start)
  const land = Math.max(start + MIN_WINDOW, win.land)
  const leave = Math.max(land, win.leave)
  return { start, land, leave, gone: Math.max(leave + MIN_WINDOW, win.gone) }
}

/** What this photo's window would be if the schedule owned it again — the faint ghost
 *  behind a frozen bar, which is the difference between "I moved it" and "I set it free". */
function scheduleWindow (spec: CollageSpec, i: number): LaneWindow {
  const photos = (spec.photos ?? []).map((p, k) => k === i
    ? { path: p.path, name: p.name, delay: p.delay, slot: p.slot, exit: p.exit, anim: p.anim, animSpeed: p.animSpeed, animLock: p.animLock, size: p.size, shape: p.shape, frame: p.frame }
    : { ...p, at: undefined, land: undefined, leave: undefined, until: undefined })
  return windowOf({ ...spec, photos } as CollageSpec, i)
}

/** Is any part of this photo's window the person's own? */
export function isFrozen (spec: CollageSpec, i: number): boolean {
  return photoAt(spec, i) !== undefined || photoLand(spec, i) !== undefined
    || photoLeave(spec, i) !== undefined || photoUntil(spec, i) !== undefined
}

/** A row's three zones, as percentages of the ruler: where each starts and how wide it is.
 *  Clamped inside the bar, because a window authored past the end of the ruler still has to
 *  draw something rather than overflow the row. */
function zones (win: LaneWindow, span: number) {
  // A zone is a child of the block, so its `left` and `width` are percentages of the
  // *block*, not of the ruler: measured against `span` they were right only for a photo
  // that filled the ruler, and a short window drew an arrival about half as long as the
  // seconds said it was.
  const block = Math.max(1e-6, win.gone - win.start)
  const at = (t: number) => Math.max(0, Math.min(100, ((t - win.start) / block) * 100))
  const wide = (a: number, b: number) => Math.max(0, Math.min(100, ((b - a) / block) * 100))
  return {
    arrive: { left: 0, width: wide(win.start, win.land) },
    visible: { left: at(win.land), width: wide(win.land, win.leave) },
    depart: { left: at(win.leave), width: wide(win.leave, win.gone) },
  }
}

/** Where this photo stands still inside its own arrival — the two dead seconds the curve
 *  row writes, in the same block-relative percentages `zones()` returns. */
function restZones (spec: CollageSpec, i: number, win: LaneWindow, ent: number) {
  const block = Math.max(1e-6, win.gone - win.start)
  const [head, fly] = moveSpan(spec, i, ent)
  const wide = (a: number, b: number) => Math.max(0, Math.min(100, ((b - a) / block) * 100))
  const at = (t: number) => Math.max(0, Math.min(100, ((t - win.start) / block) * 100))
  const rest = head + fly
  return {
    in: head > 0.004 ? { left: 0, width: wide(win.start, win.start + head) } : null,
    out: rest < ent - 0.004 ? { left: at(win.start + rest), width: wide(win.start + rest, win.land) } : null,
  }
}

/** A time back to the pointer position that means it, for the pin maths — which, like every
 *  other function in `CollageLaneMath`, is measured in client pixels. */
function xOfTime (rect: LaneRect | null, span: number, t: number): number {
  if (!rect || !Number.isFinite(rect.width) || rect.width <= 8) return 0
  return rect.left + (t / span) * rect.width
}

/** What ends this photo, in the words the exit group uses — the right edge of a bar is the
 *  end of a *departure*, and naming it is what makes the bar read as an exit editor. */
function exitLabel (spec: CollageSpec, i: number): string {
  const mode = exitMode(spec, i)
  const fly = exitFlyLength(spec, i)
  if (mode === 'none') return 'no exit: the photo is cut at its leave line'
  const choice = exitChoice(spec, i)
  const named = choice === 'reverse' || choice === mode ? mode : `${choice} (its arrival, backwards)`
  return `${named} out · ${fly.toFixed(2)}s fly`
}

export function CollageTimingBars({ spec, duration, selected, onSelected, onChange, fps = LANE_FPS, playhead, clock, onSeek, order, tail }: CollageTimingBarsProps) {
  const photos = spec.photos ?? []
  const hold = Math.max(0.5, Number(duration) || 0.5)
  const tailSec = Number.isFinite(tail) ? Math.max(0, Number(tail) || 0) : 0
  // The handle is real timeline, so the ruler spans it. Without a tail the span is exactly
  // what it always was, which is what every existing caller draws.
  const span = hold + tailSec
  const rate = Number.isFinite(fps) && fps > 0 ? fps : LANE_FPS
  const rows = useMemo(() => {
    const list = (order ?? photos.map((_, i) => i)).filter(i => i >= 0 && i < photos.length)
    for (let i = 0; i < photos.length; i++) if (!list.includes(i)) list.push(i)
    return list
  }, [order, photos.length])
  const drag = useRef<Held | null>(null)
  /** A press on the ruler's ground, parked until the pointer says what it was. See `clickTrack`:
   *  a press that never travels is a click and moves the preview; one that travels is a drag on
   *  the window and must leave the preview's clock where it was. */
  const pendingSeek = useRef<number | null>(null)
  const [moving, setMoving] = useState(false)
  const rootRef = useRef<HTMLDivElement | null>(null)

  // The line rides the preview's clock, and nothing re-renders because of it. `subscribe` calls the
  // listener once on the spot, so a clock that is paused or a bar that just mounted still shows the
  // playhead where the preview actually is rather than at zero.
  useEffect(() => {
    if (!clock) return
    const paint = (at: number) => {
      const clamped = Math.max(0, Math.min(span, at))
      rootRef.current?.style.setProperty('--bar-head', `${(clamped / span) * 100}%`)
      if (headTimeRef.current) headTimeRef.current.textContent = `${clamped.toFixed(2)}s`
    }
    paint(clock.now())
    return clock.subscribe(paint)
  }, [clock, span])

  const percent = useCallback((t: number) => `${Math.max(0, Math.min(100, (t / span) * 100))}%`, [span])
  const trackOf = (node: EventTarget | null): LaneRect | null => {
    const el = node instanceof Element ? node.closest<HTMLElement>('.collage-bar-track') : null
    if (!el) return null
    const rect = el.getBoundingClientRect()
    return { left: rect.left, width: rect.width }
  }

  /** Write a whole window. Every boundary is written, frozen or not: the engine reads the
   *  four together, and a half-written window would leave one edge still owned by the
   *  running total the person has just pinned the others against. */
  const write = useCallback((index: number, win: LaneWindow) => {
    onChange(index, 'at', win.start.toFixed(3))
    onChange(index, 'land', win.land.toFixed(3))
    onChange(index, 'leave', win.leave.toFixed(3))
    onChange(index, 'until', win.gone.toFixed(3))
  }, [onChange])

  const release = useCallback((index: number) => {
    const list = selected.includes(index) && selected.length > 1 ? selected : [index]
    for (const i of list) for (const lane of ['at', 'land', 'leave', 'until'] as BarLane[]) onChange(i, lane, '')
  }, [onChange, selected])

  const begin = (index: number, edge: LaneEdge | null) => (event: React.PointerEvent) => {
    if (drag.current) return
    // Holding a boundary line is never a click on the ground, whatever an earlier gesture left over.
    if (edge !== null) pendingSeek.current = null
    event.preventDefault()
    event.stopPropagation()
    const win = windowOf(spec, index)
    // A bar nobody has touched is still on a click: Shift pins the held boundary to the
    // frame under the playhead, which is how a photo gets set to "exactly where I am
    // looking" without dragging a 4 px handle onto a tick.
    const group = edge === null && selected.length > 1 && selected.includes(index)
      ? selected.filter(i => i !== index).map(i => ({ index: i, win: windowOf(spec, i) }))
      : []
    drag.current = { index, edge, win, x0: event.clientX, rect: trackOf(event.currentTarget), group, froze: isFrozen(spec, index) }
    setMoving(true)
    if (!selected.includes(index)) onSelected([index])
  }

  useEffect(() => {
    if (!moving) return
    const onMove = (event: PointerEvent) => {
      const held = drag.current
      if (!held) return
      // Two pixels of travel and this gesture is a drag, not a click. Without this the seek that
      // round four hung on pointer-down fired on its own — grabbing a bar scrubbed the video, which
      // is exactly what "the start/end handle does not work, the preview time changes" meant.
      if (Math.abs(event.clientX - held.x0) > 2) pendingSeek.current = null
      const next = held.edge === null
        ? slideWindow(held.rect, span, held.x0, event.clientX, held.win, rate)
        : dragBoundary(held.rect, span, held.x0, event.clientX, held.win, held.edge, rate, held.edge === 'gone' && exitMode(spec, held.index) === 'none' ? 0 : MIN_WINDOW)
      write(held.index, next)
      if (held.edge === null && held.group.length) {
        const moved = slideGroup(held.rect, span, held.x0, event.clientX, held.win, held.group.map(g => g.win), rate)
        held.group.forEach((g, k) => write(g.index, moved[k]))
      }
    }
    const finish = (event: Event) => {
      const at = pendingSeek.current
      pendingSeek.current = null
      drag.current = null
      setMoving(false)
      // Only a release counts. A pointercancel means the gesture was taken by the browser (a
      // scroll, a lost window), and its parked click must not jump the preview behind the user's
      // back; a release that only now looks at the clock never moved anything either way.
      if (at !== null && event.type === 'pointerup') onSeek?.(at)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', finish)
    window.addEventListener('pointercancel', finish)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', finish)
      window.removeEventListener('pointercancel', finish)
    }
  }, [moving, span, rate, spec, write, onSeek])

  /** A click on the ruler's ground: no boundary is held, so it is either a seek (the
   *  preview goes there) or, with Shift, a pin of the nearest boundary to that frame. */
  const clickTrack = (index: number) => (event: React.PointerEvent) => {
    const held = windowOf(spec, index)
    const rect = trackOf(event.currentTarget)
    if (event.shiftKey || event.altKey) {
      // Shift pins the boundary nearest the playhead *to* the playhead — a photo set to
      // "exactly where I am looking", without dragging a 4 px line onto a tick. Alt pins
      // the near end of the window, so a click left of centre means "starts here" and one
      // right of centre "ends here".
      const live = clock ? clock.now() : playhead
      const target = event.shiftKey && Number.isFinite(live) ? (live as number)
        : Math.max(0, Math.min(span, rect ? ((event.clientX - rect.left) / rect.width) * span : 0))
      const edge: LaneEdge = event.shiftKey
        ? (['start', 'land', 'leave', 'gone'] as LaneEdge[]).reduce((best, k) => Math.abs(held[k] - target) < Math.abs(held[best] - target) ? k : best, 'start' as LaneEdge)
        : (target <= (held.start + held.gone) / 2 ? 'start' : 'gone')
      const next = pinBoundary(rect, span, xOfTime(rect, span, target), held, edge, rate,
                               edge === 'gone' && exitMode(spec, index) === 'none' ? 0 : MIN_WINDOW)
      write(index, next)
      if (!selected.includes(index)) onSelected([index])
      event.preventDefault()
      return
    }
    pendingSeek.current = onSeek && rect && Number.isFinite(rect.width) && rect.width > 8
      ? Math.floor(Math.max(0, Math.min(span, ((event.clientX - rect.left) / rect.width) * span)) * rate + 0.5) / rate
      : null
    begin(index, null)(event)
  }

  if (!photos.length) return null
  const ticks: number[] = []
  const step = span > 240 ? 30 : span > 120 ? 15 : span > 45 ? 5 : span > 15 ? 2 : 1
  for (let t = 0; t <= span + 0.001; t += step) ticks.push(Math.round(t * 100) / 100)
  const head = Number.isFinite(playhead) ? percent(playhead as number) : null
  // A live clock wins: the variable says where the line is, so the style never changes and React is
  // never involved. Without a clock this is the old, static behaviour, byte for byte.
  const showHead = !!clock || head !== null
  const headStyle: React.CSSProperties = clock ? { left: 'var(--bar-head, 0%)' } : { left: head as string }
  // The line's own second, written beside it. Imperative on purpose: it lives inside the same
  // per-frame paint as `--bar-head`, so the number and the position cannot be a frame apart.
  const headTimeRef = useRef<HTMLElement | null>(null)

  return (
    <div ref={rootRef} className={`collage-bar${moving ? ' moving' : ''}${clock ? ' live-head' : ''}`}>
      <div className="collage-bar-ruler">
        <span className="collage-bar-key collage-bar-all">
          <input type="checkbox" checked={selected.length >= photos.length}
                 ref={el => { if (el) el.indeterminate = selected.length > 0 && selected.length < photos.length }}
                 aria-label="Select every photo"
                 title={selected.length >= photos.length ? 'Take the selection off all the photos' : `Select all ${photos.length} photos`}
                 onChange={() => onSelected(selected.length >= photos.length ? [] : photos.map((_, i) => i))}/>
          <em>photo</em>
        </span>
        <div className="collage-bar-track collage-bar-ruler-track">
          {tailSec > 0 && <u className="collage-bar-handle" style={{ left: percent(hold), width: `${((span - hold) / span) * 100}%` }}
                         title={`The outgoing transition handle — ${(span - hold).toFixed(2)}s of frames the next slide dissolves with. Nothing arrives or leaves in here; a departure that should be SEEN has to end past this line.`}/>}
          {ticks.map(t => <b key={t} style={{ left: percent(t) }}><s>{Math.round(t)}</s></b>)}
          {showHead && <i className="collage-bar-playhead" style={headStyle}>{clock && <s ref={node => { headTimeRef.current = node }}/>}</i>}
        </div>
        {/* A name per draggable line, lined up under the track they belong to — the ruler is
            where they are, and the words are the only thing that says which of the four is which. */}
        <span className="collage-bar-values collage-bar-edge-legend">
          {(['start', 'land', 'leave', 'gone'] as LaneEdge[]).map(edge => (
            <em key={edge}>{BAR_EDGE_WORD[edge]}<s className={`collage-bar-line ${edge}`}/></em>
          ))}
        </span>
      </div>
      {rows.map(i => {
        const photo = photos[i]
        if (!photo) return null
        const win = windowOf(spec, i)
        const frozen = isFrozen(spec, i)
        const ent = entranceLength(spec, i)
        const on = selected.includes(i)
        const lead = selected[0] === i && selected.length > 1
        const zone = zones(win, span)
        const ghost = frozen ? scheduleWindow(spec, i) : null
        return (
          <div key={`${photo.path}-${i}`} className={`collage-bar-row${on ? ' active' : ''}${lead ? ' lead' : ''}${frozen ? ' pinned' : ''}`}
               onDoubleClick={() => release(i)}
               title={frozen
                 ? `Photo ${i + 1} — its own four boundaries; double-click to hand the whole window back to the schedule`
                 : `Photo ${i + 1} — the schedule owns this one; drag the bar or a boundary line to freeze it`}>
            <span className="collage-bar-key">
              <input type="checkbox" checked={on}
                     onChange={e => { e.stopPropagation(); onSelected(nextSelection(selected, i, 'toggle', photos.length)) }}
                     onClick={e => e.stopPropagation()}
                     aria-label={`Select photo ${i + 1} to edit it with the others`}
                     title={on ? `Photo ${i + 1} is in the selection (${selected.length} photo${selected.length > 1 ? 's' : ''})` : 'Check to edit this photo together with the others'}/>
              <i onClick={() => onSelected(nextSelection(selected, i, 'single', photos.length))}
                 title="Click to select only this photo · Ctrl/⌘ adds it · Shift extends">{i + 1}</i>
              {/* The file the person picked, not a number: with a dozen similar photos the name is
                  the only thing that says which row is which. Truncated by design — the `title` is
                  the whole name, and the row's own tooltip explains the timings. */}
              <span className="collage-bar-name" title={photo.name || photo.path}>{photo.name || photo.path.split('/').pop() || 'photo'}</span>
            </span>
            <div className="collage-bar-track" onPointerDown={clickTrack(i)}>
              {tailSec > 0 && <u className="collage-bar-handle" style={{ left: percent(hold), width: `${((span - hold) / span) * 100}%` }}/>}
              {ghost ? <u className="collage-bar-ghost" style={{ left: percent(ghost.start), width: `${Math.max(0.6, ((ghost.gone - ghost.start) / span) * 100)}%` }}
                        title={`The schedule would show it ${ghost.start.toFixed(2)}→${ghost.gone.toFixed(2)}s`}/> : null}
              <div className="collage-bar-block" style={{ left: percent(win.start), width: `${Math.max(0.6, ((win.gone - win.start) / span) * 100)}%` }}>
                {(() => {
                  // The delays are not a different move, they are the same move with dead
                  // seconds at its ends — and a bar that hid them would show a photo
                  // arriving during a stretch it is provably not travelling in.
                  const rest = restZones(spec, i, win, ent)
                  return <>
                    {rest.in && <b className="collage-bar-zone rest in" style={{ left: `${rest.in.left}%`, width: `${rest.in.width}%` }}
                        title={`Appears, and stands still for ${moveSpan(spec, i, ent)[0].toFixed(2)} s before it starts moving`}/>}
                    {rest.out && <b className="collage-bar-zone rest out" style={{ left: `${rest.out.left}%`, width: `${rest.out.width}%` }}
                        title={`Finished arriving ${(win.land - win.start - moveSpan(spec, i, ent)[0] - moveSpan(spec, i, ent)[1]).toFixed(2)} s early, and holds`}/>}
                  </>
                })()}
                <b className="collage-bar-zone arrive" style={{ left: `${zone.arrive.left}%`, width: `${zone.arrive.width}%` }}
                   title={`Arriving for ${ent.toFixed(2)} s · ${COLLAGE_CURVE_LABELS[photoCurve(spec, i)]}`}/>
                <b className="collage-bar-zone visible" style={{ left: `${zone.visible.left}%`, width: `${zone.visible.width}%` }}
                   title={`On screen, still, for ${Math.max(0, win.leave - win.land).toFixed(2)} s`}/>
                <b className="collage-bar-zone depart" style={{ left: `${zone.depart.left}%`, width: `${zone.depart.width}%` }}
                   title={`Leaving over ${Math.max(0, win.gone - win.leave).toFixed(2)} s · ${exitLabel(spec, i)}`}/>
              </div>
              {/* The four draggable boundaries, as children of the TRACK. Their `left` comes from
                  `percent()`, which is a fraction of the track, and a browser resolves a
                  percentage `left` against the element's own containing block — which for a child
                  of `.collage-bar-block` is the bar, not the timeline. Nested there, all four lines
                  were squeezed into the bar's left-hand part (the `gone` handle of a 4-second photo
                  in an 8.9-second slide painted at 22% of the row instead of 45%), so the edge you
                  could see had no handle on it and a press there hit the track. The zones above
                  stay inside the bar: their percentages are measured in bar time, by `zoneOf`. */}
                {(['start', 'land', 'leave', 'gone'] as LaneEdge[]).map(edge => (
                  <button type="button" key={edge} className={`collage-bar-line ${edge}`}
                          style={{ left: percent(win[edge]) }}
                          aria-label={`${edge} of photo ${i + 1}`}
                          onPointerDown={begin(i, edge)}
                          title={edge === 'start' ? `Drag: when it appears · ${win.start.toFixed(2)}s`
                            : edge === 'land' ? `Drag: when its entrance is over · ${win.land.toFixed(2)}s · ${(win.land - win.start).toFixed(2)}s of arriving`
                              : edge === 'leave' ? `Drag: when its exit begins · ${win.leave.toFixed(2)}s`
                                : `Drag: when it is fully gone · ${win.gone.toFixed(2)}s · ${exitLabel(spec, i)}`}/>
                ))}
              {showHead && <i className="collage-bar-playhead" style={headStyle}/>}
            </div>
            <span className="collage-bar-values">
              {(['start', 'land', 'leave', 'gone'] as LaneEdge[]).map(edge => (
                <em key={edge} className={BAR_FIELD[edge]} title={`${BAR_FIELD[edge]} = ${win[edge].toFixed(3)}s`}>{win[edge].toFixed(2)}</em>
              ))}
              {frozen ? <button type="button" className="collage-bar-auto" title="Hand this photo back to the stagger schedule"
                                onPointerDown={e => e.stopPropagation()} onClick={() => release(i)}>auto</button> : null}
            </span>
          </div>
        )
      })}
    </div>
  )
}
