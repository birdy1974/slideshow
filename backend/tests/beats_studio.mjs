// B8 — the marker studio's rules, run with the TypeScript the app ships.
//
//   node --experimental-strip-types beats_studio.mjs < cases.json
//
//   {cases: [ {op, beats, off, ...} ]}   ops: clean, sets, add, remove, toggle, shift, fill,
//                                        spacing, bpm
//
// Every answer is returned in the same shape `backend/app/beats.py` produces, so
// `tests/test_beats.py` can compare the two engines marker for marker. A rule that only exists
// twice is a rule that will drift, and the studio's rules are the ones a person can see.
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const studio = await import(path.join(here, '..', '..', 'src', 'beatStudio.ts'))

const cases = JSON.parse(readFileSync(0, 'utf8')).cases

const out = cases.map((c) => {
  const beats = c.beats ?? [], off = c.off ?? []
  switch (c.op) {
    case 'clean': return { list: studio.cleanMarkers(c.values) }
    case 'sets': { const s = studio.markerSets(beats, off); return { beats: s.beats, off: s.off } }
    case 'nearest': return { index: studio.nearestIndex(beats, c.t) }
    case 'add': { const s = studio.addMarker(beats, off, c.t, c.within); return { beats: s.beats, off: s.off } }
    case 'remove': { const s = studio.removeMarker(beats, off, c.t, c.within); return { beats: s.beats, off: s.off } }
    case 'toggle': { const s = studio.toggleMarker(beats, off, c.t, c.within); return { beats: s.beats, off: s.off } }
    case 'shift': { const s = studio.shiftMarkers(beats, off, c.delta); return { beats: s.beats, off: s.off } }
    case 'fill': { const s = studio.fillBars(beats, off, c); return { beats: s.beats, off: s.off } }
    case 'tap': { const s = studio.tapRun(beats, c.now, c); return { taps: s.taps, value: s.beat } }
    case 'spacing': return { value: studio.beatSpacing(beats) }
    case 'bpm': return { value: studio.bpmFrom(beats) }
    default: throw new Error(`unknown op ${c.op}`)
  }
})

process.stdout.write(JSON.stringify(out))
