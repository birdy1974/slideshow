// A8 — the missing-media pre-flight, as the browser sees it.
//
// The backend (`backend/app/diagnostics.py`, `media_report`) is the one that can see the files, so
// it answers *what* is missing and *where* it probably went. This module owns the two halves the
// browser cannot delegate:
//
//   · `projectReferences` walks a project for its file references — the same walk, in the same
//     order, over the same three shapes (an item's own file, a collage's photos and background, the
//     soundtrack's tracks). It is the twin of `project_references` in diagnostics.py, and the twin
//     test (`backend/tests/media_check.mjs`) compares the two on the same projects: a report whose
//     numbering disagrees with the project on screen would relink the wrong slide.
//   · `applyRelink` writes a chosen candidate back into the project. Nothing else is touched: the
//     photo keeps its timing, its crop, its caption and its place in the story, because the person
//     moved a volume, they did not restyle the show.
//
// `bytes` / `modified` are remembered on the reference because FotoMagico's rule — name *plus* size
// *plus* time — needs the project to keep what it saw when the file was picked. They are written
// when a file is added from the library and refreshed on relink, and nothing reads them at render
// time, so an untouched project is unaffected.
import type { CollageSpec } from './collageCore'

export type MediaCandidate = {
  path: string
  root: string
  name: string
  size: number
  modified: number
  /** The engine's own verdict: name, size and time all match, so this is the file and not a namesake. */
  same: boolean
}

export type MediaEntry = {
  slide: number | null
  item: string
  photo: string | null
  kind: string
  path: string
  ok: boolean
  reason: string
  candidates: MediaCandidate[]
}

export type MediaReport = {
  checked: number
  missing: number
  recoverable: number
  entries: MediaEntry[]
  mounts: Record<string, { path: string, mounted: boolean }>
  /** How many library entries the backend read looking for the missing names. */
  searched: number
  truncated: boolean
}

/** One file the project needs, and where in the project it is written. */
export type MediaReference = {
  slide: number | null
  item: string
  photo: string | null
  kind: string
  path: string
  name: string
  bytes: number | null
  modified: number | null
}

type Dict = Record<string, any>

const fileStem = (path: string) => (path || '').split(/[\\/]/).filter(Boolean).pop() || ''

/** The reference walk, mirroring `project_references` in backend/app/diagnostics.py. */
export function projectReferences (project: Dict): MediaReference[] {
  const refs: MediaReference[] = []
  const add = (slide: number | null, item: string, photo: string | null, kind: string, source: Dict) => {
    const path = String(source?.path || '').replace(/\\/g, '/')
    if (!path) return
    const bytes = source.bytes ?? source.size
    const modified = source.modified ?? source.mtime
    refs.push({
      slide, item, photo, kind, path,
      name: String(source.name || ''),
      bytes: Number.isFinite(Number(bytes)) ? Number(bytes) : null,
      modified: Number.isFinite(Number(modified)) ? Number(modified) : null,
    })
  }
  const media: Dict[] = Array.isArray(project?.media) ? project.media : []
  media.forEach((item, index) => {
    if (!item || typeof item !== 'object') return
    const label = String(item.name || `slide ${index + 1}`)
    const isCollage = !!(item.collage && typeof item.collage === 'object') || item.type === 'collage'
    if (isCollage) {
      const raw: Dict = (item.collage && typeof item.collage === 'object') ? item.collage : item
      for (const photo of (raw.photos || []) as Dict[]) {
        if (photo && typeof photo === 'object') add(index + 1, label, String(photo.name || photo.path || ''), 'collage photo', photo)
      }
      const background = String(raw.backgroundImage || '')
      if (background) add(index + 1, label, 'background', 'background picture', { path: background, name: '' })
      const framed = String(item.frameBackgroundImage || '')
      if (framed && framed !== background) add(index + 1, label, 'frame background', 'background picture', { path: framed, name: '' })
      return
    }
    if (item.type === 'title') {
      // a text frame can still sit on a picture, and the renderer opens that file like any other
      const framed = String(item.frameBackgroundImage || '')
      if (framed) add(index + 1, label, 'background', 'background picture', { path: framed, name: '' })
      return
    }
    add(index + 1, label, null, item.type === 'video' ? 'movie' : 'photo', item)
  })
  const tracks = ((project?.soundtrack || {}).tracks || []) as Dict[]
  for (const track of tracks) {
    if (track && typeof track === 'object') add(null, 'Soundtrack', null, 'music', track)
  }
  return refs
}

/** Which written field a report entry came from, so a relink can put the new path back there. */
export function referenceFor (project: Dict, entry: MediaEntry): MediaReference | null {
  return projectReferences(project).find(ref =>
    ref.slide === entry.slide && ref.photo === entry.photo && ref.path === entry.path) || null
}

/**
 * Write a candidate back into the project.
 *
 * Returns a new `media` / `soundtrack` pair, with only the one reference changed: `path`, the
 * display `name` when the item kept the filename, the stream `src` (via the caller's own URL rule,
 * because that is what the editor already uses), and the `bytes` / `modified` the check just read,
 * so the next pre-flight starts with fresh memory instead of the old one.
 */
export function applyRelink (
  project: Dict,
  entry: MediaEntry,
  candidate: MediaCandidate,
  urlFor: (path: string) => string,
): { media: Dict[], soundtrack: Dict } | null {
  const name = fileStem(candidate.path)
  let touched = false
  const patch = (source: Dict) => ({
    ...source,
    path: candidate.path,
    ...(source.name ? { name } : {}),
    ...(source.src ? { src: urlFor(candidate.path) } : {}),
    bytes: candidate.size,
    modified: candidate.modified,
  })
  const media = (Array.isArray(project?.media) ? project.media : []).map((item: Dict, index: number) => {
    if (!item || typeof item !== 'object') return item
    if (entry.slide !== index + 1) return item
    if (item.collage && typeof item.collage === 'object') {
      if (entry.photo === 'frame background') {
        // the slide's own background picture, kept beside the collage's — the renderer opens both
        if (String(item.frameBackgroundImage || '').replace(/\\/g, '/') !== entry.path) return item
        touched = true
        return { ...item, frameBackgroundImage: candidate.path }
      }
      const photos = (item.collage.photos || []) as Dict[]
      let hit = false
      const next = photos.map((photo: Dict) => {
        const isIt = entry.photo === 'background'
          ? false
          : String(photo?.path || '').replace(/\\/g, '/') === entry.path
        if (!isIt) return photo
        hit = true
        return patch(photo)
      })
      if (entry.photo === 'background' && String(item.collage.backgroundImage || '') === entry.path) {
        touched = true
        return { ...item, collage: { ...item.collage, backgroundImage: candidate.path } }
      }
      if (hit) {
        touched = true
        return { ...item, collage: { ...item.collage, photos: next } as CollageSpec }
      }
      return item
    }
    if (entry.photo !== null) {
      // a text frame's own background picture: the field the renderer opens for a title slide
      if (String(item.frameBackgroundImage || '').replace(/\\/g, '/') === entry.path) {
        touched = true
        return { ...item, frameBackgroundImage: candidate.path }
      }
      return item
    }
    if (String(item.path || '').replace(/\\/g, '/') !== entry.path) return item
    touched = true
    return patch(item)
  })
  if (!touched) return null
  const tracks = (((project || {}).soundtrack || {}).tracks || []) as Dict[]
  const soundtrack = { ...((project || {}).soundtrack || {}) }
  if (entry.slide === null) {
    soundtrack.tracks = tracks.map((track: Dict) => {
      if (String(track?.path || '').replace(/\\/g, '/') !== entry.path) return track
      return patch(track)
    })
  }
  return { media, soundtrack }
}

/** Ask the backend about the project as it stands right now. */
export async function checkMedia (project: Dict, signal?: AbortSignal): Promise<MediaReport> {
  const response = await fetch('/api/media/check', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ media: project.media || [], soundtrack: project.soundtrack || {} }),
    signal,
  })
  if (!response.ok) {
    throw new Error(`The media check failed (${response.status})`)
  }
  const data = await response.json()
  return {
    checked: Number(data.checked || 0),
    missing: Number(data.missing || 0),
    recoverable: Number(data.recoverable || 0),
    entries: (data.entries || []) as MediaEntry[],
    mounts: (data.mounts || {}) as MediaReport['mounts'],
    searched: Number(data.searched || 0),
    truncated: !!data.truncated,
  }
}

/** The footer badge's whole question, in one number: what a render would trip over. */
export function missingEntries (report: MediaReport | null): MediaEntry[] {
  if (!report) return []
  return report.entries.filter(entry => !entry.ok)
}

export function unmountedRoots (report: MediaReport | null): string[] {
  if (!report) return []
  return Object.entries(report.mounts).filter(([, m]) => !m.mounted).map(([key]) => `/${key}`)
}

export function formatBytes (bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1 }
  return `${value >= 10 || unit === 0 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`
}

export function formatWhen (seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return 'unknown date'
  const date = new Date(seconds * 1000)
  return Number.isNaN(date.getTime()) ? 'unknown date' : date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}
