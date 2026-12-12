// Driver for test_collage_photo_captions.py: asks the EDITOR's own code what a per-photo
// caption looks like and which of the three pile-wide effects a photo has opted into, so the
// numbers the preview places its `<figcaption>` by are compared with the numbers the render
// hands to `drawtext` — two engines, one line of text, no guessing.
//
//   node --experimental-strip-types collage_caption.mjs < cases.json
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const core = await import(path.join(here, '..', '..', 'src', 'collageCore.ts'))

const out = []
const cases = JSON.parse(readFileSync(0, 'utf8')).cases
for (const c of cases) {
  // The TS normaliser takes the collage dict itself, exactly as the popup hands it over.
  const spec = core.normalizeCollage(c.spec) ?? { photos: [] }
  const i = c.index ?? 0
  const cap = core.photoCaption(spec, i)
  const layout = cap
    ? core.captionLayout(cap, c.matW, c.matH, c.photoH, c.border, c.bottom)
    : null
  out.push({
    photos: (spec.photos ?? []).length,
    caption: cap ?? null,
    layout: layout ? {
      size: layout.size, y: layout.y, pad: layout.pad, align: layout.align, place: layout.place,
      // the same three x expressions caption_filter() writes into drawtext
      x: layout.align === 'left' ? String(layout.pad)
        : layout.align === 'right' ? `w-text_w-${layout.pad}` : '(w-text_w)/2',
    } : null,
    // every place, on the same mat, so the twin can check the three branches of one function
    places: cap ? ['top', 'center', 'bottom'].map((place) => {
      const one = core.captionLayout({ ...cap, place }, c.matW, c.matH, c.photoH, c.border, c.bottom)
      return { place, y: one.y, size: one.size }
    }) : null,
    switches: {
      depth: core.photoDepth(spec, i), kenBurns: core.photoKenBurns(spec, i), sway: core.photoSway(spec, i),
      ownDepth: core.photoSwitchState(spec, i, 'depth') ?? null,
      ownKenBurns: core.photoSwitchState(spec, i, 'kenBurns') ?? null,
      ownSway: core.photoSwitchState(spec, i, 'sway') ?? null,
    },
  })
}
process.stdout.write(JSON.stringify(out))
