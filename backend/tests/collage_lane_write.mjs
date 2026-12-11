// The lane write that must not move anybody else's window, run with the TypeScript the app ships.
//
// Like `slide_split.mjs`, the assertion that matters is not in this file. The freeze is a writer's
// decision (`writePhotoWindow` in `src/collageCore.ts`), so this driver hands over three readings of
// the same edit and lets the Python engine judge them:
//
//   before — the window each photo is displayed in, from the untouched spec
//   naive  — the same windows after writing the number straight onto one photo, which is what the
//            editor used to do, and what makes the neighbours slide
//   frozen — the same windows after `writePhotoWindow`, plus the `at`/`until` it stored
//
// `test_collage_hold_regression.py` re-reads `stored` with `app.collage.photo_window()`. If the two
// engines disagree about whether the neighbours moved, the test says so — which is the point.
//
//   node --experimental-strip-types collage_lane_write.mjs < cases.json
//
//   {cases: [{spec, index, lane, value}]}
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const core = await import(path.join(here, '..', '..', 'src', 'collageCore.ts'))

const cases = JSON.parse(readFileSync(0, 'utf8')).cases

function windows (spec) {
  return (spec.photos ?? []).map((_p, i) => {
    const w = core.photoWindow(spec, i)
    return [Math.round(w.from * 1000) / 1000, Math.round(w.to * 1000) / 1000]
  })
}

const out = cases.map(({ spec, index, lane, value }) => {
  const before = windows(spec)
  const naive = { ...spec, photos: spec.photos.map((p, i) => i === index ? { ...p, [lane]: value } : p) }
  const photos = core.writePhotoWindow(spec, index, lane, String(value))
  const frozen = { ...spec, photos }
  return {
    before,
    naive: windows(naive),
    frozen: windows(frozen),
    duration: { before: core.collageDuration(spec), naive: core.collageDuration(naive), frozen: core.collageDuration(frozen) },
    // What a saved project actually carries after the write: the edited edge, and the pins that
    // hold every other window where it was.
    stored: photos.map((p, i) => ({ at: p.at ?? null, until: p.until ?? null, leave: p.leave ?? null })),
  }
})

process.stdout.write(JSON.stringify(out))
