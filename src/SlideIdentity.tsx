// A6 — what a slide is called, and whether it opens a chapter.
//
// The storyline row already shows the file's name, which is a fine label for a photo and a useless
// one for a 40-minute family show you want to skip through: "IMG_0042.jpg" is not a chapter. This is
// the small editor for the two optional fields `backend/app/chapters.py` reads — `title` (what the
// slide is called, in the row, in the render log, and on the exported chapter) and `chapter` (flag
// this slide as the start of one).
//
// Both stay *unwritten* when they mean the default: an empty name deletes the field instead of
// storing "", and an unflagged slide stores nothing. A project nobody renamed therefore saves and
// renders exactly as it did before A6.
import { Bookmark } from 'lucide-react'
import { slideTitle } from './chapters'
import type { MediaItem } from './mediaItem'

export function SlideIdentity ({ item, index, onPatch }: {
  item: MediaItem
  index: number
  onPatch: (change: Partial<MediaItem>) => void
}) {
  const fallback = slideTitle(item, index)
  const chaptered = Boolean(item.chapter)
  return <div className="slide-identity">
    <input
      className={`slide-name ${item.title ? 'named' : ''}`}
      value={item.title || ''}
      placeholder={fallback}
      aria-label={`Name of slide ${index + 1}`}
      title={item.title
        ? 'Rename this slide — shown in the storyline, the render log and the exported chapters'
        : `This slide is called “${fallback}” after its file. Name it to change that.`}
      onChange={event => {
        const value = event.target.value
        onPatch({ title: value.trim() ? value : undefined })
      }}
      onBlur={event => {
        // committing whitespace to the project would be a name the exporter has to clean anyway
        if (!String(event.target.value).trim()) onPatch({ title: undefined })
      }}
      onMouseDown={event => event.stopPropagation()}
      onPointerDown={event => event.stopPropagation()}
      onClick={event => event.stopPropagation()}
      onDoubleClick={event => event.stopPropagation()}
    />
    <button type="button"
      className={`chapter-flag ${chaptered ? 'on' : ''}`}
      aria-pressed={chaptered}
      aria-label={chaptered ? `Chapter starts at slide ${index + 1}` : `Start a chapter at slide ${index + 1}`}
      title={chaptered
        ? 'A chapter starts here — the exported file gets a chapter marker with this name'
        : 'Start a chapter here (the exported MP4 gets chapter markers)'}
      onClick={event => { event.stopPropagation(); onPatch({ chapter: chaptered ? undefined : true }) }}>
      <Bookmark size={13} />
    </button>
  </div>
}
