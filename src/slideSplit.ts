// A5 — Split at the playhead.
//
// FotoMagico's `C` halves a slide. On a plain slide that is a duration edit; on a collage it is
// not, and this file is the reason: a collage's photo times are mostly *derived* — photo i lands
// after the sum of the delays before it, and everyone lingers until the pile's own end — so
// cutting the slide in two and letting each half re-derive its schedule moves every photo, and
// the two halves do not add up to the original. They would be two different collages that happen
// to share a picture list.
//
// So the split reads each photo's window and writes the boundaries down as the authored `at` /
// `leave` / `until` they evaluate to. That is the same pair of fields the timing bars already
// write, so nothing new is stored and the render needs no new code — the halves simply say what
// they used to imply.
//
// One editorial decision is baked in, and it is the one a person would make themselves: the cut
// does not fall in the middle of an animation. A photo that is arriving, or on its way out, at
// the requested time takes the whole animation with it — the cut moves to the nearest moment when
// nothing is moving. The alternative, cutting a fade in half, restarts it on the second half and
// reads as a mistake.
//
// This module is deliberately pure: no imports, no DOM, no spec normalising. The window numbers
// come from `photoWindow()` in each engine, and the Python test re-normalises what the split
// wrote — which is the only way to prove both engines still agree after the cut.

/** A photo's four boundaries on the slide's own clock, as `photoWindow` reports them. */
export interface PhotoWindow { start: number; land: number; leave: number; gone: number }
/** `null` for a photo that is switched off: it is not on screen to be cut. */
export type Windows = (PhotoWindow | null)[]

export interface SplitEntry {
  index: number
  /** When it starts its entrance, measured from this half's own zero. */
  at: number
  /** When it is fully gone, measured from this half's own zero. */
  until: number
  /** True when the entrance happened in the other half, so this half must show the photo as
   *  already landed: the arrival is not repeated, and it is not cut in progress. */
  skipEntrance: boolean
}

export interface SplitPlan {
  /** Where the cut really went, after moving off an in-flight animation. */
  cut: number
  /** Whether the requested time had to be moved, so the app can say so. */
  moved: boolean
  /** How far it moved. */
  shift: number
  left: SplitEntry[]
  right: SplitEntry[]
  /** Nothing to split: one side would be empty, so the caller should refuse. */
  impossible: boolean
}

export const SPLIT_MIN = 0.2

const round2 = (v: number) => Math.round(v * 100) / 100

/** Is anything moving at `x`? An entrance in flight, or a departure that has started and not
 *  finished. A photo that has landed and is simply being looked at is not busy, and neither is a
 *  zero-length animation (an entrance with no arrival, an exit with no fly). */
export function busyAt (windows: Windows, x: number): boolean {
  return windows.some(w => !!w && ((x > w.start && x < w.land) || (x > w.leave && x < w.gone)))
}

/** The nearest moment to `t` at which nothing is animating, kept inside the slide's own limits.
 *  Candidates are the boundaries themselves — the only instants where "busy" can change. */
export function cleanCut (windows: Windows, total: number, t: number, min = SPLIT_MIN): number {
  const lo = min, hi = Math.max(lo, total - min)
  const want = Math.min(hi, Math.max(lo, t))
  if (!busyAt(windows, want)) return round2(want)
  const seen = new Set<number>()
  for (const w of windows) {
    if (!w) continue
    for (const v of [w.start, w.land, w.leave, w.gone]) if (v >= lo && v <= hi) seen.add(round2(v))
  }
  seen.add(round2(lo)); seen.add(round2(hi))
  let best = Number.NaN, bestScore = Number.POSITIVE_INFINITY
  for (const c of [...seen].sort((a, b) => a - b)) {
    if (busyAt(windows, c)) continue
    const score = Math.abs(c - want)
    // a tie goes to the earlier cut, so a photo that is on screen at `t` stays in the first half
    if (score < bestScore - 1e-9) { best = c; bestScore = score }
  }
  return Number.isFinite(best) ? best : round2(want)
}

/** Plan the cut. `windows` are the photos' boundaries on the whole slide's clock. */
export function planSplit (windows: Windows, total: number, t: number, min = SPLIT_MIN): SplitPlan {
  const cut = cleanCut(windows, total, t, min)
  const left: SplitEntry[] = []
  const right: SplitEntry[] = []
  windows.forEach((w, index) => {
    if (!w) return
    // entirely in front of the cut, or straddling it: the first half shows it
    if (w.start < cut) {
      const until = Math.min(w.gone, cut)
      if (until > 0) left.push({ index, at: round2(w.start), until: round2(until), skipEntrance: false })
    }
    // entirely behind it, or straddling it: the second half shows it
    if (w.gone > cut) {
      const at = Math.max(0, round2(w.start - cut))
      const until = round2(w.gone - cut)
      if (until > at) right.push({ index, at, until, skipEntrance: w.start < cut })
    }
  })
  return { cut, moved: cut !== round2(t), shift: round2(Math.abs(cut - t)), left, right,
           impossible: !left.length || !right.length }
}

/** The fields a plan writes onto a photo. `null` values are deletions: an authored boundary that
 *  no longer describes this half has to go, or the engine reads a stale number. */
export function splitFields (photo: Record<string, unknown>, entry: SplitEntry, cut: number, side: 'left' | 'right'):
  Record<string, number | string | null> {
  const out: Record<string, number | string | null> = { at: entry.at, until: entry.until }
  // the departure's own start, shifted by the same amount as the rest of the window. Dropped when
  // it no longer lies between the arrival and the stop this half can show.
  const authored = typeof photo.leave === 'number' && isFinite(photo.leave)
    ? photo.leave - (side === 'right' ? cut : 0) : null
  out.leave = authored !== null && authored > entry.at && authored < entry.until ? round2(authored) : null
  if (entry.skipEntrance) {
    // The arrival belongs to the other half: this one opens with the photo already landed.
    out.anim = 'none'
    out.land = null
    out.curve = null
  } else if (photo.land !== undefined) {
    // an authored arrival-completion time stays where the plan left the start
    const land = typeof photo.land === 'number' ? photo.land - (side === 'right' ? cut : 0) : null
    out.land = land !== null && land > entry.at && land < entry.until ? round2(land) : null
  }
  return out
}

/** The two photo lists a plan produces, ready to be put on the two items. Order is preserved, so
 *  the pile's stacking and the stagger direction survive the cut.
 *
 *  A photo that is switched off has no window to clip and goes into both halves exactly as it
 *  stands: it still holds its slot, and dropping it would move its neighbours' timings — which is
 *  the whole thing this file exists to prevent. */
export function applySplitPlan<T> (photos: readonly T[], plan: SplitPlan): { left: T[]; right: T[] } {
  // `CollagePhoto` is an interface, so it satisfies no index signature; the fields are read and
  // written through a cast rather than by loosening the caller's type
  const record = (photo: T) => photo as unknown as Record<string, unknown>
  const write = <U>(photo: U, fields: Record<string, unknown>): U => {
    const merged: Record<string, unknown> = { ...(photo as unknown as Record<string, unknown>) }
    for (const [key, value] of Object.entries(fields)) {
      // `null` is the plan's way of saying "this boundary no longer describes this half": the key
      // goes, or the saved project carries a field that means nothing and the engine has to be
      // taught to ignore it forever
      if (value === null) delete merged[key]
      else merged[key] = value
    }
    return merged as unknown as U
  }
  const build = (side: 'left' | 'right') => photos.reduce<T[]>((acc, photo, i) => {
    const entry = plan[side].find(e => e.index === i)
    if (entry) acc.push(write(photo, splitFields(record(photo), entry, plan.cut, side)))
    else if (record(photo).hidden === true) acc.push({ ...photo })
    return acc
  }, [])
  return { left: build('left'), right: build('right') }
}
