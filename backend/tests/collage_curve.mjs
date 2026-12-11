// Driver for test_collage_motion_curve.py: asks the EDITOR's own code how far through an
// arrival a photo is at a list of times, on its own curve and with its own delays, so the
// clock the preview animates on can be compared with the clock `collage.py` writes into the
// overlay's x/y/rotate expressions — and with FFmpeg's own evaluation of that text.
//
//   node --experimental-strip-types collage_curve.mjs < cases.json
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const core = await import(path.join(here, '..', '..', 'src', 'collageCore.ts'))

const out = []
for (const c of JSON.parse(readFileSync(0, 'utf8')).cases) {
  const spec = core.normalizeCollage(c.spec) ?? { photos: [] }
  const i = c.index ?? 0
  const ent = c.ent
  const t0 = c.t0 ?? 0
  out.push({
    photos: (spec.photos ?? []).length,
    kept: spec.photos?.[i] ?? null,
    curve: core.photoCurve(spec, i),
    delays: core.moveDelays(spec, i),
    span: core.moveSpan(spec, i, ent),
    clock: core.entranceClock(spec, i, t0, ent),
    // The same sample grid the Python side walks, and the same call the branches make.
    progress: (c.times ?? []).map(ti => core.entranceProgress(spec, i, ti, t0, ent)),
    // …and the state the stage draws, so a curve cannot warp the progress but not the pixels.
    states: (c.times ?? []).map(ti => {
      const st = core.photoState(spec, i, ti, 0, 16 / 9)
      return { dx: st.dx, dy: st.dy, rot: st.rot, scale: st.scale, alpha: st.alpha, dim: st.dim }
    }),
  })
}
process.stdout.write(JSON.stringify(out))
