// Driver for test_collage_match.py: asks the EDITOR's own code what a Match would write, so the
// field groups can be compared with what the backend's validator is willing to keep.
//
//   node --experimental-strip-types collage_match.mjs < cases.json
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const core = await import(path.join(here, '..', '..', 'src', 'collageCore.ts'))
const match = await import(path.join(here, '..', '..', 'src', 'CollageMatch.ts'))

const out = []
for (const c of JSON.parse(readFileSync(0, 'utf8')).cases) {
  // the slide-level half needs no collage spec at all — it is five fields of a MediaItem
  if (c.transitionFrom !== undefined || c.transitionFrom === null) {
    const from = match.transitionOf(c.transitionFrom)
    // `undefined` is what the app patches to clear a field; JSON has no word for it, so the
    // driver spells the absent ones as null and the test reads them that way.
    out.push({ transition: Object.fromEntries(match.TRANSITION_FIELDS.map(k => [k, from?.[k] ?? null])),
              // the keys of the PATCH, not the keys of the constant: the whole point of the
              // return value is that it writes every field, so an unauthored one is cleared
              // rather than left behind, and a test that read the constant could never see a
              // loop that skipped one.
              keys: from ? Object.keys(from) : [] })
    continue
  }
  if (c.scope) {
    // the picker's rule on its own, with no spec to normalise: which photo is read, which ones
    // are written. Wrong targets are the one mistake here that destroys someone's work.
    out.push(match.matchScope(c.scope.total, c.scope.lead ?? null, c.scope.selected ?? [], c.scope.picked ?? null))
    continue
  }
  const spec = core.normalizeCollage(c.spec) ?? { photos: [] }
  const written = match.applyMatch(spec, c.from ?? 0, c.targets ?? [1], c.category ?? 'everything')
  out.push({
    fields: match.matchFields(c.category ?? 'everything'),
    diffs: match.matchDifferences(spec, c.from ?? 0, c.targets ?? [1]),
    // normalised on the way out, so the caller can see what the save would really keep
    photos: written ? (core.normalizeCollage({ ...spec, photos: written })?.photos ?? null) : null,
    same: written === null,
    // which photo objects the match replaced: a copy must touch the targets and nobody else,
    // so an untouched photo keeps its identity (the editor relies on it to skip a re-render)
    touched: written ? written.map((photo, i) => photo !== spec.photos[i] ? i : -1).filter(i => i >= 0) : [],
    raw: written ?? null,
    // the keys each written photo still HAS, undefined-valued ones included: JSON drops a key
    // whose value is undefined, so a copy that only blanked the field instead of removing it
    // would look clean to `photos`/`raw` and leave the object carrying a dead key
    has: written ? written.map(photo => Object.keys(photo ?? {})) : [],
  })
}
process.stdout.write(JSON.stringify(out))
