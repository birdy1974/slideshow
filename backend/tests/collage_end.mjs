// Driver for test_collage_ends_at.py: asks the EDITOR's own code where a photo with an
// authored finish state ends up, so the preview's transform can be compared with the numbers
// `collage.py` hands to the overlay — and with what FFmpeg paints.
//
//   node --experimental-strip-types collage_end.mjs < cases.json
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const core = await import(path.join(here, '..', '..', 'src', 'collageCore.ts'))

const out = []
for (const c of JSON.parse(readFileSync(0, 'utf8')).cases) {
  const spec = core.normalizeCollage(c.spec) ?? { photos: [] }
  const i = c.index ?? 0
  const end = core.photoEnd(spec, i) ?? null
  out.push({
    kept: spec.photos?.[i] ?? null,
    end,
    states: (c.times ?? []).map(ti => {
      const st = core.photoState(spec, i, ti, 0, c.aspect ?? 16 / 9)
      return { dx: st.dx, dy: st.dy, scale: st.scale, scaleX: st.scaleX, rot: st.rot, alpha: st.alpha }
    }),
  })
}
process.stdout.write(JSON.stringify(out))
