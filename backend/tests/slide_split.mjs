// A5 — the split planner, run with the TypeScript the app ships.
//
// The test that matters here is not in this file: it is the Python side re-normalising the two
// photo lists and reading their windows back with `app.collage`. This driver only hands over what
// `slideSplit.ts` decided and what it wrote, un-normalised, so the two engines can be compared on
// the same cut.
//
//   node --experimental-strip-types slide_split.mjs < cases.json
//
//   {cases: [ {spec, at, total?}            — split a real collage at `at` seconds
//           | {windows, total, at, photos?} — split bare window numbers (the pure rules) ]}
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const core = await import(path.join(here, '..', '..', 'src', 'collageCore.ts'))
const split = await import(path.join(here, '..', '..', 'src', 'slideSplit.ts'))

const out = []
for (const c of JSON.parse(readFileSync(0, 'utf8')).cases) {
  if (c.windows) {
    const plan = split.planSplit(c.windows, c.total, c.at, c.min ?? 0.2)
    const halves = c.photos ? split.applySplitPlan(c.photos, plan) : { left: null, right: null }
    out.push({ cut: plan.cut, moved: plan.moved, impossible: plan.impossible, left: halves.left, right: halves.right })
    continue
  }
  const spec = core.normalizeCollage(c.spec) ?? { photos: [] }
  const photos = spec.photos ?? []
  // a switched-off photo has no window to clip, and the planner is told so with null
  const windows = photos.map((_p, i) => core.photoHidden(spec, i) ? null : core.photoWindow(spec, i))
  const total = c.total ?? core.lastPhotoGone(spec)
  const plan = split.planSplit(windows, total, c.at, c.min ?? 0.2)
  const halves = split.applySplitPlan(photos, plan)
  out.push({
    cut: plan.cut, moved: plan.moved, shift: plan.shift, impossible: plan.impossible, total,
    windows, plan,
    // un-normalised: the fields the split wrote, as the item would store them
    left: halves.left, right: halves.right,
  })
}
process.stdout.write(JSON.stringify(out))
