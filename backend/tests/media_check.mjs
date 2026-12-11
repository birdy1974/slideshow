// Driver for test_media_check.py: asks the EDITOR's own code which files a project names, and what
// a relink would write, so both can be compared with the backend's report.
//
//   node --experimental-strip-types media_check.mjs < cases.json
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const check = await import(path.join(here, '..', '..', 'src', 'mediaCheck.ts'))

const out = []
for (const c of JSON.parse(readFileSync(0, 'utf8')).cases) {
  if (c.references) {
    out.push({ references: check.projectReferences(c.project) })
    continue
  }
  // `urlFor` stands in for the editor's stream URL rule; the test only cares that whatever rule the
  // caller owns is the one that ends up in `src`, and that nothing else in the item moved.
  const applied = check.applyRelink(c.project, c.entry, c.candidate, p => `url:${p}`)
  out.push({
    references: check.projectReferences(c.project),
    relink: applied ? { media: applied.media, soundtrack: applied.soundtrack } : null,
    missing: check.missingEntries(c.report || null).length,
  })
}
process.stdout.write(JSON.stringify(out))
