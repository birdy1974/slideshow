// Driver for test_collage_focus_zoom.py: asks the EDITOR's own code what a photo does when
// it grows to an authored size about an authored point, so the preview's transform can be
// compared with the numbers `collage.py` hands to the overlay — and with what FFmpeg paints.
//
//   node --experimental-strip-types collage_focus.mjs < cases.json
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const core = await import(path.join(here, '..', '..', 'src', 'collageCore.ts'))

const out = []
for (const c of JSON.parse(readFileSync(0, 'utf8')).cases) {
  const spec = core.normalizeCollage(c.spec) ?? { photos: [] }
  const i = c.index ?? 0
  out.push({
    kept: spec.photos?.[i] ?? null,
    motion: core.photoMotion(spec, i),
    zoomTo: core.photoZoomTo(spec, i),
    focus: core.photoFocus(spec, i),
    hasFocus: core.hasFocus(spec, i),
    spin: core.motionSpin(spec, i),
    span: core.moveSpan(spec, i, c.ent ?? 1),
    // the anchor shift on its own, and inside the full state the stage draws
    shift: core.focusShift(spec, i, { dx: 0, dy: 0, scale: c.scale ?? 1, scaleX: c.scaleX ?? 1 }, c.aspect ?? 16 / 9),
    states: (c.times ?? []).map(ti => {
      const st = core.photoState(spec, i, ti, 0, c.aspect ?? 16 / 9)
      return { dx: st.dx, dy: st.dy, scale: st.scale, scaleX: st.scaleX, rot: st.rot, alpha: st.alpha }
    }),
  })
}
process.stdout.write(JSON.stringify(out))
