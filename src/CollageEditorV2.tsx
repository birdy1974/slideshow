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
import { useMemo, useRef, useState } from 'react'
import { ChevronDown, Dice1, Dices, Eye, EyeOff, Frame, ImageIcon, Lock, Pencil, RotateCcw, Trash2, Unlock } from 'lucide-react'
import { CollageSlideStage, CollageGroupHead, ARRANGEMENT_FAMILIES, COLLAGE_LAYOUTS } from './App'
import { CollageArrangementThumb } from './CollageArrangementThumb'
import { FontPicker } from './FontPicker'
import { CollageTimingBars } from './CollageTimingBars'
import { PopupBackdrop } from './layers'
import { CollageMatchPanel } from './CollageMatchPanel'
import type { BarLane } from './CollageTimingBars'
import { LANE_FPS, beginWrite, nextSelection, recordWrite } from './CollageLaneMath'
import type { BurstSlot } from './CollageLaneMath'
import type { CollageAnimation, CollageBgFit, CollageCaption, CollageCaptionFull, CollageExit, CollageExitChoice, CollageFrame, CollageFrameShape, CollagePhoto, CollageSpec } from './collageCore'
import {
  ANIM_FAMILIES, COLLAGE_ANIM_IDS_ALL, COLLAGE_BG_FITS, COLLAGE_EXIT_ROWS, COLLAGE_FRAME_SHAPES,
  CAPTION_DEFAULTS, captionFontFamily, COLLAGE_LAYOUTS_ALL, COLLAGE_SHAPES, MAX_COLLAGE_PHOTOS, animLabelOf, animSpeed, arrangementSlots,
  COLLAGE_TEMPLATES, freeFromDisplayed,
  baseDuration, collageDuration, collageShuffle, defaultDelay, entranceLength, exitChoice,
  exitFlyLength, exitSpeed, hash01, photoAnim, photoDelay, photoFrame, photoHidden,
  cleanCaption, photoCaption, photoLand, photoLeave, photoLocked, photoMirror, photoOpacity, photoSwitchState, photoTilt,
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
   *  whole point of the lock. `undefined` removes the field, so the photo inherits again. */
  const setField = (index: number, key: keyof CollagePhoto, value: unknown) => {
    const targets = selected.includes(index) && selected.length > 1 ? selected : [index]
    const list = photosNow()
    setSpec({
      photos: list.map((p, i) => {
        if (!targets.includes(i) || photoLocked({ photos: list } as CollageSpec, i)) return p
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
    setSpec({
      photos: list.map((p, i) => {
        if (!targets.includes(i) || photoLocked({ photos: list } as CollageSpec, i)) return p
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
  const setCaption = (index: number, change: Partial<CollageCaption>) => {
    const cap = { ...(photoCaption(specNow(), index) ?? ({} as CollageCaptionFull)), ...change }
    setField(index, 'caption', cap.text && cap.text.trim() ? cap : undefined)
  }
  const setLaneSeconds = (index: number, lane: BarLane, seconds: string) => {
    const v = seconds === '' ? NaN : Number(seconds)
    setField(index, lane as keyof CollagePhoto, Number.isFinite(v) && v >= 0 ? Math.round(Math.min(600, v) * 1000) / 1000 : undefined)
  }

  const [selected, setSelected] = useState<number[]>([])
  const [open, setOpen] = useState<Record<string, boolean>>({ timing: true, photo: true, arrangement: false, background: false, captions: false, batch: false })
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
  const Section = ({ id, title, hint, children }: { id: string, title: string, hint?: string, children: React.ReactNode }) => (
    <div className={`collage-choices-group${open[id] ? '' : ' closed'}`}>
      <CollageGroupHead id={id} open={!!open[id]} onToggle={toggleSection} note={hint}>{title}</CollageGroupHead>
      {open[id] && children}
    </div>
  )

  const defFrame = photoFrame(spec, null)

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
            {onSwitchEditor && <button type="button" className="btn ghost small" title="Close this one and open the collage editor the app has always had" onClick={onSwitchEditor}>Original editor</button>}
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
                               onRotatePhoto={(i, degrees) => setField(i, 'rot', degrees)}/>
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
            <CollageTimingBars spec={spec} duration={total} selected={selected} onSelected={setSelected}
                               onChange={setLaneSeconds} fps={rate} order={shown}
                               tail={Number(item.transitionTime) || 0}/>
          </div>

          {/* ------------------------------------------------- 4 · the picked photo */}
          <aside>
            {!focus && <p className="cv2-empty">Pick a photo above — its size, tilt, entrances, frame and extras come here, and every timing handle below acts on the photos you have selected.</p>}
            {focus && lead !== null && <>
              <Section id="photo" title={`Photo ${lead + 1}`} hint="size · tilt · entrances · frame">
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
                  <label title="The instant this photo appears. Blank = the pile's stagger."><span>Appears at</span>
                    <input type="number" min={0} step={String(1 / rate)} value={focus.at ?? ''} placeholder="auto"
                           onChange={event => setLaneSeconds(lead, 'at', event.target.value)}/><b>s</b></label>
                  <label title="The instant this photo is fully gone, which is where the slide can end."><span>Gone by</span>
                    <input type="number" min={0} step={String(1 / rate)} value={photoUntil(spec, lead) ?? ''} placeholder="auto"
                           onChange={event => setLaneSeconds(lead, 'until', event.target.value)}/><b>s</b></label>
                </div>

                <div className="cv2-row">
                  <span className="cv2-lab">Entrance</span>
                  <select value={photoAnim(spec, lead)} onChange={event => setField(lead, 'anim', event.target.value || undefined)}>
                    <option value="">inherit the collage</option>
                    {COLLAGE_ANIM_IDS_ALL.map(id => <option key={id} value={id}>{animLabelOf(id)}</option>)}
                  </select>
                  <label title="How fast this photo's entrance runs"><small>speed</small>
                    <input type="range" min={0.25} max={4} step={0.05} value={animSpeed(spec, lead)}
                           onChange={event => setField(lead, 'animSpeed', Number(event.target.value) === 1 ? undefined : Number(event.target.value))}/>
                    <b>{animSpeed(spec, lead).toFixed(2)}×</b></label>
                  <span className="cv2-note">{entranceLength(spec, lead).toFixed(2)}s of arriving · {photoDelay(spec, lead).toFixed(2)}s wait</span>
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

                <div className="cv2-row">
                  <span className="cv2-lab">Exit</span>
                  <select value={exitChoice(spec, lead)} onChange={event => setField(lead, 'exit', event.target.value || undefined)}>
                    <option value="">inherit the collage</option>
                    {COLLAGE_EXIT_ROWS.map(row => <option key={row.id} value={row.id as CollageExit}>{row.label}</option>)}
                  </select>
                  <label title="How fast the departures run"><small>speed</small>
                    <input type="range" min={0.25} max={4} step={0.05} value={exitSpeed(spec)}
                           onChange={event => setSpec({ exitSpeed: Number(event.target.value) })}/>
                    <b>{exitSpeed(spec).toFixed(2)}×</b></label>
                  <span className="cv2-note">{exitFlyLength(spec, lead).toFixed(2)}s of leaving</span>
                </div>

                <div className="cv2-row">
                  <span className="cv2-lab">Shape</span>
                  <select value={focus.shape ?? ''} onChange={event => setField(lead, 'shape', event.target.value || undefined)}>
                    <option value="">arrangement's</option>
                    {COLLAGE_SHAPES.map(s => <option key={s} value={s}>{s}</option>)}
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
                <div className="cv2-caption">
                  <label className="cv2-cap-text"><span>Caption</span>
                    <input type="text" maxLength={120} placeholder="one line under this photo — it arrives, tilts, dims and leaves with it"
                           value={photoCaption(spec, lead)?.text ?? ''}
                           onChange={event => setCaption(lead, { text: event.target.value })}/></label>
                  {photoCaption(spec, lead) && (() => {
                    const cap = photoCaption(spec, lead)!
                    return <>
                      <div className="cv2-row">
                        <label title="How big the line is as a share of the mat's width — the same fraction the render hands to drawtext"><span>Size</span>
                          <input type="range" min={0.02} max={0.16} step={0.005} value={cap.size ?? CAPTION_DEFAULTS.size}
                                 onChange={event => setCaption(lead, { size: Number(event.target.value) })}/>
                          <b>{Math.round((cap.size ?? CAPTION_DEFAULTS.size) * 1000) / 10}%</b></label>
                        <label title="Text colour"><small>colour</small>
                          <input type="color" value={cap.color ?? CAPTION_DEFAULTS.color}
                                 onChange={event => setCaption(lead, { color: event.target.value })}/></label>
                        <span className="cv2-lab">Style</span>
                        <div className="collage-choices">{(['plain', 'outline', 'band'] as const).map(style => (
                          <button type="button" key={style} className={(cap.style ?? 'plain') === style ? 'active' : ''}
                                  onClick={() => setCaption(lead, { style })}>{style}</button>))}</div>
                        <span className="cv2-lab">Align</span>
                        <div className="collage-choices">{(['left', 'center', 'right'] as const).map(align => (
                          <button type="button" key={align} className={(cap.align ?? 'center') === align ? 'active' : ''}
                                  onClick={() => setCaption(lead, { align })}>{align}</button>))}</div>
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
                          {cleanCaption(focus.caption)?.font !== undefined && <button type="button" className="cv2-unset"
                                      title={`Use the slide's own font instead (${captionFontFamily(null, (item as { fontFamily?: string }).fontFamily)})`}
                                      onClick={() => setCaption(lead, { font: undefined })}><RotateCcw size={12}/> slide's</button>}
                        </div>
                      </div>
                      <div className="cv2-actions">
                        <button type="button" className="btn ghost small" onClick={() => setField(lead, 'caption', undefined)}>No caption</button>
                        <button type="button" className="btn ghost small" onClick={() => applyToAll('caption')}
                                title={`Every photo gets photo ${lead + 1}'s caption line`}>Copy to all</button>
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
                          onClick={() => setField(lead, 'locked', !photoLocked(spec, lead) || undefined)}
                          title="A locked photo takes no group edit and no drag">
                    {photoLocked(spec, lead) ? <Lock size={12}/> : <Unlock size={12}/>} lock</button>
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
            <Section id="arrangement" title="Arrangement" hint={`${arrangementSlots(spec).length} slots`}>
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
              <div className="cv2-row">
                <span className="cv2-lab">Shape</span>
                <select value={spec.shape} onChange={event => setSpec({ shape: event.target.value as CollageSpec['shape'] })}>
                  {COLLAGE_SHAPES.map(s => <option key={s} value={s}>{s}</option>)}
                </select>
                <label title="How many photos the arrangement holds"><small>photos</small>
                  <input type="number" min={1} max={MAX_COLLAGE_PHOTOS} step={1} value={photos.length}
                         onChange={event => {
                           const keep = Math.max(1, Math.min(MAX_COLLAGE_PHOTOS, Number(event.target.value) || 1))
                           if (photos.length > keep) setSpec({ photos: photosNow().slice(0, keep) })
                           else onPickPhotos()
                         }}/></label>
              </div>
            </Section>

            <Section id="background" title="Background">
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

            <Section id="captions" title="Captions" hint="style and effects live in the caption editor">
              <div className="cv2-actions">
                <button type="button" className="btn ghost small" onClick={onOpenCaption}>Open the caption editor</button>
              </div>
              <p className="cv2-note">The slide's own title lives in the caption editor above. The line that rides a single photo — through its window, its tilt and its opacity — is in the photo's own panel, and both engines draw it from the same five numbers.</p>
            </Section>

            <Section id="batch" title="Apply to all · Randomise">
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
          <button className="btn ghost" onClick={onClose}>Cancel</button>
          <button className="btn dark" disabled={!photos.length} onClick={onSave}>Done</button>
        </div>
      </div>
    </PopupBackdrop>
  )
}
