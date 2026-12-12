// The second photo-collage interface, alongside the one that shipped.
//
// Same props and the same write protocol as `CollageEditor`, the same `collageCore` maths,
// and a layout built the way the work actually goes: the picture at the top, the photos in
// a row under it, one timing bar per photo in that same order, and the settings of the
// photo you picked beside it. The old popup files a photo's timings under fourteen other
// controls and splits its life across an entrance group, a wait slider and an exit group;
// here a photo's whole life is one line you can drag, and its panel is right there.
//
// Two things are deliberate. The preview is `CollageSlideStage` untouched, so the timing
// promise is about the same pixels the shipped editor shows. And every boundary the bar
// writes is an absolute second the render reads the same way (`photo_window()` in
// `backend/app/collage.py`), snapped to a whole frame of the project's output rate — which
// is what makes the bar's right edge the truth about where the MP4 ends.
import { useCallback, useMemo, useRef, useState } from 'react'
import { ArrowLeftRight, ChevronDown, Clock3, Dice1, Dices, Eye, EyeOff, Frame, ImageIcon, Lock, Pencil, RotateCcw, Shuffle, Trash2, Unlock } from 'lucide-react'
import { AnimPicker } from './AnimPicker'
import { BeatStudioPanel } from './BeatStudioPanel'
// The app's own UI tables and controls, imported rather than re-typed: the labels, the hints and the
// order of every picker in this popup are the ones the shipped editor shows and the render answers to.
import {
  ARRANGEMENT_FAMILIES, ANIM_FAMILY_LABEL, COLLAGE_CAMERAS, COLLAGE_FRAMES, COLLAGE_LAYOUTS,
  COLLAGE_LOOK_ANIMS_UI, COLLAGE_MOTION_GROUPS, COLLAGE_MOTIONS_UI, COLLAGE_SHAPES, COLLAGE_STICKERS,
  CollageSlideStage, CollageGroupHead, ColorSwatchPicker, NumberStepper, animHint, exitLabel, useCollageBeats,
  type AudioTrack,
} from './App'
import { CollageArrangementThumb } from './CollageArrangementThumb'
import { FontPicker } from './FontPicker'
import { CollageTimingBars } from './CollageTimingBars'
import { CollageBuildNote, CollageInterfaceAction, CollageInterfaceSwitch } from './CollageInterfaceSwitch'
import { PopupBackdrop } from './layers'
import { CollageMatchPanel } from './CollageMatchPanel'
import type { BarLane } from './CollageTimingBars'
import { arrivalLabel, authorArrivals, LANE_FPS, beginWrite, fieldEditable, nextSelection, recordWrite } from './CollageLaneMath'
import type { BurstSlot } from './CollageLaneMath'
import type { CollageAnimation, CollageBgFit, CollageCaption, CollageCaptionFull, CollageExit, CollageExitChoice, CollageFrame, CollageFrameShape, CollageLookAnim, CollageMotion, CollagePhoto, CollageSpec, CollageStickers } from './collageCore'
import type { MotionClock } from './textMotionScene'
import {
  ANIM_FAMILIES, COLLAGE_BG_FITS, COLLAGE_EXIT_ROWS, COLLAGE_FRAME_SHAPES,
  CAPTION_DEFAULTS, CAPTION_PLACES, CAPTION_SIZE_MAX, CAPTION_SIZE_MIN, captionFontFamily, COLLAGE_LAYOUTS_ALL, MAX_COLLAGE_PHOTOS, MIN_ENTRANCE_WINDOW, animHasDirection, animLabelOf, arrangementSlots,
  collageTemplate, COLLAGE_TARGET_MOTIONS, COLLAGE_TEMPLATES, exitTotal, freeFromDisplayed,
  MOTION_AMOUNT_MAX, MOTION_AMOUNT_MIN, MOTION_DURATION_MAX, MOVE_RANGE, TURN_RANGE, photoLookAnim, photoMotion, photoSize, photoTurnTo, scaleAllPhotoSizes,
  baseDuration, collageDuration, collageShuffle, defaultDelay, entranceLength, exitChoice,
  exitFlyLength, exitSpeed, hash01, photoAnim, photoDelay, photoFrame, photoHidden,
  cleanCaption, cleanCaptionStyle, photoCaption, photoLand, photoLeave, photoLocked, photoMirror, photoOpacity, photoSwitchState, photoTilt,
  photoUntil, photoEdges, photoCurve, moveSpan, entranceClock,
  photoZoomTo, photoFocus, hasFocus, photoEnd, END_RANGE, END_ZOOM_MIN, END_ZOOM_MAX, END_ROT_MAX,
  ZOOM_RANGE_MIN, ZOOM_RANGE_MAX,
  COLLAGE_CURVES, COLLAGE_CURVE_LABELS, MOVE_DELAY_MAX, type CollageCurve,
} from './collageCore'
import type { MediaItem } from './mediaItem'
import type { TimelinePicture } from './timelinePhotos'

export interface CollageEditorV2Props {
  item: MediaItem
  isNew?: boolean
  stacked?: boolean
  livePatch: (change: Partial<MediaItem>) => void
  onSave: () => void
  onClose: () => void
  onPickPhotos: () => void
  onPickBackground: () => void
  onOpenCaption: () => void
  onReplacePhoto: (index: number) => void
  onEditPhoto?: (index: number) => void
  onEditBackground?: () => void
  /** Every picture already on the storyline, for the background row. */
  timeline?: TimelinePicture[]
  /** A thumbnail for a photo path. Injected, because the media-root rules live with the
   *  app and this popup has no business inventing its own. */
  photoUrl: (photo: { path: string }) => string
  /** The project's output frame rate: every boundary is a whole frame of it. */
  fps?: number
  /** Which interface this popup is, so the head can offer the other one. */
  onSwitchEditor?: () => void
  /** The slide before this one on the storyline, for "same transition as previous". Injected
   *  as a getter because the popup must read the list at the moment of the click, not at the
   *  moment it was opened. */
  getPreviousItem?: () => Record<string, unknown> | null
  /** Halve this slide at the playhead — the same operation the old popup offers, because the
   *  cut is a property of the slide and not of the interface used to look at it. */
  onSplit?: (at: number) => void
  /** The soundtrack rows, the slide's offset into them and whether they loop. Beat sync needs all
   *  three, and it is a setting of the slide rather than of the interface used to reach it. */
  audioTracks?: AudioTrack[]
  holdStart?: number
  audioLoop?: boolean
  /** B8: copy this slide's markers onto every collage slide above it — the studio's own button. */
  onApplyMarkers?: (patch: { beats: number[], beatsOff?: number[] }) => void
}

/**
 * A section of the settings column: the app's own collapsible group (`collage-choices-group` carries
 * the closed state, `CollageGroupHead` renders the head), driven by the popup's open/closed map.
 *
 * It is a module-level component and it takes `open`/`onToggle` as props, and that is not a style
 * preference: declared *inside* `CollageEditorV2`, this was a fresh component identity on every
 * render, so React unmounted the whole subtree and rebuilt it. Every keystroke in the caption field
 * cost a write, a render, and a remount — the input lost focus after each character, which is the
 * "I have to type it one letter at a time" report. Hoisting it makes the panel's inputs ordinary
 * inputs again.
 */
function Section({ id, title, hint, open, onToggle, children }: {
  id: string, title: string, hint?: string, open: Record<string, boolean>, onToggle: (id: string) => void, children: React.ReactNode
}) {
  return <div className={`collage-choices-group${open[id] ? '' : ' closed'}`}>
    <CollageGroupHead id={id} open={!!open[id]} onToggle={onToggle} note={hint}>{title}</CollageGroupHead>
    {open[id] && children}
  </div>
}

/** What each caption look actually does, in the words the render honours: `outline` is the
 *  white halo drawtext fakes with four offset copies, `band` is `box=1:boxborderw=`. */
/** The three places a caption line can take, in the order the panel offers them: the band the mat
 *  was designed for first, then the two that put the line on the picture. Same values as
 *  `CAPTION_PLACES` in `collageCore.ts` — the order is a UI choice, the vocabulary is not. */
const CAPTION_PLACES_UI: Array<[typeof CAPTION_PLACES[number], string, string]> = [
  ['top', 'top', 'across the top of the picture — the line stays clear of the face'],
  ['center', 'center', 'across the middle of the picture'],
  // `bottom` is the label the model uses and the one the chips need to be reversible with, so the
  // hint says what it actually is: the band under the picture, which is what a polaroid caption
  // always was and what every project made before this option had.
  ['bottom', 'bottom', 'in the band under the picture — what a polaroid caption has always been, and the default'],
]

const CAPTION_STYLE_NOTE: Record<'plain' | 'outline' | 'band', string> = {
  plain: 'the colour you picked, straight on the photo',
  outline: 'a white halo behind every letter, for busy pictures',
  band: 'a dark band behind the line, for text over light photos',
}

const NO_TIMELINE: TimelinePicture[] = []

/** The strip's order: a photo's own `slot` when it has one, index otherwise — so a pile
 *  that was never reordered shows what the render composites, and a reorder writes slots
 *  instead of splicing the array (which would move every photo's authored window with it). */
export function orderOf(photos: CollagePhoto[]): number[] {
  const list = photos.map((_, i) => i)
  list.sort((a, b) => {
    const sa = photos[a]?.slot, sb = photos[b]?.slot
    return sa === undefined && sb === undefined ? a - b
      : sa === undefined ? 1 : sb === undefined ? -1 : sa === sb ? a - b : sa - sb
  })
  return list
}

export function CollageEditorV2({
  item, isNew = false, stacked = false, livePatch, onSave, onClose, onPickPhotos, onPickBackground,
  onOpenCaption, onReplacePhoto, onEditPhoto, onEditBackground, timeline = NO_TIMELINE, photoUrl,
  fps = LANE_FPS, onSwitchEditor, getPreviousItem, onSplit,
  audioTracks = [], holdStart = 0, audioLoop = false, onApplyMarkers,
}: CollageEditorV2Props) {
  // The write-ahead burst, shared with the old popup through `CollageLaneMath`: a group
  // edit walks the selection inside one handler, and each patch has to build on the last
  // instead of on the snapshot this render was drawn with.
  const burstRef = useRef<BurstSlot<CollageSpec> | null>(null)
  const incoming: CollageSpec = item.collage ?? { photos: [], layout: 'grid', animation: 'drop', shape: 'native', seed: 1 }
  const opened = beginWrite(burstRef.current, incoming, incoming)
  burstRef.current = opened.slot
  const spec = opened.spec
  const photos = useMemo(() => spec.photos ?? [], [spec])
  const specNow = (): CollageSpec => burstRef.current?.spec ?? spec
  const photosNow = (): CollagePhoto[] => specNow().photos ?? []
  const setSpec = (change: Partial<CollageSpec>) => {
    const written = recordWrite(burstRef.current ?? opened.slot, incoming, { ...specNow(), ...change })
    burstRef.current = written.slot
    livePatch({ collage: written.spec })
  }
  /** One photo's field, written to every checked photo — except a locked one, which is the
   *  whole point of the lock. `undefined` removes the field, so the photo inherits again.
   *
   *  Whether a write survives the lock is `fieldEditable()`'s answer, not this function's: the rule
   *  lives there (with its own driver cases) so the two writers here cannot drift, and so the
   *  exemption the lock depends on — the `locked` key always gets through, or the button that locked
   *  a photo is the only way out and there is no way out — is tested as a value rather than as prose.
   */
  const setField = (index: number, key: keyof CollagePhoto, value: unknown) => {
    const targets = selected.includes(index) && selected.length > 1 ? selected : [index]
    const list = photosNow()
    const group = targets.length > 1
    setSpec({
      photos: list.map((p, i) => {
        if (!targets.includes(i) || !fieldEditable({ locked: photoLocked({ photos: list } as CollageSpec, i), group, key })) return p
        const next: CollagePhoto = { ...p }
        if (value === undefined || value === '' || value === false) delete next[key]
        else (next as unknown as Record<string, unknown>)[key] = value
        return next
      }),
    })
  }
  /** One of the three pile-wide effects, answered for this photo alone. `undefined` means
   *  "inherit the pile", `false` means "off even though the pile is on" — so unlike every
   *  other field here, a false has to be *written*, and `setField` deletes falsy values. */
  const setSwitch = (index: number, key: 'depth' | 'kenBurns' | 'sway', value: boolean | undefined) => {
    const list = photosNow()
    const targets = selected.includes(index) && selected.length > 1 ? selected : [index]
    const group = targets.length > 1
    setSpec({
      photos: list.map((p, i) => {
        if (!targets.includes(i) || !fieldEditable({ locked: photoLocked({ photos: list } as CollageSpec, i), group, key })) return p
        const next: CollagePhoto = { ...p }
        if (value === undefined) delete next[key]
        else (next as unknown as Record<string, unknown>)[key] = value
        return next
      }),
    })
  }
  /** The caption, edited a piece at a time. The object is merged with what is already there,
   *  and an empty line clears it — both engines read an empty text as "no caption", so the
   *  mat does not keep an empty band after the person has deleted the words. */
  /** The line itself, typed exactly as it was typed.
   *
   *  `setCaption` merges through `photoCaption`, because the style half has to be read before it can
   *  be written — but `photoCaption` runs the text through the render's whitespace rule (collapse
   *  runs, trim the ends), and a controlled input whose value is normalised on every keystroke eats
   *  the space you just typed: React writes the shortened string back into the DOM and the caret
   *  jumps. So the text half goes in raw and only an empty line clears the caption. The backend
   *  applies the same collapse when the project is saved, so nothing the render would not print is
   *  kept in the spec.
   */
  const setCaptionText = (index: number, text: string) => {
    const own = photoCaption(specNow(), index)
    setField(index, 'caption', text.trim() ? { ...(own ?? ({} as CollageCaptionFull)), text } : undefined)
  }
  /** What the field shows: this photo's own text, untouched by the collapse rule. */
  const captionText = (index: number) => {
    const raw = photos[index]?.caption
    return typeof raw === 'string' ? raw : raw?.text ?? ''
  }
  const setCaption = (index: number, change: Partial<CollageCaption>) => {
    const cap = { ...(photoCaption(specNow(), index) ?? ({} as CollageCaptionFull)), ...change }
    setField(index, 'caption', cap.text && cap.text.trim() ? cap : undefined)
  }
  /**
   * Give every photo the same number of arrival seconds.
   *
   *  It writes each photo's own `land` at `start + seconds` — the field the arrived line drags —
   *  rather than a multiplier that an authored `arrived` silently outranks. So the bar, this stepper
   *  and the render cannot disagree about who owns the arrival. The start comes from the same
   *  `photoEdges()` the bars measure, which is what keeps a schedule-owned pile consistent, and a
   *  locked photo is left alone by the same shared rule every other group write asks.
   */
  const setAllArrivals = (seconds: number) => {
    const now = specNow()
    const list = now.photos ?? []
    if (!list.length) return
    const lands = authorArrivals({ starts: list.map((_, i) => photoEdges(now, i, 0).start), seconds, min: MIN_ENTRANCE_WINDOW })
    setSpec({
      photos: list.map((photo, i) => fieldEditable({ locked: photoLocked(now, i), group: true, key: 'land' })
        ? { ...photo, land: lands[i] }
        : photo),
    })
  }

  /* Which photo the pile control reads its length back from: the first one it is actually allowed to
     move. Read photo 0 while photo 0 is locked and the stepper shows a number that refuses to change —
     indistinguishable from the dead control this row replaced. */
  const arrivalProbe = photos.findIndex((_photo, i) => fieldEditable({ locked: photoLocked(spec, i), group: true, key: 'land' }))

  const setLaneSeconds = (index: number, lane: BarLane, seconds: string) => {
    const v = seconds === '' ? NaN : Number(seconds)
    setField(index, lane as keyof CollagePhoto, Number.isFinite(v) && v >= 0 ? Math.round(Math.min(600, v) * 1000) / 1000 : undefined)
  }

  const [selected, setSelected] = useState<number[]>([])
  const [open, setOpen] = useState<Record<string, boolean>>({ timing: true, photo: true, motion: false, arrangement: false, slide: false, frame: false, beats: false, background: false, captions: false, batch: false })
  const lead = selected.length ? selected[0] : null
  const rate = Number.isFinite(fps) && fps > 0 ? Math.round(fps) : LANE_FPS
  const focus = lead !== null ? photos[lead] : undefined
  const shown = useMemo(() => orderOf(photos), [photos])
  // The ruler spans what the person can see *and* what the timings imply: a boundary
  // written past the end of the slide has to stay on screen to be editable.
  const total = Math.max(baseDuration(spec) + exitFlyLength(spec), collageDuration(spec), Number(item.duration) || 0)

  /** The same arrangement switch the shipped popup makes — including the part that is easy to
   *  forget when a second editor is written from scratch: `free` must be seeded from what is on screen
   *  (`freeFromDisplayed`), and picking `template` must keep a template id, or the render falls back and
   *  the slide changes under the person who only clicked a button. */
  const goLayout = (id: CollageSpec['layout'], templateId?: string) => {
    if (id === 'free') {
      const from = spec.layout === 'free' ? { ...spec, layout: 'stack' as const } : spec
      setSpec({ layout: 'free', photos: freeFromDisplayed(from, 16 / 9, true) })
      return
    }
    if (id === 'template') setSpec({ layout: 'template', template: templateId || spec.template || 'quad' })
    else setSpec({ layout: id })
  }

  const reorder = (from: number, to: number) => {
    if (from === to) return
    const order = shown.filter(i => i !== from)
    order.splice(order.indexOf(to), 0, from)
    setSpec({ photos: photosNow().map((p, i) => ({ ...p, slot: order.indexOf(i) })) })
  }
  const [drag, setDrag] = useState<{ from: number; over: number | null } | null>(null)
  /* The stage hands its MotionClock up once (see `CollageSlideStage`'s `onClock`). Held in state so
     the timing bars mount with it as soon as it exists, and the pause it carries is the stage's own —
     a click on a bar stops the picture through the same door as the transport's Stop button, so the
     transport keeps telling the truth about what is playing. */
  const [clock, setClock] = useState<MotionClock | null>(null)
  const pauseRef = useRef<() => void>(() => {})
  // Stable, because the stage hands the clock over from an effect: an inline arrow would be a new
  // function every render and the effect would re-run forever.
  const takeClock = useCallback((next: MotionClock, pause: () => void) => {
    pauseRef.current = pause
    setClock(was => (was === next ? was : next))
  }, [])


  /* The two arrangement tools the shipped popup has had all along: they rewrite `slot`, the same field
     the strip's drag writes, so reversing here and dragging there cannot disagree about the order the
     render composites and arrives in. Free layout places photos by hand, so both stand down. */
  const freeLayout = spec.layout === 'free'
  const reversePositions = () => setSpec({ photos: photosNow().map((ph, i) => ({ ...ph, slot: shown.length - 1 - shown.indexOf(i) })) })
  const randomPositions = () => {
    if (shown.length < 2) return
    let order: number[]
    do {
      order = [...shown]
      for (let k = order.length - 1; k > 0; k--) {
        const j = Math.floor(Math.random() * (k + 1))
        ;[order[k], order[j]] = [order[j], order[k]]
      }
    } while (order.every((photo, i) => photo === shown[i]))
    setSpec({ photos: photosNow().map((ph, i) => ({ ...ph, slot: order.indexOf(i) })) })
  }
  const solo = (index: number) => setSpec({ photos: photosNow().map((p, i) => ({ ...p, hidden: i !== index || undefined })) })
  const applyToAll = (key: keyof CollagePhoto) => {
    if (lead === null) return
    const source = photosNow()[lead] as unknown as Record<string, unknown> | undefined
    if (!source) return
    setSpec({ photos: photosNow().map((p, i) => (i === lead ? p : { ...p, [key]: source[key] } as CollagePhoto)) })
  }
  const roll = (lane: 'enter' | 'exit', fresh: boolean) => {
    if (!photos.length) return
    const res = collageShuffle(spec, photos.length, {
      families: spec.animFamilies ?? ANIM_FAMILIES,
      oneOfEach: spec.animOneOfEach,
      seed: fresh ? undefined : spec.animSeed,
      ...(lane === 'exit' ? { lane: 'exit' as const } : {}),
    })
    setSpec({
      animSeed: res.seed,
      photos: photosNow().map((p, i) => lane === 'exit'
        ? { ...p, exit: (res.anims[i] ?? p.exit) as CollageExitChoice }
        : { ...p, anim: (res.anims[i] ?? p.anim) as CollageAnimation }),
    })
  }

  const toggleSection = (id: string) => setOpen(o => ({ ...o, [id]: !o[id] }))
  /** A section is the popup's own group control, not a second invention of it: `CollageGroupHead`
   *  renders `.collage-group-head` with the app's `field-label` + `group-note` and the same chevron,
   *  and `collage-choices-group` carries the closed state — so collapsing, the keyboard path and the
   *  look are shared with every other group in the application. (This used to be a bespoke
   *  `<button className="cv2-head">` with its own open/closed classes, which is why these headings read
   *  as a different product.) */

  const defFrame = photoFrame(spec, null)
  /* Everything below is a control the shipped popup has always had and this one did not: the
     pile-wide entrance and exit (with their browsers, speeds, families and random rolls), the hold,
     the group timing actions, the frame and shape defaults, stickers, camera, the seed, beat sync and
     the slide's own caption line. Each writes the same `CollageSpec` field through the same
     `collageCore` reader the old popup uses, so a slide edited here opens there unchanged — and the
     MP4 was already reading all of them. */
  const { beatStatus, beatPeaks, beatsReady, beatHint, reanalyseBeats } = useCollageBeats({ spec, setSpec, audioTracks, holdStart, audioLoop })
  const setFrame = (change: Partial<NonNullable<CollageSpec['frame']>>) => setSpec({ frame: { ...defFrame, ...change } })
  const exitChosen = exitChoice(spec)
  const hasExit = exitChosen !== 'none' || photos.some(p => p.exit && p.exit !== 'none')
  const anyEntrance = photos.some((_, i) => photoAnim(spec, i) !== 'none')
  const averageSize = photos.length
    ? Math.round(photos.reduce((sum, _, i) => sum + photoSize(spec, i), 0) / photos.length * 100) : 100
  const setAllSizes = (v: number) => setSpec({ photos: scaleAllPhotoSizes(specNow(), v), randomSize: undefined })
  const resetSizes = () => setSpec({ photos: photosNow().map(photo => { const { size, ...rest } = photo; return rest as CollagePhoto }) })
  const setAllWaits = (v: number) => setSpec({ photos: photosNow().map(photo => ({ ...photo, delay: Math.max(0, Math.min(30, v)) })) })
  const spreadEvenly = () => setSpec({ photos: photosNow().map(photo => { const { delay, ...rest } = photo; return rest as CollagePhoto }) })
  // The motion's own window: a photo cannot keep moving after the slide has ended.
  const laneDurationMax = Math.min(MOTION_DURATION_MAX, Math.max(1, Math.ceil(total)))
  const template = collageTemplate(spec.template)
  const slotDelta = photos.length - template.slots.length

  // The backdrop is `PopupBackdrop`, not a wrapper this file invented. `src/layers.tsx` is the one
  // place that knows what a popup sits on: it applies `.modal-backdrop` (`position:fixed;inset:0`,
  // the blurred scrim, `display:grid;place-items:center`), asks `useLayer()` for the z-index that
  // keeps this dialog above the popups already open and below the ones it opens itself, and binds
  // Escape to the dismiss handler. `onMouseDown` on the panel below stops a click inside from
  // reaching the scrim, so the dismiss stays the "click the dark area outside" gesture it is
  // documented as. (This used to be `<div className="modal-overlay">`, a class with no rule anywhere
  // in the stylesheet: the popup was an unpositioned block at the end of the document, so the story
  // screen stayed visible behind it, the always-playing preview painted over it, and the header with
  // its way out scrolled away. Fenced by tests/test_collage_editor_v2.py.)
  return (
    <PopupBackdrop className={`dark-backdrop${stacked ? ' stacked' : ''}`} onDismiss={onClose} ariaLabel="Photo collage">
      <div className="frame-editor collage-editor collage-v2" role="dialog" aria-modal="true" aria-label="Photo collage"
           onMouseDown={event => event.stopPropagation()}>
        {/* `.preview-top`, the header every frame editor in the app has — a bold title with an
            uppercase status line and the actions on the right. The old markup used `.modal-head` with an
            `<h2>`, which belongs to the *browser* popups, so this window read as a different kind of
            thing from the popup it replaces. */}
        <div className="preview-top">
          <div>
            <strong>{isNew ? 'New photo collage' : 'Photo collage'}</strong>
            <span>{photos.length} PHOTO{photos.length === 1 ? '' : 'S'} · {total.toFixed(2)}S · {rate} FPS · {selected.length > 1 ? `${selected.length} SELECTED` : lead !== null ? `PHOTO ${lead + 1}` : 'NOTHING SELECTED'}</span>
          </div>
          <div className="frame-head-actions">
            <CollageInterfaceSwitch current="bars" onSwitch={onSwitchEditor}/>
            <button type="button" className="btn ghost small" onClick={onClose}>Cancel</button>
            <button type="button" className="btn dark small" onClick={onSave}>{isNew ? 'Add slide' : 'Apply'}</button>
          </div>
        </div>

        {/* The body is the shared two-column frame: `.frame-editor-body` (grid) → `.frame-left` holding
            the preview inside a `.frame-canvas` pane, then `<aside>` for the settings. That
            `aspect-ratio:16/9;max-height:280px` on `.frame-canvas` is the whole reason the preview read
            as full screen: `cv2-stage` sized nothing, so the stage filled its column and looked like a
            second window instead of a pane inside this one. */}
        <div className="frame-editor-body">
          {/* ------------------------------------------------------------ 1 · the picture */}
          <div className="frame-left">
            <div className="frame-canvas" style={{ background: item.frameBackground }}>
            <CollageSlideStage item={{ ...item, duration: total }} playing showPlaybackControls onSplit={onSplit}
                             onFocusTarget={(index, fx, fy) => {
                               setField(index, 'fx', Math.round(fx) === 50 ? undefined : Math.round(fx))
                               setField(index, 'fy', Math.round(fy) === 50 ? undefined : Math.round(fy))
                             }}
                               selectedIndices={selected}
                               onSelectPhoto={(i, additive) => setSelected(nextSelection(selected, i, additive ? 'toggle' : 'single', photos.length))}
                               onMovePhoto={(i, cx, cy) => { setField(i, 'cx', Math.round(cx * 10) / 10); setField(i, 'cy', Math.round(cy * 10) / 10) }}
                               onRotatePhoto={(i, degrees) => setField(i, 'rot', degrees)}
                               onClock={takeClock}/>
            </div>
            {/* ------------------------------------------- 2 · the photos, in arrival order */}
            <div className="cv2-strip">
              {shown.map(i => {
                const photo = photos[i]
                if (!photo) return null
                const win = photoEdges(spec, i)
                return (
                  <div key={photo.path}
                       className={`cv2-chip${selected.includes(i) ? ' on' : ''}${photoHidden(spec, i) ? ' off' : ''}${photoLocked(spec, i) ? ' locked' : ''}${drag?.over === i && drag.from !== i ? ' drop' : ''}`}
                       draggable tabIndex={0}
                       onDragStart={() => setDrag({ from: i, over: null })}
                       onDragOver={event => { event.preventDefault(); setDrag(d => (d ? { ...d, over: i } : d)) }}
                       onDragEnd={() => setDrag(null)}
                       onDrop={event => { event.preventDefault(); if (drag) reorder(drag.from, i); setDrag(null) }}
                       onClick={event => setSelected(nextSelection(selected, i, event.ctrlKey || event.metaKey ? 'toggle' : 'single', photos.length))}
                       onDoubleClick={() => onEditPhoto?.(i)}
                       onKeyDown={event => {
                         if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
                         const at = shown.indexOf(i) + (event.key === 'ArrowRight' ? 1 : -1)
                         if (shown[at] !== undefined) reorder(i, shown[at])
                         event.preventDefault()
                       }}
                       title={`Photo ${i + 1} — ${photo.name || ''}\ndrag onto a neighbour to change the arrival order · click to select · arrows to swap · double-click to edit the picture`}>
                    <img src={photoUrl(photo)} alt="" loading="lazy"/>
                    <b>{i + 1}</b>
                    <em>{win.start.toFixed(2)}→{win.gone.toFixed(2)}s</em>
                  </div>
                )
              })}
              <button type="button" className="cv2-chip add" onClick={onPickPhotos} title="Add photos to the collage">+ photos</button>
            </div>
            {/* --------------------------------- 3 · one timing row per photo, same order */}
            {/* `clock` is what turns the bar's playhead into a moving line: the bars subscribe to the
                same clock the photos are drawn with, so the line under the preview is the frame the
                preview is on. A click on a row's ground asks the stage to stop there, through the
                stage's own pause — the transport keeps telling the truth about what is playing. */}
            <CollageTimingBars spec={spec} duration={total} selected={selected} onSelected={setSelected}
                               onChange={setLaneSeconds} fps={rate} order={shown} clock={clock ?? undefined}
                               onSeek={at => { pauseRef.current(); clock?.seek(at) }}
                               tail={Number(item.transitionTime) || 0}/>
          </div>

          {/* ------------------------------------------------- 4 · the picked photo */}
          <aside>
            {!focus && <p className="cv2-empty">Pick a photo above — its size, tilt, entrances, frame and extras come here, and every timing handle below acts on the photos you have selected.</p>}
            {focus && lead !== null && <>
              <Section open={open} onToggle={toggleSection} id="photo" title={`Photo ${lead + 1}`} hint="size · tilt · entrances · frame">
                <div className="cv2-grid">
                  <label title="How big this photo's mat is, against the arrangement's own"><span>Size</span>
                    <input type="range" min={0.5} max={3} step={0.05} value={focus.size ?? 1}
                           onChange={event => setField(lead, 'size', Number(event.target.value))}/><b>{(focus.size ?? 1).toFixed(2)}×</b></label>
                  <label title="Degrees of tilt on top of whatever the arrangement gave it"><span>Tilt</span>
                    <input type="range" min={-45} max={45} step={0.5} value={photoTilt(focus)}
                           onChange={event => setField(lead, 'rot', Number(event.target.value))}/><b>{photoTilt(focus).toFixed(1)}°</b></label>
                  <label title="When this photo's entrance is over. Blank = the animation and its speed decide."><span>Arrived by</span>
                    <input type="number" min={0} step={String(1 / rate)} value={photoLand(spec, lead) ?? ''} placeholder="auto"
                           onChange={event => setLaneSeconds(lead, 'land', event.target.value)}/><b>s</b></label>
                  <label title="When this photo starts leaving. Blank = the hold and the exit schedule decide."><span>Leaves at</span>
                    <input type="number" min={0} step={String(1 / rate)} value={photoLeave(spec, lead) ?? ''} placeholder="auto"
                           onChange={event => setLaneSeconds(lead, 'leave', event.target.value)}/><b>s</b></label>
                  <label title="Seconds after the previous photo appears before this one does. Blank = the even auto-stagger."><span>Waits</span>
                    <input type="number" min={0} max={30} step={0.5} value={focus.delay ?? ''} placeholder="auto"
                           onChange={event => { const v = Number(event.target.value); setField(lead, 'delay', Number.isFinite(v) && v > 0 ? Math.min(30, v) : undefined) }}/><b>s</b></label>
                  <label title="The instant this photo appears. Blank = the pile's stagger."><span>Appears at</span>
                    <input type="number" min={0} step={String(1 / rate)} value={focus.at ?? ''} placeholder="auto"
                           onChange={event => setLaneSeconds(lead, 'at', event.target.value)}/><b>s</b></label>
                  <label title="The instant this photo is fully gone, which is where the slide can end."><span>Gone by</span>
                    <input type="number" min={0} step={String(1 / rate)} value={photoUntil(spec, lead) ?? ''} placeholder="auto"
                           onChange={event => setLaneSeconds(lead, 'until', event.target.value)}/><b>s</b></label>
                </div>

                {/* The entrance picker is the app's `AnimPicker`, not a list of names: ninety-odd
                    arrivals, each one previewed by a tile drawn with the same `photoState()` the stage
                    and the MP4 sample, grouped and searchable, with favourites. A `<select>` could not
                    show a move, and it silently capped this popup at whatever ids it chose to list. */}
                <div className="cv2-row">
                  <span className="cv2-lab">Entrance</span>
                  <AnimPicker value={focus.anim} ariaLabel={`Entrance of photo ${lead + 1}`}
                              inherit={{ label: `${animLabelOf(spec.animation)} · the collage's choice`, pick: () => setField(lead, 'anim', undefined) }}
                              onChange={anim => setField(lead, 'anim', anim)}/>
                  {animHasDirection(focus.anim ?? spec.animation) && <button type="button" className={`cv2-tog${focus.animDir === 1 ? ' on' : ''}`}
                    title="Mirror this photo's reveal on its own axis — a wipe up becomes a wipe down"
                    onClick={() => setField(lead, 'animDir', focus.animDir === 1 ? undefined : 1)}>reversed</button>}
                  {/* No entrance speed in this interface, on purpose. `entranceLength()` lets an
                      authored `arrived` outrank the multiplier — the animation fills the span the bar
                      declares — so the moment the bar is used, a speed knob is a control that does
                      nothing. A control that goes dead when the main control is touched is exactly
                      what reports as "changing arrived does not adjust the speed". The seconds are
                      shown instead, with the name of whatever sets them. The original popup keeps its
                      slider, because it has no bar — and a project that already carries a speed keeps
                      it: the readout below counts it. */}
                  <button type="button" className={`cv2-tog${focus.animLock ? ' on' : ''}`}
                          title="Keep this photo's entrance when the collage rolls the others"
                          onClick={() => setField(lead, 'animLock', !focus.animLock || undefined)}><Lock size={12}/> keep</button>
                  <span className="cv2-note">{entranceLength(spec, lead).toFixed(2)}s of arriving ·{' '}
                    {photoLand(spec, lead) !== undefined ? 'set by the arrived line' : 'the move at the collage speed'} ·{' '}
                    {photoDelay(spec, lead).toFixed(2)}s wait · {animHint(focus.anim ?? spec.animation, false)}</span>
                </div>

                <div className="cv2-row">
                  <span className="cv2-lab">Curve</span>
                  <select value={photoCurve(spec, lead)}
                          onChange={event => setField(lead, 'curve', event.target.value === 'linear' ? undefined : event.target.value as CollageCurve)}
                          title="Which clock the arrival runs on. It does not pick another move — it samples this one faster at one end and slower at the other, and the same clock drives the offsets, the tilt, the size and a mask sweep.">
                    {COLLAGE_CURVES.map(id => <option key={id} value={id}>{id === 'linear' ? 'the animation’s own' : COLLAGE_CURVE_LABELS[id]}</option>)}
                  </select>
                  <label title="Seconds the photo stands still after it appears, before it starts moving"><small>delay</small>
                    <input type="number" min={0} max={MOVE_DELAY_MAX} step={String(1 / rate)} value={focus.moveIn ?? ''} placeholder="0"
                           onChange={event => { const v = Number(event.target.value); setField(lead, 'moveIn', Number.isFinite(v) && v > 0 ? Math.round(Math.min(MOVE_DELAY_MAX, v) * 1000) / 1000 : undefined) }}/><b>s</b></label>
                  <label title="Seconds it has already arrived by the end of its window — the move finishes early and holds"><small>settles</small>
                    <input type="number" min={0} max={MOVE_DELAY_MAX} step={String(1 / rate)} value={focus.moveEnd ?? ''} placeholder="0"
                           onChange={event => { const v = Number(event.target.value); setField(lead, 'moveEnd', Number.isFinite(v) && v > 0 ? Math.round(Math.min(MOVE_DELAY_MAX, v) * 1000) / 1000 : undefined) }}/><b>s</b></label>
                  <span className="cv2-note">{(() => {
                    const ent = entranceLength(spec, lead)
                    const [head, fly] = moveSpan(spec, lead, ent)
                    return fly < ent - 0.005
                      ? `moves ${head.toFixed(2)}→${(head + fly).toFixed(2)}s of its ${ent.toFixed(2)}s window`
                      : `${ent.toFixed(2)}s of moving · ${COLLAGE_CURVE_LABELS[photoCurve(spec, lead)].toLowerCase()}`
                  })()}</span>
                </div>

                {/* A3 — where a zoom ends, and what it is aimed at. Both are the photo's own
                    numbers: the render rides them on the same size ladder a breathe uses, and
                    the marker on the preview above is the same point. */}
                <div className="cv2-row">
                  <span className="cv2-lab">Zoom</span>
                  <label title="The size this photo ends at, as a share of the size it rests at. It holds that size once it gets there — the zoom half of a pan-and-zoom">
                    <small>to</small>
                    <input type="number" min={Math.round(ZOOM_RANGE_MIN * 100)} max={Math.round(ZOOM_RANGE_MAX * 100)} step={5}
                           value={Math.round(photoZoomTo(spec, lead) * 100)}
                           onChange={event => setField(lead, 'zoomTo', event.target.value === '' ? undefined : Number(event.target.value) / 100)}/>
                    <b>%</b>
                  </label>
                  {(['x', 'y'] as const).map(axis => {
                    const at = photoFocus(spec, lead)
                    const field = axis === 'x' ? 'fx' : 'fy'
                    return <label key={axis} title={axis === 'x'
                      ? 'The fix point across the photo: the part of the picture that stays where it is while it grows. 50 is the centre, which is no aim at all. Drag the crosshair on the preview to set it'
                      : 'The same, down the photo: 0 is its top edge, 100 its bottom'}>
                      <small>aim {axis}</small>
                      <input type="number" min={0} max={100} step={5} value={Math.round(at[axis === 'x' ? 0 : 1])}
                             onChange={event => setField(lead, field, event.target.value === '' ? undefined : Number(event.target.value))}/>
                      <b>%</b>
                    </label>
                  })}
                  {hasFocus(spec, lead) && <button type="button" className="cv2-unset"
                    title="Back to the centre — an unaimed zoom"><RotateCcw size={12}/> centre</button>}
                  <span className="cv2-note">{(() => {
                    const to = photoZoomTo(spec, lead)
                    const [fx, fy] = photoFocus(spec, lead)
                    if (to === 1 && fx === 50 && fy === 50) return 'no size picked · the motion picker’s “Zoom to…” uses this'
                    return `about ${Math.round(fx)}% across, ${Math.round(fy)}% down${to === 1 ? ' · nothing grows, so nothing moves' : ''}`
                  })()}</span>
                </div>

                {/* A2 — the other keyframe. The cascade still picks where the photo lands and
                    how it gets there; these four numbers move the *end* of that path, as an
                    offset, so a re-roll or a Free drag keeps the destination with the photo. */}
                <div className="cv2-row">
                  <span className="cv2-lab">Ends at</span>
                  {([['endX', 'x', 'How far right of the place the arrangement gave it the photo ends, in % of the frame width. Negative is left'],
                     ['endY', 'y', 'The same, down the frame. Negative is up'],
                     ['endZoom', 'size', 'How big it ends, as a share of the size it rests at — it grows to that on the way in, on the arrival’s own curve'],
                     ['endRotate', 'turn', 'How far it turns from its resting tilt, in degrees, arriving on the same curve']] as const).map(([key, label, hint]) => {
                    const at = photoEnd(spec, lead) ?? {}
                    const raw = at[key === 'endX' ? 'dx' : key === 'endY' ? 'dy' : key === 'endZoom' ? 'zoom' : 'rot']
                    const shown = key === 'endZoom' ? Math.round((raw ?? 1) * 100) : Math.round(raw ?? 0)
                    return <label key={key} title={hint}><small>{label}</small>
                      <input type="number" step={key === 'endZoom' ? 5 : 1}
                             min={key === 'endX' || key === 'endY' ? -END_RANGE : key === 'endZoom' ? Math.round(END_ZOOM_MIN * 100) : -END_ROT_MAX}
                             max={key === 'endX' || key === 'endY' ? END_RANGE : key === 'endZoom' ? Math.round(END_ZOOM_MAX * 100) : END_ROT_MAX}
                             value={shown}
                             onChange={event => setField(lead, key, event.target.value === ''
                               ? undefined : Number(event.target.value) / (key === 'endZoom' ? 100 : 1))}/>
                      <b>{key === 'endRotate' ? '°' : key === 'endZoom' ? '%' : '%'}</b>
                    </label>
                  })}
                  {photoEnd(spec, lead) && <button type="button" className="cv2-unset" title="Let the generator choose the end again"
                    onClick={() => { for (const key of ['endX', 'endY', 'endZoom', 'endRotate'] as const) setField(lead, key, undefined) }}><RotateCcw size={12}/> generated</button>}
                  <span className="cv2-note">{(() => {
                    const at = photoEnd(spec, lead)
                    if (!at) return 'no destination written — the arrival ends where the arrangement put it'
                    const bits = [at.dx ? `${at.dx > 0 ? '+' : ''}${Math.round(at.dx)}% across` : '',
                      at.dy ? `${at.dy > 0 ? '+' : ''}${Math.round(at.dy)}% down` : '',
                      at.zoom ? `${Math.round(at.zoom * 100)}% of its size` : '',
                      at.rot ? `${Math.round(at.rot)}° turned` : ''].filter(Boolean)
                    return `ends ${bits.join(', ')} from there · carried there by the curve above`
                  })()}</span>
                </div>

                {/* A departure is an arrival read backwards, so this is the same browser with
                    `phase="out"`: all ninety-odd entrances (each tile playing the leaving, not the
                    coming) plus the five modes that are their own motion, in a 'Departs' tab. The
                    `<select>` this replaces offered only those five — which is why the old popup
                    could exit a photo in ways this one could not even name. */}
                <div className="cv2-row">
                  <span className="cv2-lab">Exit</span>
                  <AnimPicker phase="out" value={focus.exit as CollageAnimation | undefined}
                              ariaLabel={`Exit of photo ${lead + 1}`}
                              inherit={{ label: `${exitLabel(exitChosen)} · the collage's choice`, pick: () => setField(lead, 'exit', undefined) }}
                              onChange={() => undefined}
                              onChangeExit={id => setField(lead, 'exit', id === 'none' ? undefined : id as CollageExitChoice)}/>
                  <span className="cv2-note">{exitFlyLength(spec, lead).toFixed(2)}s of leaving · {animHint(focus.exit ?? exitChosen, true)}</span>
                </div>

                {/* The other half of a photo's life: what it keeps doing once it has landed, and
                    what its colour does meanwhile. Both were in the shipped popup's lane row and
                    nowhere here, and both are read by the render (`photo_motion()`, `photo_look()`). */}
                <div className="cv2-row">
                  <span className="cv2-lab">Motion</span>
                  <select value={photoMotion(spec, lead).id} title={COLLAGE_MOTIONS_UI.find(m => m.id === photoMotion(spec, lead).id)?.hint}
                          onChange={event => setField(lead, 'motion', event.target.value === 'none' ? undefined : event.target.value as CollageMotion)}>
                    {COLLAGE_MOTION_GROUPS.map(grp => <optgroup key={grp.id} label={grp.label}>
                      {COLLAGE_MOTIONS_UI.filter(m => m.group === grp.id).map(m => <option key={m.id} value={m.id} title={m.hint}>{m.label}</option>)}
                    </optgroup>)}
                  </select>
                  {photoMotion(spec, lead).id !== 'none' && !COLLAGE_TARGET_MOTIONS.includes(photoMotion(spec, lead).id) && <label title="How big the motion is, as a share of its default"><small>strength</small>
                    <input type="range" min={Math.round(MOTION_AMOUNT_MIN * 100)} max={Math.round(MOTION_AMOUNT_MAX * 100)} step={25}
                           value={Math.round(photoMotion(spec, lead).amount * 100)}
                           onChange={event => setField(lead, 'motionAmount', Number(event.target.value) === 100 ? undefined : Number(event.target.value) / 100)}/>
                    <b>{Math.round(photoMotion(spec, lead).amount * 100)}%</b></label>}
                  {photoMotion(spec, lead).id !== 'none' && <label title="How long the motion plays, from the moment this photo appears. 0 = for the whole slide"><small>over</small>
                    <input type="number" min={0} max={laneDurationMax} step={0.1} value={focus.motionDuration ?? 0}
                           onChange={event => setField(lead, 'motionDuration', Number(event.target.value) > 0 ? Number(event.target.value) : undefined)}/>
                    <b>s</b></label>}
                  {photoMotion(spec, lead).id === 'turn' && <label title="The angle it turns to, clockwise from its resting tilt"><small>turn to</small>
                    <input type="number" min={-TURN_RANGE} max={TURN_RANGE} step={1} value={photoTurnTo(spec, lead)}
                           onChange={event => setField(lead, 'turnTo', Number(event.target.value) || undefined)}/><b>°</b></label>}
                  <span className="cv2-lab">Look</span>
                  <select value={photoLookAnim(spec, lead) ?? 'none'} title={COLLAGE_LOOK_ANIMS_UI.find(l => l.id === (focus.lookAnim ?? 'none'))?.hint}
                          onChange={event => setField(lead, 'lookAnim', event.target.value === 'none' ? undefined : event.target.value as CollageLookAnim)}>
                    {COLLAGE_LOOK_ANIMS_UI.map(l => <option key={l.id} value={l.id} title={l.hint}>{l.label}</option>)}
                  </select>
                </div>

                <div className="cv2-row">
                  <span className="cv2-lab">Shape</span>
                  <select value={focus.shape ?? ''} onChange={event => setField(lead, 'shape', event.target.value || undefined)}>
                    <option value="">arrangement's</option>
                    {COLLAGE_SHAPES.map(s => <option key={s.id} value={s.id} title={s.hint}>{s.label}</option>)}
                  </select>
                  <span className="cv2-lab">Frame</span>
                  <select value={(focus.frame?.shape ?? defFrame.shape ?? 'rect') as CollageFrameShape}
                          onChange={event => setField(lead, 'frame', { ...defFrame, ...(focus.frame ?? {}), shape: event.target.value as CollageFrameShape } as CollageFrame)}>
                    {COLLAGE_FRAME_SHAPES.map(s => <option key={s} value={s}>{s}</option>)}
                  </select>
                  <label title="Border thickness"><small>width</small>
                    <input type="number" min={0} max={40} step={1} value={focus.frame?.width ?? defFrame.width ?? 0}
                           onChange={event => setField(lead, 'frame', { ...defFrame, ...(focus.frame ?? {}), width: Number(event.target.value) } as CollageFrame)}/></label>
                  <label title="Border colour"><small>colour</small>
                    <input type="color" value={`#${String(focus.frame?.color ?? defFrame.color ?? 'ffffff').replace('#', '').slice(0, 6)}`}
                           onChange={event => setField(lead, 'frame', { ...defFrame, ...(focus.frame ?? {}), color: event.target.value } as CollageFrame)}/></label>
                </div>

                {/* 4c/4d — the three pile-wide effects, answered per photo */}
                <div className="cv2-row">
                  <span className="cv2-lab">Effects</span>
                  {([['depth', 'Depth', 'is pushed back as later photos land over it'],
                     ['kenBurns', 'Ken Burns', 'keeps zooming slowly after it lands'],
                     ['sway', 'Sway', 'idles side to side once it has settled']] as const).map(([key, label, hint]) => {
                    const own = photoSwitchState(spec, lead, key)
                    return <button type="button" key={key}
                                   className={`cv2-tog${own === true ? ' on' : own === false ? ' off' : ''}`}
                                   title={`${label}: ${hint}. Click to cycle inherit → on → off.`}
                                   onClick={() => setSwitch(lead, key, own === undefined ? true : own ? false : undefined)}>
                      {label}{own === undefined ? ' · inherit' : own ? ' · on' : ' · off'}</button>
                  })}
                  <span className="cv2-note">The collage-wide setting still applies to every photo left on inherit; a photo that speaks for itself is honoured the same way in the preview and in the MP4.</span>
                </div>

                {/* the caption line that rides this photo */}
                {/* The whole caption surface, in the panel: the line and every field the model
                    has. No example card — the preview above the panel already *is* the photo, and
                    the settings column is the scarce space here. Everything writes the same
                    `CollageSpec` the popup has always written, so nothing here is decorative:
                    closing the window, saving the project and rendering the MP4 see one object,
                    and the line is placed by `captionLayout()`/`captionBox()` in `collageCore.ts`,
                    the same calls `CollageSlideStage` makes. */}
                <div className="cv2-caption">
                  <label className="cv2-cap-text"><span>Caption</span>
                    <textarea rows={2} maxLength={140} placeholder="one line on this photo — it arrives, tilts, dims and leaves with it"
                           value={captionText(lead)}
                           onChange={event => setCaptionText(lead, event.target.value)}/></label>
                  {photoCaption(spec, lead) && (() => {
                    const cap = photoCaption(spec, lead)!
                    return <>
                      <div className="cv2-row">
                        <span className="cv2-lab">Style</span>
                        <div className="collage-choices">{(['plain', 'outline', 'band'] as const).map(style => (
                          <button type="button" key={style} className={(cap.style ?? 'plain') === style ? 'active' : ''}
                                  title={CAPTION_STYLE_NOTE[style]}
                                  onClick={() => setCaption(lead, { style })}>{style}</button>))}</div>
                        <span className="cv2-lab">Align</span>
                        <div className="collage-choices">{(['left', 'center', 'right'] as const).map(align => (
                          <button type="button" key={align} className={(cap.align ?? 'center') === align ? 'active' : ''}
                                  title={`Put the line on the ${align}`}
                                  onClick={() => setCaption(lead, { align })}>{align}</button>))}</div>
                        {/* The third axis of the same model: `align` moves the line across the mat,
                            `place` moves it down. `bottom` is the band under the picture — what every
                            caption written before this option had — and the other two put the line on
                            the picture, inset by the same pad the left/right edges keep. Both engines
                            read it: `captionLayout()` for the preview, the `place` branch of
                            `caption_filter()` for the MP4. */}
                        <span className="cv2-lab">Place</span>
                        <div className="collage-choices">{CAPTION_PLACES_UI.map(([value, label, hint]) => (
                          <button type="button" key={value} className={(cap.place ?? 'bottom') === value ? 'active' : ''}
                                  title={hint}
                                  onClick={() => setCaption(lead, { place: value })}>{label}</button>))}</div>
                      </div>
                      <div className="cv2-row">
                        <label title="How big the line is as a share of the mat's width — the same fraction the render hands to drawtext"><span>Size</span>
                          <input type="range" min={CAPTION_SIZE_MIN} max={CAPTION_SIZE_MAX} step={0.005} value={cap.size ?? CAPTION_DEFAULTS.size}
                                 onChange={event => setCaption(lead, { size: Number(event.target.value) })}/>
                          <b>{Math.round((cap.size ?? CAPTION_DEFAULTS.size) * 1000) / 10}%</b>
                          <button type="button" className="cv2-unset" title="Back to the size the pile uses"
                                  onClick={() => setCaption(lead, { size: CAPTION_DEFAULTS.size })}><RotateCcw size={12}/>{Math.round(CAPTION_DEFAULTS.size * 1000) / 10}%</button></label>
                      </div>
                      <div className="cv2-colour">
                        <span className="cv2-lab">Colour</span>
                        {/* The app's own picker: the twelve basic colours, one click for the pastel
                            set, and the native swatch for anything else — the same control the title
                            and frame editors use, so a caption colour is chosen the way every other
                            colour in this application is. */}
                        <ColorSwatchPicker value={cap.color ?? CAPTION_DEFAULTS.color}
                                           onChange={color => setCaption(lead, { color })}/>
                      </div>
                      <div className="cv2-row">
                        {/* The app's own font picker: 88 bundled families, each drawn in its
                            own face, searchable and grouped. A text box could not show what a
                            handwriting font looks like, and a name typed by hand is a name the
                            render may not have a file for — the picker only offers families it
                            can open. The chip shows the family that actually results from
                            caption → slide → default, the same chain `caption_fontfile()`
                            walks in the MP4, so the two engines name one face. */}
                        <span className="cv2-lab">Font</span>
                        <div className="cv2-cap-font">
                          <FontPicker value={captionFontFamily(cap.font, (item as { fontFamily?: string }).fontFamily)}
                                      onChange={family => setCaption(lead, { font: family })}
                                      sample={cap.text}/>
                          {/* Not a bold or italic checkbox, on purpose: drawtext opens the one TTF a
                              family ships and these families have no bold face, so a control here
                              would be a lie. The font decides. */}
                          {cleanCaption(focus.caption)?.font !== undefined && <button type="button" className="cv2-unset"
                                      title={`Use the slide's own font instead (${captionFontFamily(null, (item as { fontFamily?: string }).fontFamily)})`}
                                      onClick={() => setCaption(lead, { font: undefined })}><RotateCcw size={12}/> slide's</button>}
                        </div>
                      </div>
                      <span className="cv2-note">Text, size, colour, treatment, alignment, place and
                        face are the whole caption model — the render has no bold or italic for these
                        families, so there is nothing here to tick.</span>
                      <div className="cv2-actions">
                        <button type="button" className="btn ghost small" onClick={() => setField(lead, 'caption', undefined)}>No caption</button>
                        <button type="button" className="btn ghost small" onClick={() => applyToAll('caption')}
                                title={`Every photo gets photo ${lead + 1}'s caption line`}>Copy to all</button>
                        {/* The other way round: this photo's *look* becomes the pile's, so every
                            captioned photo inherits it and only this one keeps the words. Written
                            through `cleanCaptionStyle`, which is the same normaliser the render's
                            `normalize_collage()` uses for `spec['caption']` — a style, never a
                            sentence. */}
                        <button type="button" className="btn ghost small" onClick={() => setSpec({ caption: cleanCaptionStyle(cap) })}
                                title="Every captioned photo inherits this line's size, colour, treatment, place and face — the words stay on this photo">
                          Look for the whole collage</button>
                      </div>
                    </>
                  })()}
                </div>

                {/* 4h — the extras */}
                <div className="cv2-extras">
                  <label title="How see-through this photo is"><span>Opacity</span>
                    <input type="range" min={0.05} max={1} step={0.05} value={photoOpacity(spec, lead)}
                           onChange={event => setField(lead, 'opacity', Number(event.target.value) >= 1 ? undefined : Number(event.target.value))}/>
                    <b>{Math.round(photoOpacity(spec, lead) * 100)}%</b></label>
                  <button type="button" className={`cv2-tog${photoMirror(spec, lead)[0] ? ' on' : ''}`}
                          onClick={() => setField(lead, 'flipH', !photoMirror(spec, lead)[0] || undefined)}
                          title="Mirror the picture left–right. The frame and the shadow stay where they are.">↔ flop</button>
                  <button type="button" className={`cv2-tog${photoMirror(spec, lead)[1] ? ' on' : ''}`}
                          onClick={() => setField(lead, 'flipV', !photoMirror(spec, lead)[1] || undefined)}
                          title="Mirror the picture top–bottom">↕ flip</button>
                  <button type="button" className={`cv2-tog${photoHidden(spec, lead) ? ' on' : ''}`}
                          onClick={() => setField(lead, 'hidden', !photoHidden(spec, lead) || undefined)}
                          title="Switch this photo off. It keeps its slot, its order and its timing.">
                    {photoHidden(spec, lead) ? <EyeOff size={12}/> : <Eye size={12}/>} hide</button>
                  <button type="button" className="cv2-tog" onClick={() => solo(lead)}
                          title="Show only this photo, and keep every other one's timing where it is">solo</button>
                  <button type="button" className={`cv2-tog${photoLocked(spec, lead) ? ' on' : ''}`}
                          onClick={() => setField(lead, 'locked', photoLocked(spec, lead) ? undefined : true)}
                          title={photoLocked(spec, lead)
                            ? 'Locked: group edits (Shuffle, Copy to all, the checked rows) and the look-across copy skip this photo. Click to unlock it again.'
                            : 'Lock this photo: group edits and the look-across copy stop touching it. Its own panel still edits it.'}>
                    {photoLocked(spec, lead) ? <Lock size={12}/> : <Unlock size={12}/>}{photoLocked(spec, lead) ? ' unlock' : ' lock'}</button>
                </div>

                {/* A4 — Match: one photo's authored decisions onto the others, and the slide's
                    transition off the slide before it. The card is shared with the old popup. */}
                <CollageMatchPanel spec={spec} lead={lead} selected={selected} resolveSpec={specNow}
                                   onWrite={matched => setSpec({ photos: matched })}
                                   getPreviousItem={getPreviousItem} onPatch={change => livePatch(change)} />
                <div className="cv2-actions">
                  {onEditPhoto && <button type="button" className="btn ghost small" onClick={() => onEditPhoto(lead)}
                                          title="Open the picture editor for this photo"><Pencil size={12}/> Edit picture</button>}
                  <button type="button" className="btn ghost small" onClick={() => onReplacePhoto(lead)}><Frame size={12}/> Replace</button>
                  <button type="button" className="btn ghost small danger" title="Take this photo out of the collage"
                          onClick={() => setSpec({ photos: photosNow().filter((_, i) => i !== lead) })}><Trash2 size={12}/> remove</button>
                </div>
              </Section>
            </>}

            {/* ------------------------------------------------ A1–A4 · the whole collage */}
            <Section open={open} onToggle={toggleSection} id="arrangement" title="Arrangement" hint={`${arrangementSlots(spec).length} slots`}>
              {/* The arrangement picker is the app's: one block per family, each a labelled row of
                  thumbnail buttons drawn by `CollageArrangementThumb` from the *live* spec, so what you
                  click shows the arrangement your own photos would take. The previous version listed the
                  layout ids as text buttons — which is not a preview of anything, and looked like no
                  other control in the application. */}
              <div className="collage-arrangements">
                {ARRANGEMENT_FAMILIES.map(family => <div key={family.id} className="collage-arrangement-family">
                  <em>{family.label} <span>— {family.note}</span></em>
                  <div className="collage-choices collage-arrangement-thumbs">
                    {family.id === 'generated'
                      ? COLLAGE_LAYOUTS.map(l =>
                        <button key={l.id} type="button" className={spec.layout === l.id ? 'active' : ''} title={`${l.label} — ${l.hint}`} aria-pressed={spec.layout === l.id} onClick={() => goLayout(l.id)}>
                          <CollageArrangementThumb spec={spec} layout={l.id} photoCount={photos.length} />
                          <span>{l.label}</span>
                        </button>)
                      : COLLAGE_TEMPLATES.filter(t => t.family === family.id).map(t =>
                        <button key={t.id} type="button" className={spec.layout === 'template' && spec.template === t.id ? 'active' : ''} title={`${t.label} — ${t.hint}`} aria-pressed={spec.layout === 'template' && spec.template === t.id} onClick={() => goLayout('template', t.id)}>
                          <CollageArrangementThumb spec={spec} layout="template" template={t} photoCount={photos.length} />
                          <span>{t.label}</span>
                        </button>)}
                  </div>
                </div>)}
              </div>
              {/* The aspect every photo is cropped to unless it says otherwise — the app's own chips,
                  so the name and the hint are the ones the old popup and the render use. */}
              <div className="collage-choices-group">
                <span className="field-label">Photo shape<i className="group-note">{COLLAGE_SHAPES.find(s => s.id === spec.shape)?.hint}</i></span>
                <div className="collage-choices">{COLLAGE_SHAPES.map(s => <button key={s.id} type="button" className={spec.shape === s.id ? 'active' : ''} title={s.hint} onClick={() => setSpec({ shape: s.id })}>{s.label}</button>)}</div>
                <small>{COLLAGE_SHAPES.find(s => s.id === spec.shape)?.hint} — this is the default for every photo; give a single photo another shape in its own panel.</small>
              </div>
              {/* The gutter, only for the two layouts that have one — and with the same per-layout
                  default the shipped popup shows, so a slide that never wrote a gap reads the same
                  in both interfaces instead of claiming 0 in one and 1.6 in the other. */}
              {(spec.layout === 'honeycomb' || spec.layout === 'photowall') && <div className="cv2-row">
                <span className="cv2-lab">Gap</span>
                <NumberStepper value={spec.gap ?? (spec.layout === 'photowall' ? 0.7 : 1.6)} min={0} max={12} step={0.5} ariaLabel="Grid gap"
                               onChange={v => setSpec({ gap: v })}/>
                <span className="cv2-note">%</span>
              </div>}
              {photos.length > 1 && <div className="cv2-row">
                <span className="cv2-lab">Positions</span>
                <button type="button" className="cv2-tog" disabled={freeLayout}
                        title={freeLayout ? 'Free layout places photos by dragging them on the preview' : 'Reverse: the first photo takes the last position and so on'}
                        onClick={reversePositions}><ArrowLeftRight size={12}/> reverse</button>
                <button type="button" className="cv2-tog" disabled={freeLayout}
                        title={freeLayout ? 'Free layout places photos by dragging them on the preview' : 'Put the photos into random positions of the layout'}
                        onClick={randomPositions}><Shuffle size={12}/> random</button>
                <span className="cv2-note">the strip above the timing bars drags the same order</span>
              </div>}
              <div className="cv2-row">
                <span className="cv2-lab">Slots</span>
                <label title="How many photos the arrangement holds"><small>photos</small>
                  <input type="number" min={1} max={MAX_COLLAGE_PHOTOS} step={1} value={photos.length}
                         onChange={event => {
                           const keep = Math.max(1, Math.min(MAX_COLLAGE_PHOTOS, Number(event.target.value) || 1))
                           if (photos.length > keep) setSpec({ photos: photosNow().slice(0, keep) })
                           else onPickPhotos()
                         }}/></label>
              </div>
            </Section>

            {/* ============================ the pile-wide entrances and exits, with the app's
                own browsers (the settings this popup was missing, in the app's own chrome) ==== */}
            <Section open={open} onToggle={toggleSection} id="motion" title="Collage motion" hint={`${animLabelOf(spec.animation)} in · ${exitLabel(exitChosen)} out`}>
              <div className="collage-anim-pick">
                <AnimPicker value={spec.animation} ariaLabel="Photo entrance" onChange={anim => setSpec({ animation: anim })}/>
                <button type="button" className="btn ghost small" disabled={!photos.length}
                        title="Give every unlocked photo its own entrance, picked at random from the families ticked below. The names are written onto the photos, so what you see is what the MP4 renders — and a photo you locked keeps its own."
                        onClick={() => roll('enter', true)}><Shuffle size={12}/> Random</button>
              </div>
              <small className="collage-anim-hint">{animHint(spec.animation, false)}</small>
              <div className="cv2-row">
                <span className="cv2-lab">Arrival</span>
                <label title="How long every photo takes to arrive. This writes each photo's own `arrived` — the field the bar drags — so the stepper and the bar can never disagree about who owns the arrival, and a photo you have already dragged simply moves to the same length. The slide length follows."><small>all arrive in</small>
                  <NumberStepper value={arrivalProbe >= 0 ? Math.round(entranceLength(spec, arrivalProbe) * 100) / 100 : MIN_ENTRANCE_WINDOW}
                                 min={MIN_ENTRANCE_WINDOW} max={20} step={0.05} suffix="s" ariaLabel="Arrival length for every photo"
                                 onChange={setAllArrivals}/></label>
                {animHasDirection(spec.animation) && <button type="button" className={`cv2-tog${spec.animDir === 1 ? ' on' : ''}`}
                  title="Run the arrival from the other side — a wipe up becomes a wipe down"
                  onClick={() => setSpec({ animDir: spec.animDir === 1 ? undefined : 1 })}>from the other side</button>}
                <span className="cv2-note">{!photos.length ? `${COLLAGE_LAYOUTS_ALL.length} arrangements, ${animLabelOf(spec.animation)} for all of them`
                  : arrivalProbe < 0 ? 'every photo keeps its own arrival, so this sets nothing'
                  : `${arrivalLabel(arrivalProbe)} ${entranceLength(spec, arrivalProbe).toFixed(2)}s after it appears — drag an arrived line, or set them all here`}</span>
              </div>
              <div className="cv2-row">
                <span className="cv2-lab">While</span>
                {([['depth', 'Depth push-back', 'photos already landed shrink back and dim a little as each new one lands'],
                   ['kenBurns', 'Ken Burns', 'each photo slowly pans and zooms after it lands'],
                   ['sway', 'Idle sway', 'a gentle corkboard wobble once photos have landed']] as const).map(([key, label, hint]) =>
                  <button type="button" key={key} className={`cv2-tog${spec[key] === true ? ' on' : ''}`}
                          title={`${label} — ${hint}. A photo can still answer for itself in its own panel.`}
                          onClick={() => setSpec({ [key]: spec[key] === true ? undefined : true } as Partial<CollageSpec>)}>{label}</button>)}
              </div>
              <div className="collage-shuffle-scope">
                <span className="scope-lead">Random picks from</span>
                {ANIM_FAMILIES.map(f => {
                  const on = (spec.animFamilies ?? ANIM_FAMILIES).includes(f)
                  return <button type="button" key={f} className={`cv2-tog${on ? ' on' : ''}`}
                          aria-pressed={on} title={`${ANIM_FAMILY_LABEL[f]} — click to ${on ? 'leave it out of' : 'put it back in'} the random pick`}
                          onClick={() => {
                            const cur = spec.animFamilies ?? [...ANIM_FAMILIES]
                            const next = on ? cur.filter(x => x !== f) : [...new Set([...cur, f])]
                            // all of them on is the default, so it is not written at all
                            setSpec({ animFamilies: next.length === ANIM_FAMILIES.length ? undefined : next })
                          }}>{ANIM_FAMILY_LABEL[f]}</button>
                })}
                <button type="button" className={`cv2-tog${spec.animOneOfEach ? ' on' : ''}`} aria-pressed={spec.animOneOfEach === true}
                        title="No two photos arrive the same way, as long as the pool has enough names for them."
                        onClick={() => setSpec({ animOneOfEach: spec.animOneOfEach ? undefined : true })}>no repeats</button>
                {spec.animSeed !== undefined && <button type="button" className="btn ghost tiny"
                  title={`The roll that made this set used seed ${spec.animSeed}. Replay repeats exactly that one; Random picks a new seed.`}
                  onClick={() => { roll('enter', false); roll('exit', false) }}>seed {spec.animSeed} · replay both lanes</button>}
              </div>
              <div className="collage-choices">{COLLAGE_EXIT_ROWS.map(e => <button key={e.id} type="button" className={exitChosen === e.id ? 'active' : ''} title={e.hint} onClick={() => setSpec({ exit: e.id === 'none' ? undefined : e.id as CollageExit })}>{e.label}</button>)}</div>
              <div className="collage-anim-pick">
                <AnimPicker phase="out" value={exitChosen === 'none' ? undefined : exitChosen as CollageAnimation} ariaLabel="Photo exit"
                            onChange={() => undefined} onChangeExit={id => setSpec({ exit: id === 'none' ? undefined : id as CollageExitChoice })}/>
                <button type="button" className="btn ghost small" disabled={!photos.length}
                        title="Give every unlocked photo its own departure, picked at random from the families ticked above: an exit is an arrival, so the pool and the seed are shared."
                        onClick={() => roll('exit', true)}><Shuffle size={12}/> Random</button>
              </div>
              <small className="collage-anim-hint">{animHint(exitChosen, true)}</small>
              {hasExit && <div className="cv2-row">
                <span className="cv2-lab">Departure</span>
                <label title="How fast the photos leave: scales each photo's fly — and the arrival a chosen exit replays — together with the gap between photos. The slide length follows. A photo with both of its departure lines set leaves on that span instead, and this multiplier does not move it."><small>speed</small>
                  <input type="range" min={0.05} max={2} step={0.05} value={exitSpeed(spec)}
                         onChange={event => { const v = Math.round(Number(event.target.value) * 20) / 20; setSpec({ exitSpeed: v === 1 ? undefined : v }) }}/>
                  <b>{exitSpeed(spec).toFixed(2)}×</b></label>
                <button type="button" className={`cv2-tog${spec.exitReverse === true ? ' on' : ''}`}
                        title="Flip the order the photos leave: the last (top) photo disappears first instead of the first one."
                        onClick={() => setSpec({ exitReverse: spec.exitReverse ? undefined : true })}>reverse order</button>
                <span className="cv2-note">{exitTotal(spec).toFixed(2)}s of leaving · the tiles above play the departure the preview and the MP4 run{(() => {
                  // The same reason the entrance has no speed here: two authored lines ARE the timing, and
                  // a multiplier the bar has already overridden has to say so rather than simply go quiet.
                  const owned = photos.filter((_photo, i) => photoLeave(spec, i) !== undefined
                    && photoUntil(spec, i) !== undefined).length
                  return owned ? ` · ${owned} ${owned === 1 ? 'leaves' : 'leave'} on their own lines` : ''
                })()}</span>
              </div>}
            </Section>

            {/* ==================== the slide's own length, variation and dressing ============ */}
            <Section open={open} onToggle={toggleSection} id="slide" title="Slide" hint={`${total.toFixed(2)}s · seed ${spec.seed}`}>
              <div className="cv2-row">
                <span className="cv2-lab">Hold after last</span>
                <NumberStepper value={spec.hold ?? 2} min={0} max={60} step={0.5} ariaLabel="Hold after the last photo"
                               onChange={v => setSpec({ hold: Math.max(0, v) })}/>
                <span className="cv2-note">How long the photos stay on screen after the last one lands. A time written into a row outranks it — the hold is a floor, never an addition.</span>
              </div>
              <div className="cv2-row">
                <span className="cv2-lab">Every photo</span>
                {anyEntrance && <label title="Set every photo's wait to the same value"><small>waits</small>
                  <NumberStepper value={photos.length ? photoDelay(spec, 0) : 0.5} min={0} max={30} step={0.5} ariaLabel="Wait for every photo" onChange={setAllWaits}/></label>}
                {anyEntrance && <button type="button" className="cv2-tog" title="Reset every wait to the even auto-stagger" onClick={spreadEvenly}>spread evenly</button>}
                {photos.length > 0 && <label title="Scale the whole collage while preserving the current relative sizes"><small>all sizes</small>
                  <input type="range" className="collage-all-size-slider" min={50} max={300} step={1} value={averageSize} aria-label="Scale all photo sizes together"
                         onChange={event => setAllSizes(Number(event.target.value) / 100)}/>
                  <b>{averageSize}%</b></label>}
                <button type="button" className="cv2-tog" title="Reset every photo to the layout's default size" onClick={resetSizes}>reset sizes</button>
              </div>
              <div className="collage-choices">{COLLAGE_STICKERS.map(s => <button key={s.id} type="button" className={(spec.stickers ?? 'none') === s.id ? 'active' : ''} title={s.hint} onClick={() => setSpec({ stickers: s.id === 'none' ? undefined : s.id as CollageStickers })}>{s.label}</button>)}</div>
              <small>{COLLAGE_STICKERS.find(s => s.id === (spec.stickers ?? 'none'))?.hint}</small>
              <div className="collage-choices">{COLLAGE_CAMERAS.map(c => <button key={c.id} type="button" className={(spec.camera ?? 'none') === c.id ? 'active' : ''} title={c.hint} onClick={() => setSpec({ camera: c.id === 'none' ? undefined : c.id })}>{c.label}</button>)}</div>
              <small>{COLLAGE_CAMERAS.find(c => c.id === (spec.camera ?? 'none'))?.hint}</small>
              <div className="collage-seed">
                <NumberStepper value={spec.seed} min={1} max={999999} step={1} ariaLabel="Layout seed" onChange={v => setSpec({ seed: Math.max(1, Math.round(v)) || 1 })}/>
                <button type="button" className="btn ghost" title="Re-roll the seeded arrangement — the same number always gives the same layout"
                        onClick={() => setSpec({ seed: 1 + Math.floor(Math.random() * 9999) })}><Shuffle size={13}/> Shuffle</button>
              </div>
              <small>{spec.layout === 'free' ? 'Free layout ignores the seed — drag the photos on the preview, and turn them with the knob on the selected one.'
                : spec.layout === 'template' ? `${template.label}: ${slotDelta > 0 ? `${slotDelta} extra photo${slotDelta === 1 ? '' : 's'} overlay the slots` : slotDelta < 0 ? `${-slotDelta} slot${slotDelta === -1 ? '' : 's'} still empty` : 'every slot filled'}. Shuffle does not move them; pick another page instead.`
                : 'The seed pins the layout: the same number always arranges the photos identically, in the preview and in the MP4.'}</small>
            </Section>

            {/* ================================== the frame default ========================== */}
            <Section open={open} onToggle={toggleSection} id="frame" title="Frame" hint={defFrame.shape ?? 'rect'}>
              <div className="collage-choices">{COLLAGE_FRAMES.map(f => <button key={f.id} type="button" className={defFrame.shape === f.id ? 'active' : ''} title={f.hint} onClick={() => setFrame({ shape: f.id })}>{f.label}</button>)}</div>
              <small>{COLLAGE_FRAMES.find(f => f.id === defFrame.shape)?.hint} — this is the default for every photo; override one in its own panel.</small>
              {defFrame.shape !== 'none' && <div className="cv2-row">
                <span className="cv2-lab">Border</span>
                <label title="Border thickness, as a share of the frame's width"><small>width</small>
                  <NumberStepper value={defFrame.width ?? 0.5} min={0} max={12} step={0.1} ariaLabel="Frame thickness" onChange={v => setFrame({ width: Math.round(v * 10) / 10 })}/></label>
                <label title="Border colour"><small>colour</small>
                  <input type="color" value={`#${String(defFrame.color ?? 'ffffff').replace('#', '').slice(0, 6)}`} onChange={event => setFrame({ color: event.target.value })}/></label>
                {defFrame.shape === 'rounded' && <label title="Corner radius, as a share of the shorter side"><small>radius</small>
                  <NumberStepper value={defFrame.radius ?? 5} min={0} max={50} step={1} ariaLabel="Corner radius" onChange={v => setFrame({ radius: v })}/></label>}
              </div>}
              <button type="button" className={`cv2-tog${defFrame.shadow !== false ? ' on' : ''}`}
                      title="A soft drop shadow under each photo's mat"
                      onClick={() => setFrame({ shadow: defFrame.shadow === false })}>drop shadow</button>
            </Section>

            {/* ==================================== beat sync ================================== */}
            <Section open={open} onToggle={toggleSection} id="beats" title="Beat sync" hint={beatsReady ? `${spec.beats?.length} beats` : 'off'}>
              <button type="button" className={`cv2-tog${spec.beatSync === true ? ' on' : ''}`} disabled={!anyEntrance}
                      aria-pressed={spec.beatSync === true}
                      title="Turn on to roll every photo landing forward to the next beat of the soundtrack — photos can share a beat, the 'pile lands on the drop' reveal."
                      onClick={() => setSpec({ beatSync: spec.beatSync === true ? undefined : true })}><Clock3 size={12}/> snap to the music</button>
              <p className="cv2-note">{beatHint}</p>
              {/* One studio, one data path: `useCollageBeats` is the shipped popup's own, so the marker
                  list, the authored lock and the kept-range maths are the same here as there. */}
              {spec.beatSync === true && <BeatStudioPanel spec={specNow()} span={Math.max(0.5, total)} peaks={beatPeaks}
                authored={spec.beatsAuthored === true}
                status={beatStatus === 'analysing' ? 'Reading the soundtrack…' : beatStatus === 'nomusic' ? 'No soundtrack to read.' : undefined}
                onWrite={patch => setSpec(patch)} onDetect={reanalyseBeats}
                onApplyAbove={() => onApplyMarkers?.({ beats: spec.beats ?? [], ...(spec.beatsOff?.length ? { beatsOff: spec.beatsOff } : {}) })}/>}
            </Section>

            <Section open={open} onToggle={toggleSection} id="background" title="Background">
              {spec.backgroundImage
                ? <div className="cv2-bg">
                  <img src={photoUrl({ path: spec.backgroundImage })} alt=""/>
                  <label title="Soften the background so the photos stand out"><span>Blur</span>
                    <input type="range" min={0} max={100} step={1} value={Math.round(Math.max(0, Math.min(1, spec.backgroundBlur ?? 0)) * 100)}
                           onChange={event => setSpec({ backgroundBlur: Number(event.target.value) / 100 })}/><b>{Math.round(Math.max(0, Math.min(1, spec.backgroundBlur ?? 0)) * 100)}%</b></label>
                  <div className="collage-choices">{COLLAGE_BG_FITS.map(f => (
                    <button type="button" key={f.id} className={(spec.backgroundFit ?? 'fill') === f.id ? 'active' : ''} title={f.hint} onClick={() => setSpec({ backgroundFit: f.id })}>{f.label}</button>
                  ))}</div>
                  <div className="cv2-actions">
                    <button type="button" className="btn ghost small" onClick={onPickBackground}>Replace…</button>
                    {onEditBackground && <button type="button" className="btn ghost small" onClick={onEditBackground}>Edit picture</button>}
                    <button type="button" className="btn ghost small" onClick={() => setSpec({ backgroundImage: undefined, backgroundBlur: undefined, backgroundFit: undefined, backgroundLook: undefined })}>Use colour</button>
                  </div>
                </div>
                : <label className="cv2-inline"><span>Colour</span>
                  <input type="color" value={/^#[0-9a-fA-F]{6}$/.test(item.frameBackground || '') ? item.frameBackground : '#2e3138'}
                         onChange={event => livePatch({ frameBackground: event.target.value })}/>
                  <button type="button" className="btn ghost small" onClick={onPickBackground}><ImageIcon size={12}/> Picture…</button></label>}
              {timeline.length > 0 && <div className="cv2-thumbs">
                {timeline.slice(0, 16).map(p => <img key={p.key} src={photoUrl({ path: p.path })} alt={p.name} loading="lazy" title={`${p.name} · slide ${p.slide}`}
                                                     onClick={() => setSpec({ backgroundImage: p.path })}/>)}
              </div>}
            </Section>

            <Section open={open} onToggle={toggleSection} id="captions" title="Captions" hint="style and effects live in the caption editor">
              {/* The line itself, not only the way to its editor: the shipped popup lets you type the
                  caption here, and `item.text` is the field both engines draw. */}
              <textarea value={item.text ?? ''} placeholder="Add a caption on top of the photos…" onChange={event => livePatch({ text: event.target.value })}/>
              <div className="cv2-actions">
                <button type="button" className="btn ghost small" onClick={onOpenCaption}><Pencil size={11}/> Style &amp; effects…</button>
              </div>
              <p className="cv2-note">The slide's own title lives in the caption editor above. The line that rides a single photo — through its window, its tilt and its opacity — is in the photo's own panel, and both engines draw it from the same five numbers.</p>
            </Section>

            <Section open={open} onToggle={toggleSection} id="batch" title="Apply to all · Randomise">
              <div className="cv2-lab">Copy the picked photo to every photo</div>
              <div className="collage-choices">
                {(['size', 'rot', 'shape', 'anim', 'exit', 'delay', 'opacity'] as (keyof CollagePhoto)[]).map(key => (
                  <button type="button" key={key} disabled={lead === null} onClick={() => applyToAll(key)}
                          title={lead === null ? 'Pick a photo first' : `Every photo gets photo ${lead + 1}'s ${key}`}>{key}</button>
                ))}
                <button type="button" disabled={lead === null} onClick={() => applyToAll('frame')}>frame</button>
              </div>
              <div className="cv2-lab">A different value per photo</div>
              <div className="collage-choices">
                <button type="button" className={spec.randomSize === true ? 'active' : ''}
                        title="Let the render pick each mat's size from the seed, between the two numbers under this row — and drop any size a photo already has, which would overrule it"
                        onClick={() => setSpec(spec.randomSize === true
                          ? { randomSize: undefined }
                          : { randomSize: true, photos: photosNow().map(photo => { const { size, ...rest } = photo; return rest as CollagePhoto }) })}><Dice1 size={12}/> sizes</button>
                <button type="button" onClick={() => roll('enter', true)}><Dice1 size={12}/> entrances</button>
                <button type="button" onClick={() => roll('exit', true)}><Dice1 size={12}/> exits</button>
                <button type="button" onClick={() => setSpec({ photos: photosNow().map((p, i) => ({ ...p, rot: Math.round((hash01(Number(spec.seed) || 1, i, 43) - 0.5) * 160) / 10 })) })}><Dice1 size={12}/> tilts</button>
                <button type="button" onClick={() => setSpec({ photos: photosNow().map((p, i) => ({ ...p, delay: Math.round(defaultDelay(photosNow().length, i) * 100) / 100 })) })}><Dice1 size={12}/> waits</button>
                <button type="button" onClick={() => setSpec({ animFamilies: ANIM_FAMILIES, animSeed: undefined })}
                        title="Roll the whole entrance catalogue, not just the five classic ones"><Dices size={12}/> everything</button>
              </div>
              <div className="cv2-row">
                <span className="cv2-lab">Random sizes</span>
                <label title="The smallest mat the seed may pick, as a share of the arrangement's own size"><small>min</small>
                  <input type="range" min={50} max={150} step={5} value={Math.round((spec.randomSizeMin ?? 0.7) * 100)}
                         onChange={event => setSpec({ randomSize: true, randomSizeMin: Math.min(Number(event.target.value), Math.round((spec.randomSizeMax ?? 1.3) * 100)) / 100 })}/>
                  <b>{Math.round((spec.randomSizeMin ?? 0.7) * 100)}%</b></label>
                <label title="The largest mat the seed may pick"><small>max</small>
                  <input type="range" min={50} max={150} step={5} value={Math.round((spec.randomSizeMax ?? 1.3) * 100)}
                         onChange={event => setSpec({ randomSize: true, randomSizeMax: Math.max(Number(event.target.value), Math.round((spec.randomSizeMin ?? 0.7) * 100)) / 100 })}/>
                  <b>{Math.round((spec.randomSizeMax ?? 1.3) * 100)}%</b></label>
                <span className="cv2-note">The range the render and the preview both pick from — `photoSize()` derives it from the seed, so the same project replays the same sizes. A photo given an explicit size above keeps it.</span>
              </div>
            </Section>
          </aside>
        </div>
        <div className="modal-foot">
          <span>{photos.length} of {MAX_COLLAGE_PHOTOS} photos · seed {spec.seed} · {total.toFixed(2)}s · snapped to 1/{rate}s</span>
          <CollageInterfaceAction current="bars" onSwitch={onSwitchEditor}/>
          <CollageBuildNote/>
          <button className="btn ghost" onClick={onClose}>Cancel</button>
          <button className="btn dark" disabled={!photos.length} onClick={onSave}>Done</button>
        </div>
      </div>
    </PopupBackdrop>
  )
}
