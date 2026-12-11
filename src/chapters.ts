// A6 — named slides and chapters, the browser half of backend/app/chapters.py.
//
// The rule lives twice, once per engine, and must not drift: the editor's ruler draws ticks from
// here while the exporter writes chapter atoms from the Python file, and a tick that sits somewhere
// other than the cut it names is worse than no tick. `backend/tests/test_chapters.py` compares the
// two over a table of projects through `chapters.mjs`.
//
// The times are computed from the timeline the caller already has (`timelineModel` in App.tsx), so
// this module owns only the chapter rule: which slides open a chapter, what it is called, where it
// ends, and which boundaries are too close to be two chapters.

export interface ChapterMark {
  index: number
  start: number
  end: number
  title: string
}

/** Two chapter starts closer together than this collapse into one (mirrors MIN_CHAPTER_SECONDS). */
export const MIN_CHAPTER_SECONDS = 0.25

/** The ffmetadata timebase denominator, kept so a preview and an export agree on the grid. */
export const TIMESCALE = 1000

export interface SlideLike {
  title?: string
  name?: string
  path?: string
  type?: string
  text?: string
  chapter?: boolean
}

const stem = (value: string) => {
  const last = value.split('/').filter(Boolean).pop() || ''
  return last.includes('.') ? last.slice(0, last.lastIndexOf('.')) : last
}

/** What ffmetadata cannot carry: control characters and the field separator. */
const clean = (value: string) => Array.from(value).filter(c => c >= ' ' && c !== '\x7f').join('').replace(/=/g, '-').trim()

/** The name a slide answers to: the person's own, the caption, the file, or its number. */
export function slideTitle (item: SlideLike | null | undefined, index?: number): string {
  const own = clean(String(item?.title || ''))
  if (own) return own
  const kind = String(item?.type || '')
  if (kind === 'title' || kind === 'collage') {
    const caption = clean(String(item?.text || ''))
    if (caption) return caption
  }
  const named = stem(clean(String(item?.name || '')))
  if (named) return named
  const path = stem(clean(String(item?.path || '')))
  if (path) return path
  return index == null ? 'Slide' : `Slide ${index + 1}`
}

/**
 * Where the chapters are, in the finished file's own seconds.
 *
 * `starts` / `durations` are the timeline (see `timelineModel`), not re-derived here. A chapter runs
 * to the next chapter's start and the last one to `total`, so the marks tile the show; a flagged
 * slide with no show left, or within MIN_CHAPTER_SECONDS of the chapter before it, is dropped.
 */
export function chapterMarks (
  items: SlideLike[] | null | undefined,
  starts: number[],
  durations: number[],
  total?: number,
): ChapterMark[] {
  const list = Array.isArray(items) ? items : []
  const endOfShow = total != null ? Number(total) : durations.reduce((sum, d) => sum + Number(d || 0), 0)
  const marks: ChapterMark[] = []
  list.forEach((item, index) => {
    if (!item || typeof item !== 'object' || !item.chapter) return
    const start = Math.round((index < starts.length ? Number(starts[index]) : endOfShow) * 1000) / 1000
    // a chapter needs something to contain, exactly as in backend/app/chapters.py: a flag within
    // MIN_CHAPTER_SECONDS of the end would be an empty chapter, and FFmpeg silently grows the
    // chapter before it instead of refusing the document
    if (endOfShow - start < MIN_CHAPTER_SECONDS - 1e-6) return
    if (marks.length && start - marks[marks.length - 1].start < MIN_CHAPTER_SECONDS) return
    marks.push({ index, start, end: 0, title: slideTitle(item, index) })
  })
  marks.forEach((mark, position) => {
    mark.end = position + 1 < marks.length ? marks[position + 1].start : Math.round(endOfShow * 1000) / 1000
  })
  return marks
}

/** The timeline's chapter marks, from the same model the ruler is drawn from. */
export function chaptersOf (
  items: SlideLike[] | null | undefined,
  timeline: { starts: number[], durations: number[], total: number },
): ChapterMark[] {
  return chapterMarks(items, timeline.starts, timeline.durations, timeline.total)
}

/** Which chapter a moment of the show falls in — the player's "now playing", and the ruler's label. */
export function chapterAt (marks: ChapterMark[], seconds: number): ChapterMark | null {
  let hit: ChapterMark | null = null
  for (const mark of marks) if (seconds >= mark.start - 1e-6) hit = mark
  return hit
}

/** `1:07` / `1:02:11` for chapter lengths and the ruler's tooltip. */
export function formatChapterTime (seconds: number): string {
  const whole = Math.max(0, Math.round(Number(seconds) || 0))
  const h = Math.floor(whole / 3600)
  const m = Math.floor((whole % 3600) / 60)
  const s = whole % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`
}

/** How many chapters this project would export — the count the toolbar badge shows. */
export function chapterCount (items: SlideLike[] | null | undefined): number {
  return (Array.isArray(items) ? items : []).filter(item => item && item.chapter).length
}
