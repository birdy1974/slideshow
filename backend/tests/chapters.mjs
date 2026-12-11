// Driver for test_chapters.py: asks the EDITOR's own chapter rule (src/chapters.ts) what the same
// project's chapters are, so the two halves of A6 can be compared case by case.
//
//   node --experimental-strip-types chapters.mjs < cases.json
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const chapters = await import(path.join(here, '..', '..', 'src', 'chapters.ts'))

const out = []
for (const c of JSON.parse(readFileSync(0, 'utf8')).cases) {
  if (c.title != null) {
    out.push({ title: chapters.slideTitle(c.item, c.index) })
    continue
  }
  if (c.at != null) {
    out.push({ at: chapters.chapterAt(chapters.chapterMarks(c.media, c.starts, c.durations, c.total), c.at)?.title ?? null })
    continue
  }
  const marks = chapters.chapterMarks(c.media, c.starts, c.durations, c.total)
  out.push({
    marks,
    // what the exporter would hand FFmpeg, recomputed here so the tick positions and the atoms in
    // the file are known to come from one rule
    atoms: marks.map(m => ({ start: Math.round(m.start * chapters.TIMESCALE), end: Math.round(m.end * chapters.TIMESCALE), title: m.title })),
    count: chapters.chapterCount(c.media),
    clock: chapters.formatChapterTime(marks.reduce((longest, m) => Math.max(longest, m.end - m.start), 0)),
  })
}
process.stdout.write(JSON.stringify(out))
