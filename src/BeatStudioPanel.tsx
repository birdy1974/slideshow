// B8 — the marker studio: an editor over the beat list, not a second timing model.
//
// Everything the studio does ends up as one of two arrays on the collage spec — `beats` (the markers
// the engines read) and `beatsOff` (the ones the person switched off) — and every rule that produces
// them lives in `beatStudio.ts` with its twin in `backend/app/beats.py`. This file only decides where
// a click is on the strip and what to ask the rules for. That split is the whole reason the feature
// is safe: the render already snaps arrivals to `spec.beats` (`next_beat()` / `photo_start()`), so a
// marker placed here is in the MP4 without a single new line of render code — and a marker switched
// off is not, because the engines never see `beatsOff`.
//
// The strip covers the slide's own content (0 = after the lead-in), which is the clock `at`/`until`
// are written on and the clock the timing lane above it draws in, so the two rulers agree.
import { useEffect, useRef, useState } from 'react'
import { Wand2, X } from 'lucide-react'
import type { CollageSpec } from './collageCore'
import { addMarker, beatSpacing, bpmFrom, fillBars, markerSets, removeMarker, shiftMarkers, tapRun, toggleMarker } from './beatStudio'

export interface BeatStudioProps {
  spec: CollageSpec
  /** Seconds the strip spans: the slide's own content length. */
  span: number
  /** Peak envelope across `span`, 0..1, from `/api/media/waveform`. Absent means no soundtrack was
   *  analysed for this slide, and the strip keeps its ruler without the lane. */
  peaks?: number[]
  /** What the automatic detector last found, for the "Detect from the music" button. */
  onDetect: () => void
  /** The studio's one write: both lists plus the flag that stops the detector overwriting them. */
  onWrite: (patch: { beats: number[], beatsOff?: number[], beatsAuthored?: boolean }) => void
  /** Copy the same markers onto every collage slide above this one. */
  onApplyAbove: () => void
  authored: boolean
  status?: string
}

const fmt = (v: number) => (Math.round(v * 1000) / 1000).toFixed(2)

export function BeatStudioPanel({ spec, span, peaks, onDetect, onWrite, onApplyAbove, authored, status }: BeatStudioProps) {
  const set = markerSets(spec.beats ?? [], spec.beatsOff ?? [])
  const strip = useRef<HTMLDivElement>(null)
  const [every, setEvery] = useState(2)
  const [count, setCount] = useState(8)
  const [from, setFrom] = useState(0)
  const [taps, setTaps] = useState<number[]>([])
  const [drag, setDrag] = useState<{ x0: number, at: number } | null>(null)
  const clock = useRef<number | null>(null)
  // The spacing the fill works from. Read off the placed markers (the same median `beatStudio` uses
  // everywhere, so the grid a person taps and the grid the markers imply are one number), unless the
  // taps have produced a better answer — and re-derived whenever the markers change, because adding
  // one marker by hand changes the median.
  const tapped = useRef<number | null>(null)
  const [tick, setTick] = useState(0)
  const spacing = tapped.current ?? beatSpacing(set.beats)
  void tick

  /** Pointer x → seconds on the slide's own clock, clamped to the strip. */
  const at = (clientX: number) => {
    const box = strip.current?.getBoundingClientRect()
    if (!box || box.width <= 0) return 0
    return Math.max(0, Math.min(span, ((clientX - box.left) / box.width) * span))
  }
  const write = (next: { beats: number[], off: number[] }) => onWrite({
    beats: next.beats,
    ...(next.off.length ? { beatsOff: next.off } : {}),
    beatsAuthored: true,
  })

  const onStripPointerDown = (event: React.PointerEvent) => {
    if ((event.target as HTMLElement).closest('.beat-marker')) return
    event.preventDefault()
    if (event.altKey) {
      // ⌥-drag offsets the whole set — FotoMagico's own gesture, and the one edit that is not a
      // marker: it moves every marker by the same amount, off-beat grid intact.
      setDrag({ x0: event.clientX, at: from })
      return
    }
    write(addMarker(set.beats, set.off, at(event.clientX)))
  }
  const onStripPointerMove = (event: React.PointerEvent) => {
    if (!drag) return
    const box = strip.current?.getBoundingClientRect()
    if (!box || box.width <= 0) return
    setFrom(Math.round((drag.at + ((event.clientX - drag.x0) / box.width) * span) * 1000) / 1000)
  }
  const endDrag = () => {
    if (!drag) return
    setDrag(null)
    write(shiftMarkers(set.beats, set.off, from - drag.at))
  }
  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key !== 'm' && event.key !== 'M') return
    event.preventDefault()
    // Tap tempo: M keeps its own clock, and the beat is the median of the taps that still count.
    if (clock.current === null) clock.current = performance.now() / 1000
    const run = tapRun(taps, performance.now() / 1000 - clock.current)
    setTaps(run.taps)
    if (run.beat !== null) { tapped.current = run.beat; setTick(k => k + 1) }
  }

  const view: { t: number, off?: boolean }[] = set.beats.map(t => ({ t })).concat(set.off.map(t => ({ t, off: true })))
  const bpm = bpmFrom(set.beats)

  return <div className="beat-studio">
    <div className={`beat-strip${drag ? ' dragging' : ''}`} ref={strip} tabIndex={0} role="group"
      aria-label="Beat markers: click to add, ⌥-drag to offset the set, M to tap the tempo"
      onPointerDown={onStripPointerDown} onPointerMove={onStripPointerMove} onPointerUp={endDrag}
      onPointerLeave={endDrag} onKeyDown={onKeyDown}>
      {peaks && peaks.length ? <div className="beat-wave" aria-hidden="true">{peaks.map((p, i) => <i key={i} style={{ height: `${Math.max(4, Math.min(100, p * 100))}%`, left: `${(i / peaks.length) * 100}%`, width: `${100 / peaks.length}%` }} />)}</div> : null}
      {view.map((m, i) => <button type="button" key={`${m.t}-${i}`}
        className={`beat-marker${m.off ? ' off' : ''}`} style={{ left: `${(m.t / Math.max(0.5, span)) * 100}%` }}
        title={m.off ? `Switched off at ${fmt(m.t)}s — click to bring it back · right-click to delete`
          : `Marker at ${fmt(m.t)}s · click to switch it off, right-click to delete`}
        onClick={(e) => { e.stopPropagation(); write(toggleMarker(set.beats, set.off, m.t)) }}
        onContextMenu={(e) => {
          e.preventDefault(); e.stopPropagation()
          write(m.off ? markerSets(set.beats, set.off.filter(b => b !== m.t)) : removeMarker(set.beats, set.off, m.t))
        }}>{m.off ? <X size={10} /> : <i />}</button>)}
      {view.length === 0 && <span className="beat-empty">No markers — click the strip, or press <kbd>M</kbd> in time with the music</span>}
    </div>

    <div className="beat-studio-bar">
      <span>Every</span>
      {[1, 2, 4].map(b => <button type="button" key={b} className={`btn ghost small${every === b ? ' on' : ''}`}
        aria-pressed={every === b} title={b === 4 ? 'Every four beats — one bar of four-four' : undefined}>{b} {b === 1 ? 'beat' : 'beats'}</button>)}
      <label>from <input type="number" min={0} max={600} step={0.05} value={from} aria-label="First marker, seconds into the slide"
        onChange={e => setFrom(Math.max(0, Number(e.target.value) || 0))} />s</label>
      <label><input type="number" min={1} max={200} step={1} value={count} aria-label="How many markers to place"
        onChange={e => setCount(Math.max(1, Math.min(200, Math.round(Number(e.target.value) || 1))))} /> markers</label>
      <button type="button" className="btn ghost small" disabled={spacing === null}
        title={spacing === null ? 'Nothing to space them by — place three markers, or tap M in time'
          : `Places ${count} markers ${fmt(spacing * every)}s apart — every ${every === 1 ? 'beat' : `${every} beats${every === 4 ? ' (one bar)' : ''}`} — from ${fmt(from)}s, while the slide runs`}
        onClick={() => { write(fillBars(set.beats, set.off, { from, beat: spacing!, every, count, until: span })); tapped.current = null }}>
        <Wand2 size={13} /> Fill</button>
      <span className="beat-readout">{set.beats.length} on{set.off.length ? ` · ${set.off.length} off` : ''}{bpm ? ` · ${Math.round(bpm)} BPM` : ''}</span>
      <button type="button" className="btn ghost small" title="Hand the list back to the detector: the next analysis of the soundtrack replaces these markers"
        onClick={() => { setTaps([]); onDetect() }}>Detect from the music</button>
      <button type="button" className="btn ghost small" title="Copy these markers onto every collage slide above this one"
        onClick={onApplyAbove}>Apply to the slides above</button>
    </div>
    {authored ? <small>You are editing the markers. The detector is held off until you press Detect from the music — otherwise the next change to the soundtrack would write over what you placed.</small>
      : <small>{status || 'Markers come from the soundtrack until you edit them.'}</small>}
  </div>
}
