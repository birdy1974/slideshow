/**
 * B8 — the marker studio's rules, kept out of the component so they can be measured.
 *
 * `backend/app/beats.py` is the twin of this file and `backend/tests/beats_studio.mjs` runs these
 * functions under node so the two can be compared, marker for marker, against what the Python side
 * produces. That matters here more than anywhere else in the collage: the studio is the first thing
 * that lets a person write into `spec.beats`, which both engines have read verbatim since the beat
 * work shipped (`next_beat()` / `nextBeat()` snap an arrival to it, `beat_punches()`/`beatPunches()`
 * find the punches inside it, and the renderer's `detect_beats` fills it from the music). So the
 * studio must not become a second place where a beat list is *decided* — it decides, the engines read.
 *
 * Two lists, because the engine reads one:
 *
 *   `beats`    — the markers that are **active**, in seconds from the start of the slide's own
 *                content (the same clock `at`/`until` are written on, i.e. after the lead-in). This
 *                is the currency both engines already speak, so nothing in `collage.py` or
 *                `collageCore.ts` changes shape.
 *   `beatsOff` — the markers the person switched **off**. They stay in the project so the strip can
 *                show them and switch them back on, and the engines never see them.
 *
 * The pair is always kept disjoint and ascending by these functions; `normalizeCollage` re-checks
 * it on load, because a project file is an input like any other.
 */

/** The most markers one slide can carry. Same ceiling the normalisers apply to `beats`. */
export const MAX_MARKERS = 1200
/** Two markers closer than this are the same marker (the normalisers' own tolerance). */
export const MARKER_EPS = 0.001
/** A marker is not worth fighting for: below this the strip's clicks cannot tell them apart. */
export const MIN_SPACING = 0.05

const round3 = (v: number) => Math.round(v * 1000) / 1000

/** Merge, order, drop duplicates, clamp to what the engine will accept. */
export function cleanMarkers (values: unknown): number[] {
  const out: number[] = []
  for (const value of Array.isArray(values) ? values : []) {
    const v = Number(value)
    if (!Number.isFinite(v)) continue
    out.push(round3(Math.max(0, Math.min(600, v))))
  }
  out.sort((a, b) => a - b)
  const dedup = out.filter((v, i) => i === 0 || v - out[i - 1] > MARKER_EPS)
  return dedup.slice(0, MAX_MARKERS)
}

/** The two lists as the engine sees them: active first, and nothing that is also switched off.
 *  An off marker that reappears in `beats` (a hand-edited project, a merge of two lists) loses. */
export function markerSets (beats: unknown, off: unknown): { beats: number[], off: number[] } {
  const active = cleanMarkers(beats)
  const inactive = cleanMarkers(off).filter(b => !active.some(a => Math.abs(a - b) <= MARKER_EPS))
  return { beats: active, off: inactive }
}

/** The nearest marker to `t`, or -1 when the list is empty. */
export function nearestIndex (marks: number[], t: number): number {
  let best = -1
  let bestGap = Infinity
  marks.forEach((b, i) => {
    const gap = Math.abs(b - t)
    if (gap < bestGap) { bestGap = gap; best = i }
  })
  return best
}

/** Add a marker at `t` — or, when the click lands within `within` of one that was switched off,
 *  switch that one back on instead of stacking a second marker on top of it. */
export function addMarker (beats: number[], off: number[], t: number, within = MIN_SPACING): { beats: number[], off: number[] } {
  const v = Number(t)
  if (!Number.isFinite(v) || v < 0) return markerSets(beats, off)
  const time = round3(Math.min(600, v))
  const revived = off.find(b => Math.abs(b - time) <= within)
  if (revived !== undefined) {
    return markerSets([...beats, revived], off.filter(b => b !== revived))
  }
  return markerSets([...beats, time], off)
}

/** Take a marker out of the running without forgetting it: the studio's ✕ removes, the dot hides. */
export function removeMarker (beats: number[], off: number[], t: number, within = MIN_SPACING): { beats: number[], off: number[] } {
  const set = markerSets(beats, off)
  const i = nearestIndex(set.beats, Number(t))
  if (i < 0 || Math.abs(set.beats[i] - Number(t)) > within) return set
  return markerSets(set.beats.filter((_b, k) => k !== i), set.off)
}

/** Switch the marker nearest `t` between on and off. */
export function toggleMarker (beats: number[], off: number[], t: number, within = MIN_SPACING): { beats: number[], off: number[] } {
  const set = markerSets(beats, off)
  const time = Number(t)
  if (!Number.isFinite(time)) return set
  const on = set.beats.findIndex(b => Math.abs(b - time) <= within)
  if (on >= 0) return markerSets(set.beats.filter((_b, k) => k !== on), [...set.off, set.beats[on]])
  const quiet = set.off.findIndex(b => Math.abs(b - time) <= within)
  if (quiet >= 0) return markerSets([...set.beats, set.off[quiet]], set.off.filter((_b, k) => k !== quiet))
  return set
}

/** `⌥`-drag: move the whole set by `delta`, keeping the pair consistent and nothing below zero.
 *  A marker pushed off the front of the slide is dropped, not wrapped, because a negative beat
 *  would snap an arrival backwards to a moment before the slide exists. */
export function shiftMarkers (beats: number[], off: number[], delta: number): { beats: number[], off: number[] } {
  const d = Number(delta)
  if (!Number.isFinite(d) || d === 0) return markerSets(beats, off)
  return markerSets(beats.map(b => b + d).filter(b => b >= 0), off.map(b => b + d).filter(b => b >= 0))
}

/** One beat's length, from the markers: the median gap, which is the only answer that survives a
 *  person adding, hiding or offsetting markers by hand. `null` says "there is no grid to read yet". */
export function beatSpacing (beats: number[]): number | null {
  const set = cleanMarkers(beats)
  if (set.length < 3) return null
  const gaps: number[] = []
  for (let i = 1; i < set.length; i++) gaps.push(set[i] - set[i - 1])
  gaps.sort((a, b) => a - b)
  const mid = round3(gaps[Math.floor(gaps.length / 2)])
  return mid > MARKER_EPS ? mid : null
}

/** The tempo the markers imply, in BPM. */
export function bpmFrom (beats: number[]): number | null {
  const gap = beatSpacing(beats)
  return gap === null ? null : round3(60 / gap)
}

/** One tap of `M`. A tap more than `stale` seconds after the last one starts a fresh run, and the
 *  beat is the median gap of the taps that still count — the same statistic `beatSpacing` reads off
 *  the placed markers, so tapping and placing agree. Until three taps exist there is no gap to take
 *  a median of, and the answer is `null`: one tap is a position, not a tempo. `min`/`max` bound what
 *  counts as a tempo at all (30–750 BPM); outside them the taps were too wild to mean a beat. */
export function tapRun (taps: number[], now: number, opts: { stale?: number, min?: number, max?: number } = {}): { taps: number[], beat: number | null } {
  const stale = opts.stale ?? 3
  const min = opts.min ?? 0.08
  const max = opts.max ?? 2
  if (!Number.isFinite(now) || now < 0) return { taps, beat: beatSpacing(taps) }
  const kept = taps.length && now - taps[taps.length - 1] > stale ? [] : taps
  const next = [...kept, round3(now)]
  const beat = beatSpacing(next)
  return { taps: next, beat: beat === null || beat < min || beat > max ? null : beat }
}

/** Fill the grid: `count` markers every `every` beats, starting at `from` (the offset the person put
 *  the first marker at). `beat` is one beat's length, so `every: 4` is one bar of four-four. A fill that would start past the end of the
 *  slide, or that repeats a marker the person already placed, adds nothing — `until` is the slide's
 *  own length, so a fill cannot invent timing the film never shows. */
export function fillBars (beats: number[], off: number[], opts: { from: number, beat: number, every: number, count: number, until: number }): { beats: number[], off: number[] } {
  const from = Number(opts.from)
  const beat = Number(opts.beat)
  const every = Math.max(1, Math.round(Number(opts.every) || 1))
  const count = Math.max(0, Math.min(MAX_MARKERS, Math.round(Number(opts.count) || 0)))
  const until = Number(opts.until)
  if (!Number.isFinite(from) || from < 0 || !Number.isFinite(beat) || beat <= 0 || !Number.isFinite(until)) {
    return markerSets(beats, off)
  }
  const step = beat * every
  const added: number[] = []
  for (let k = 0; k < count; k++) {
    const t = round3(from + step * k)
    if (t > until) break
    added.push(t)
  }
  return markerSets([...beats, ...added], off)
}

/** The studio's one write: both lists, in the shape the project file stores. */
export function markersForSpec (beats: number[], off: number[]): { beats: number[], beatsOff?: number[] } {
  const set = markerSets(beats, off)
  return set.off.length ? { beats: set.beats, beatsOff: set.off } : { beats: set.beats }
}
