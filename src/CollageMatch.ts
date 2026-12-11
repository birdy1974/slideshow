// Copy one photo's authored decisions onto others — FotoMagico's Match / Copy geometry,
// Copy effects, and "same transition as previous", which are how a show gets consistent
// without a person typing the same six numbers twelve times.
//
// This is deliberately *not* a new kind of stored value. FotoMagico's copy is a paste: the
// numbers are written into the target layer and then belong to it. That is what this app's
// cascade needs too, because the alternative — a reference — would make a matched photo change
// when its source is re-rolled, and a person who has just said "make this one like that one"
// does not want them to stay coupled by an invisible thread. So `applyMatch` returns photos
// with the fields copied and nothing else: no `matchedTo`, no sync, no bookkeeping.
//
// The groups exist because the things a person wants to copy are separable: "same look,
// different timing" is a common note and "everything the same" is a rare one. The field names
// are the ones `normalizeCollage` (and its twin `normalize_collage` in the backend) accept, so
// whatever is copied here survives the save — there is a test for exactly that, because a group
// that names a field the validator drops copies nothing at all and looks like a bug in the
// button.
import type { CollagePhoto, CollageSpec } from './collageCore'

/** The one rule this module borrows from `collageCore`, spelled out rather than imported:
 *  `tests/collage_match.mjs` drives this file through Node, which cannot resolve the
 *  extensionless specifiers the app's bundler writes — so this module has no runtime imports.
 *  The rule is `photoLocked()`'s body and nothing more; `test_a_locked_photo_refuses_the_match`
 *  is what keeps the two from drifting. */
const isLocked = (spec: CollageSpec, i: number): boolean => spec.photos?.[i]?.locked === true

export type MatchCategory = 'look' | 'geometry' | 'timing' | 'motion' | 'effects' | 'everything'

export interface MatchGroup {
  id: MatchCategory
  label: string
  hint: string
  /** The photo fields this group carries. `undefined` means "not authored", and copying an
   *  unauthored field has to *clear* the target's, or the source's look survives as a ghost. */
  fields: readonly (keyof CollagePhoto)[]
}

/** The look: the colour of the picture, and the crop that decides which part of it shows. */
const LOOK = ['filter', 'filterAmount', 'filterAdjust', 'crop'] as const
/** Where it sits and how big it is: the mat's own geometry, not the animation's. */
const GEOMETRY = ['size', 'shape', 'cx', 'cy', 'w', 'rot', 'frame'] as const
/** When it arrives, how long it stays, and the shape of both ends. */
const TIMING = ['delay', 'at', 'land', 'leave', 'until', 'anim', 'animLock', 'animDir', 'animSpeed',
  'exit', 'curve', 'moveIn', 'moveEnd'] as const
/** What it does once it has landed — including the authored finish state and the fix point. */
const MOTION = ['motion', 'motionAmount', 'motionDuration', 'moveX', 'moveY', 'turnTo', 'zoomTo',
  'fx', 'fy', 'endX', 'endY', 'endZoom', 'endRotate', 'lookAnim'] as const
/** The three pile-wide effects, answered for the photo, plus its own caption and opacity. */
const EFFECTS = ['depth', 'kenBurns', 'sway', 'opacity', 'caption'] as const

export const MATCH_GROUPS: MatchGroup[] = [
  { id: 'look', label: 'Look', hint: 'Colour, filters and the crop — the picture itself, not where it sits', fields: LOOK },
  { id: 'geometry', label: 'Geometry', hint: 'Size, shape, tilt, spot and frame: what FotoMagico’s Copy Geometry copies', fields: GEOMETRY },
  { id: 'timing', label: 'Timing', hint: 'Arrival, window and departure — the same life, at its own delay', fields: TIMING },
  { id: 'motion', label: 'Motion', hint: 'The idle motion, its end state and the point it is aimed at', fields: MOTION },
  { id: 'effects', label: 'Effects', hint: 'Depth, Ken Burns, sway, opacity and the caption line', fields: EFFECTS },
  { id: 'everything', label: 'Everything', hint: 'All five groups at once — a duplicate that keeps its own place in the pile', fields: [...LOOK, ...GEOMETRY, ...TIMING, ...MOTION, ...EFFECTS] },
]

/** The fields a group carries, and only those: identity (`path`, `name`, `slot`) and the
 *  editor's own flags (`locked`, `hidden`, the mirror) are never copied by a match. */
export function matchFields (category: MatchCategory): readonly (keyof CollagePhoto)[] {
  return MATCH_GROUPS.find(g => g.id === category)?.fields ?? []
}

/**
 * Copy photo `from` onto each photo in `targets`, category by category.
 *
 * Returns the new `photos` array, or the same array reference when nothing would change — so
 * a caller can skip the write, and the timing bars do not rebuild for a click that did nothing.
 * A locked photo is refused: the lock exists precisely so a group edit cannot reach a photo the
 * person has finished. An unauthored field is *removed* from the target, because copying a
 * decision the source does not have means clearing it.
 */
export function applyMatch (spec: CollageSpec, from: number, targets: number[], category: MatchCategory): CollagePhoto[] | null {
  const photos = spec.photos ?? []
  const source = photos[from]
  const fields = matchFields(category)
  if (!source || !fields.length) return null
  const hits = targets.filter(i => i !== from && photos[i] && !isLocked(spec, i))
  if (!hits.length) return null
  const next = photos.map((photo, i) => {
    if (!hits.includes(i)) return photo
    const copy: CollagePhoto = { ...photo }
    for (const key of fields) {
      if (source[key] === undefined) delete copy[key]
      else (copy as unknown as Record<string, unknown>)[key] = source[key]
    }
    return copy
  })
  return next
}

/** Which categories would actually change anything, so the picker can grey out the ones that
 *  would be a no-op rather than letting a person press a button that does nothing. */
export function matchDifferences (spec: CollageSpec, from: number, targets: number[]): Record<MatchCategory, number> {
  const photos = spec.photos ?? []
  const source = photos[from]
  const out = {} as Record<MatchCategory, number>
  for (const group of MATCH_GROUPS) {
    let n = 0
    for (const i of targets) {
      if (!source || i === from || !photos[i] || isLocked(spec, i)) continue
      for (const key of group.fields) {
        if (JSON.stringify(source[key]) !== JSON.stringify(photos[i][key])) n++
      }
    }
    out[group.id] = n
  }
  return out
}

/** The slide-wide half: "same transition as the slide before this one". FotoMagico's Copy
 *  Effect crosses slides, and the per-slide transition is the one decision on a storyline
 *  that people want to repeat down a run of pictures. */
export const TRANSITION_FIELDS = ['transition', 'transitionTime', 'transitionEasing', 'transitionParams', 'transitionReverse'] as const
export type TransitionCarrier = { [key: string]: unknown }

/** The transition fields of `from`, ready to patch onto the slide being edited. `undefined`
 *  values are included deliberately: `livePatch` treats them as clears, and a slide with no
 *  authored easing should not keep the one it had. */
export function transitionOf (from: TransitionCarrier | null | undefined): Record<string, unknown> | null {
  if (!from) return null
  const out: Record<string, unknown> = {}
  for (const key of TRANSITION_FIELDS) out[key] = from[key]
  return out
}

/** Which photos a match reads from and writes to — the picker's rule, separated from the copy
 *  itself because it is the one part that can destroy the wrong photo.
 *
 *  The default source is the photo the panel is about, so "Match" reads as *this photo's look,
 *  onto the others*. The targets are the current multi-selection when there is more than one
 *  (a group edit, which is what the selection means everywhere else in this app) and every other
 *  photo when there is not. A photo never targets itself, and `group` says which of the two the
 *  caller got, so the card can say "onto your 3 selected photos" instead of guessing.
 *
 *  A locked target stays in the scope: refusing it is `applyMatch`'s job, and leaving it out
 *  here would make the button read "nothing to copy" for a photo that merely has a padlock on it.
 */
export function matchScope (total: number, lead: number | null, selected: number[] = [], picked: number | null = null):
  { from: number; targets: number[]; group: boolean } {
  const all = Array.from({ length: Math.max(0, total) }, (_v, i) => i)
  const from = picked !== null && picked >= 0 && picked < total ? picked : (lead ?? 0)
  const chosen = selected.filter(i => i !== from && i >= 0 && i < total)
  if (chosen.length > 1) return { from, targets: chosen, group: true }
  return { from, targets: all.filter(i => i !== from), group: false }
}
