// A4 — the Match card, shared by both collage popups.
//
// FotoMagico's stage has four copy commands, and the reason there is more than one is that the
// things worth copying are separable: "same look, different timing" is an ordinary note to make
// about a pile of photos, while "everything identical" almost never is. So this is one card with
// five buttons, and the number on each button is what it would actually change — a press that
// would do nothing is a disabled button rather than a surprise.
//
// It lives in its own file so the two editors cannot drift apart: the old popup and the V2 panel
// lay themselves out differently, but a match means the same thing in both, and the one place it
// is written is here.
import { useMemo, useState } from 'react'
import { Route } from 'lucide-react'
import type { CollagePhoto, CollageSpec } from './collageCore'
import { MATCH_GROUPS, applyMatch, matchDifferences, matchScope, transitionOf, type MatchCategory } from './CollageMatch'

export interface CollageMatchPanelProps {
  /** The spec as it renders, for the counts on the buttons. */
  spec: CollageSpec
  /** The photo the surrounding panel is about: the default source of the copy. */
  lead: number | null
  /** The current multi-selection. Match onto these when there is more than one, instead of onto
   *  every other photo in the pile. */
  selected?: number[]
  /** The live spec at the moment of the click. A popup that batches writes has to answer from the
   *  last write in the burst rather than from a prop React has not re-rendered yet. */
  resolveSpec?: () => CollageSpec
  /** Hand the copied photos back to the editor's own write path. */
  onWrite: (photos: CollagePhoto[]) => void
  /** The slide before this one, for "same transition as previous". Absent = no button. */
  getPreviousItem?: () => Record<string, unknown> | null
  /** Write to the slide (the transition half of the card). Absent = no button. */
  onPatch?: (change: Record<string, unknown>) => void
  className?: string
}

export function CollageMatchPanel({
  spec, lead, selected = [], resolveSpec = () => spec, onWrite, getPreviousItem, onPatch, className = '',
}: CollageMatchPanelProps) {
  // The source is state, not stored data: a match is a paste, and what lands on the targets
  // belongs to them from then on. Nothing remembers where it came from, so re-rolling the source
  // cannot reach back and change a photo someone already finished.
  const [picked, setPicked] = useState<number | null>(null)
  const photos = spec.photos ?? []
  // the rule lives in CollageMatch.ts next to the copy, where a test can reach it: picking the
  // wrong targets is the one mistake here that destroys someone's work
  const { from, targets, group } = matchScope(photos.length, lead, selected, picked)
  const signature = `${from}|${targets.join(',')}`
  // Hooks first, always: the card can have nothing to offer (a one-photo pile, a spec that lost
  // its photos) and returning before this would change how many hooks the next render sees.
  const diffs = useMemo<Record<string, number>>(() => (photos.length > 1 ? matchDifferences(spec, from, targets) : {}),
    [spec, signature, photos.length])
  if (photos.length < 2 || !targets.length) return null
  const label = (i: number) => `photo ${i + 1}${photos[i]?.name ? ` · ${String(photos[i].name).split('/').pop()}` : ''}`
  const onto = group ? `your ${targets.length} selected photo${targets.length === 1 ? '' : 's'}`
    : `the other ${targets.length} photo${targets.length === 1 ? '' : 's'}`
  return <div className={`collage-match ${className}`}>
    <span className="collage-match-lab">Match</span>
    <label title="Copy FROM this photo">
      <small>from</small>
      <select value={from} onChange={event => setPicked(Number(event.target.value))}>
        {photos.map((_p, i) => <option key={i} value={i}>{label(i)}</option>)}
      </select>
    </label>
    <div className="collage-match-cards">
      {MATCH_GROUPS.map(entry => <button type="button" key={entry.id} disabled={!diffs[entry.id]}
        title={diffs[entry.id]
          ? `${entry.hint} — ${diffs[entry.id]} field${diffs[entry.id] === 1 ? '' : 's'} would change on ${targets.length} photo${targets.length === 1 ? '' : 's'}`
          : `${entry.label}: nothing to copy, these photos already agree`}
        onClick={() => { const next = applyMatch(resolveSpec(), from, targets, entry.id as MatchCategory); if (next) onWrite(next) }}>
        {entry.label}{diffs[entry.id] ? ` · ${diffs[entry.id]}` : ''}</button>)}
    </div>
    <small className="collage-match-note">Onto {onto} — a paste, not a link: a re-roll of the source cannot change what was copied here, and a locked photo takes nothing.</small>
    {getPreviousItem && onPatch && <button type="button" className="btn ghost small collage-match-prev"
      title="Take this slide's transition, its length, its easing and its parameters from the slide before it"
      onClick={() => { const change = transitionOf(getPreviousItem()); if (change) onPatch(change) }}>
      <Route size={12}/> Same transition as previous</button>}
  </div>
}
