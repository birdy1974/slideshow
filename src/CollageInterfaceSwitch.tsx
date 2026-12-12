import { LayoutGrid, ListVideo } from 'lucide-react'
import { useSyncExternalStore } from 'react'
import type { ComponentType } from 'react'
import { BUILD_STAMP, readBuildRevision, subscribeBuildRevision } from './buildStamp'

/** Which collage editor is on screen. One word for each, because two popups that each describe the
 *  other in their own words is how a switch ends up labelled something nobody would click. */
export type CollageInterface = 'original' | 'bars'

const SIDE: Record<CollageInterface, { name: string, icon: ComponentType<{ size?: number }> }> = {
  original: { name: 'Original', icon: LayoutGrid },
  bars: { name: 'Bars', icon: ListVideo },
}

/** What each side *is*, in the sentence the tooltip makes from it. */
const BLURB: Record<CollageInterface, string> = {
  original: 'the interface the app has always had — the preview, with every setting in the column beside it',
  bars: "the second interface — the photo strip and one timing bar per photo under the preview, the picked photo's settings on the right",
}

/** The side you are NOT on, in the imperative. The pill used to read `Original | Bars`, and a
 *  highlighted word next to a dim one is the exact shape of a status indicator: three reports said
 *  the switch could not be found, and none of them said where they had looked for it. A label that
 *  starts with a verb is a button. */
const ENTER_SHORT: Record<CollageInterface, string> = {
  original: 'Open original',
  bars: 'Open with bars',
}
const ENTER_LONG: Record<CollageInterface, string> = {
  original: 'Open this collage in the original editor',
  bars: 'Open this collage with the timing bars',
}

const SHARED = ' Nothing is saved twice: both editors write the same slide.'

/** The header pill. Both editors render this one, so the way across cannot exist in one and be
 *  worded differently in the other. `onSwitch` is the callback that leaves *this* editor and opens
 *  the other; absent, nothing is drawn (an editor that has no counterpart to reach). */
export function CollageInterfaceSwitch({ current, onSwitch }: {
  current: CollageInterface
  onSwitch?: () => void
}) {
  if (!onSwitch) return null
  return (
    <div className="frame-layout-toggle editor-switch" role="group" aria-label="Collage interface">
      {(['original', 'bars'] as CollageInterface[]).map(key => {
        const Icon = SIDE[key].icon
        const live = key === current
        return <button type="button" key={key} className={live ? 'active' : ''}
                       aria-disabled={live || undefined} onClick={live ? undefined : onSwitch}
                       title={live ? `The interface you are in — ${BLURB[key]}.`
                                   : `Open this same collage in ${BLURB[key]}.${SHARED}`}>
          <Icon size={14}/><span>{live ? SIDE[key].name : ENTER_SHORT[key]}</span>
        </button>
      })}
    </div>
  )
}

/** The footer sentence. The header is a 60px bar that already carries a title, a status line, a
 *  layout toggle and two buttons, and a control that only exists there is a control that disappears
 *  with the width. This is the same jump, spelled out, in the row the eye reaches when it is done
 *  looking for it. */
export function CollageInterfaceAction({ current, onSwitch }: {
  current: CollageInterface
  onSwitch?: () => void
}) {
  if (!onSwitch) return null
  const other: CollageInterface = current === 'bars' ? 'original' : 'bars'
  return (
    <button type="button" className="btn ghost small editor-switch-action" onClick={onSwitch}
            title={`Close this editor and open the same collage in ${BLURB[other]}.${SHARED}`}>
      {ENTER_LONG[other]}
    </button>
  )
}

/** The footer's identity line: `built 2026-12-12 16:40 · 114f4f3a2b9c`.
 *
 *  Both halves answer one question — *is what I am looking at what I think I am looking at* — and
 *  they answer it differently, which is why both are here. The stamp is when the bundle in this tab
 *  was compiled; the revision is what commit the backend beside it was built from. A container that
 *  was published hours ago, a browser tab that survived a deploy, and an image that was never pulled
 *  all produce the same "I cannot find the button" report, and these two strings tell them apart. */
export function CollageBuildNote() {
  const revision = useSyncExternalStore(subscribeBuildRevision, readBuildRevision, readBuildRevision)
  return (
    <span className="editor-build" title={`this bundle was built ${BUILD_STAMP}${revision
      ? ` · the backend is running commit ${revision}` : ' · the backend has not reported its revision'}`}>
      built {BUILD_STAMP}{revision ? ` · ${revision}` : ''}
    </span>
  )
}
