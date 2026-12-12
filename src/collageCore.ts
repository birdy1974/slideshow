// Photo-collage layout + choreography — the JavaScript twin of
// backend/app/collage.py. Both engines turn the same collage spec (stored on
// a text-frame item as `collage`) into the same placements and the same
// per-photo motion, so the editor preview and the MP4 agree.
//
// Everything here is pure maths on frame percentages:
//   cx / cy / w   — mat centre x/y and mat width, in % of the frame
//   dx            — x offset in % of the frame WIDTH
//   dy            — y offset in % of the frame HEIGHT
//   rot           — degrees (clockwise, CSS convention)
// The engines convert to their own pixels: CSS in the preview, FFmpeg
// filter expressions in the renderer.

export type CollageLayout = 'stack' | 'grid' | 'scatter' | 'filmstrip' | 'fan' | 'masonry' | 'free' | 'template' | 'honeycomb' | 'zigzag' | 'arc' | 'photowall' | 'booth' | 'silhouette' | 'cube'
// ---------------------------------------------------------------------------
/** The kinds offered in the picker. */
export type CollageRevealKind =
  | 'wipeUp' | 'wipeDown' | 'wipeLeft' | 'wipeRight'
  | 'diagDownRight' | 'diagDownLeft'
  | 'iris' | 'irisOut' | 'clock' | 'pinwheel'
  | 'blindsDown' | 'blindsRight' | 'mosaic' | 'mosaicOut'
  | 'diamond' | 'curtain'

/** Every id, in the order the picker lists them. */
export const COLLAGE_REVEALS: CollageRevealKind[] = [
  'wipeUp', 'wipeDown', 'wipeLeft', 'wipeRight',
  'diagDownRight', 'diagDownLeft',
  'iris', 'irisOut', 'clock', 'pinwheel',
  'blindsDown', 'blindsRight', 'mosaic', 'mosaicOut',
  'diamond', 'curtain',
]

export type RevealFamily = 'linear' | 'curtain' | 'diamond' | 'radial' | 'wedge' | 'repeat' | 'mosaic'

export interface RevealGeom {
  fam: RevealFamily
  label: string
  hint: string
  /** Axis `dir: 1` mirrors on; 'none' = reversing changes nothing visible. */
  mirror: 'x' | 'y' | 'both' | 'none'
  /** Bars / grid divisions / wedge count, for the tiled families. */
  n?: number
  /** Sweep the other way round: what is uncovered last becomes what is left. */
  out?: boolean
  /** Direction the uncovered side grows toward, degrees clockwise from up. */
  angle?: number
  /** Whether the picker offers the reverse toggle for this one. */
  reversible?: boolean
}

export const COLLAGE_REVEAL_GEOM: Record<CollageRevealKind, RevealGeom> = {
  wipeUp: { fam: 'linear', label: 'Wipe up', hint: 'Uncovered from the bottom edge upward', mirror: 'y', angle: 0, reversible: true },
  wipeDown: { fam: 'linear', label: 'Wipe down', hint: 'Uncovered from the top edge downward', mirror: 'y', angle: 180, reversible: true },
  wipeLeft: { fam: 'linear', label: 'Wipe left', hint: 'Uncovered from the right edge leftward', mirror: 'x', angle: 270, reversible: true },
  wipeRight: { fam: 'linear', label: 'Wipe right', hint: 'Uncovered from the left edge rightward', mirror: 'x', angle: 90, reversible: true },
  diagDownRight: { fam: 'linear', label: 'Diagonal down-right', hint: 'Uncovered along the diagonal from the top-left corner', mirror: 'both', angle: 135, reversible: true },
  diagDownLeft: { fam: 'linear', label: 'Diagonal down-left', hint: 'Uncovered along the diagonal from the top-right corner', mirror: 'both', angle: 225, reversible: true },
  iris: { fam: 'radial', label: 'Iris in', hint: 'A circle opening from the centre out', mirror: 'none' },
  irisOut: { fam: 'radial', label: 'Iris out', hint: 'The edges closing in on the centre', mirror: 'none', out: true },
  clock: { fam: 'wedge', label: 'Clock', hint: 'A pie sweeping round from twelve o’clock', mirror: 'x', n: 1, reversible: true },
  pinwheel: { fam: 'wedge', label: 'Pinwheel', hint: 'Four wedges sweeping round together', mirror: 'x', n: 4, reversible: true },
  blindsDown: { fam: 'repeat', label: 'Blinds', hint: 'Horizontal slats opening one after another, top first', mirror: 'y', n: 6, reversible: true },
  blindsRight: { fam: 'repeat', label: 'Blinds across', hint: 'Vertical slats opening left to right', mirror: 'x', n: 6, reversible: true },
  mosaic: { fam: 'mosaic', label: 'Mosaic in', hint: 'A grid of tiles appearing from their own centres', mirror: 'both', n: 4, reversible: true },
  mosaicOut: { fam: 'mosaic', label: 'Mosaic out', hint: 'The grid closing tile by tile onto the centre', mirror: 'both', n: 4, out: true, reversible: true },
  diamond: { fam: 'diamond', label: 'Diamond', hint: 'A diamond opening from the centre', mirror: 'none' },
  curtain: { fam: 'curtain', label: 'Curtain', hint: 'Two halves drawing open from the middle', mirror: 'x', reversible: true },
}

/** Seconds one reveal takes at speed 1. The tiled and round ones need a touch
 *  longer than a wipe to read as what they are. */
export const COLLAGE_REVEAL_LENGTH: Record<CollageRevealKind, number> = {
  wipeUp: 0.5, wipeDown: 0.5, wipeLeft: 0.5, wipeRight: 0.5,
  diagDownRight: 0.55, diagDownLeft: 0.55,
  iris: 0.6, irisOut: 0.6, clock: 0.75, pinwheel: 0.75,
  blindsDown: 0.7, blindsRight: 0.7, mosaic: 0.75, mosaicOut: 0.75,
  diamond: 0.6, curtain: 0.6,
}

/** The progress each family is eased with. A wipe wants to start and stop
 *  decisively; the tiled ones want to accelerate, because a constant-speed
 *  slat pattern reads as a machine and an easing one reads as paper. */
const EASE: Record<RevealFamily, (q: number) => number> = {
  linear: q => q * q * (3 - 2 * q),
  curtain: q => q * q * (3 - 2 * q),
  diamond: q => q * q * (3 - 2 * q),
  radial: q => q * q * (3 - 2 * q),
  wedge: q => q,
  repeat: q => q * (2 - q),
  mosaic: q => q * (2 - q),
}

export const isCollageReveal = (v: unknown): v is CollageRevealKind =>
  typeof v === 'string' && (COLLAGE_REVEALS as string[]).includes(v)

/** One field of a geometry entrance: `base + amp × curve(q)`, where `q` is how
 *  far through the entrance the photo is. The curve names are the whole
 *  vocabulary the render can build — powers, a smoothstep, an outBack, a
 *  half-sine — because FFmpeg gets these as text and the preview as numbers.
 *  `hinge`/`recip` are the two shapes that need a floor of their own: the width
 *  a hinge leaves you is the sine of the angle it travelled, and it must not
 *  reach zero or the photo is invisible in the first frames. */
export type GeomCurve = ['settle3' | 'settle2' | 'smooth' | 'one-smooth' | 'one-back' | 'bow', number?, number?]
  | ['hinge', number, 0 | 1] | ['recip', number, 0 | 1]
export type GeomRow = {
  dx?: GeomCurve, dy?: GeomCurve, rot?: GeomCurve, dim?: GeomCurve,
  scale?: GeomCurve, scaleX?: GeomCurve,
  /** Seconds of alpha ramp, which the render does with `fade=t=in` — so it must
   *  stay a linear ramp in both engines, and this is the only alpha a geometry
   *  entrance is allowed. */
  fade: number
}

const GEOM_BACK = (q: number): number => 1 + 2.70158 * Math.pow(q - 1, 3) + 1.70158 * Math.pow(q - 1, 2)
const GEOM_SMOOTH = (q: number): number => q * q * (3 - 2 * q)

/** The value of one curve spec at `q`. `base` is 0 for the offsets and 1 for the
 *  scales, which is why it is a parameter rather than stored in every row. */
export function geomCurve (c: GeomCurve | undefined, q: number, base: number): number {
  if (!c) return base
  const [kind, a = 0, b] = c as [string, number?, number?]
  // A row may name its own base (`xerox` starts at 1.35 brightness, not at the
  // 1 a scale channel rests at); when it does not, the caller's default stands.
  const at = b ?? base
  switch (kind) {
    case 'settle3': return at + a * Math.pow(1 - q, 3)
    case 'settle2': return at + a * Math.pow(1 - q, 2)
    case 'smooth': return at + a * GEOM_SMOOTH(q)
    case 'one-smooth': return at + a * (1 - GEOM_SMOOTH(q))
    case 'one-back': return at + a * (1 - GEOM_BACK(q))
    case 'bow': return at + a * Math.sin(Math.PI * (1 - q))
    case 'hinge': return Math.max(a, Math.sin(Math.PI / 2 * (b ? GEOM_SMOOTH(q) : q)))
    case 'recip': return 1 / Math.max(a, Math.sin(Math.PI / 2 * (b ? GEOM_SMOOTH(q) : q)))
    default: return base
  }
}
// The transition bridge — the xfade names, as per-photo reveals
// ---------------------------------------------------------------------------

/** One native transition name, and how this app produces it for a single photo.
 *
 *  Most of FFmpeg's `xfade` names are already something the collage can build
 *  more cheaply than a mask: a wipe is the mask the `geq` path bakes, a slide is
 *  a translate, `fadewhite` is a brightness ramp. Those are **aliases** here —
 *  the native name is what the spec stores and what the picker shows, and the
 *  animation that runs is the existing one, so the MP4 costs nothing extra and
 *  the preview is exact.
 *
 *  The handful with no equivalent are marked `via: 'bridge'`: the mask they should
 *  run is FFmpeg's own transition between two solid layers, used as the photo's
 *  alpha — the trick that turns any two-clip transition into a single-image
 *  reveal without a second clip. Until that mask builder lands they run the
 *  nearest shape above, and their `hint` says which shape that is, because an
 *  approximation you can see coming is a trade and one you cannot is a bug. */
export type CollageBridgeVia = 'mask' | 'geom' | 'look' | 'bridge'
/** What a spec's `animation` / a photo's `anim` may hold: an entrance of our
 *  own, or one of FFmpeg's transition names, which resolves to an entrance
 *  through `COLLAGE_BRIDGE` below. Kept apart from `CollageAnim` so the tables
 *  keyed by animation (length, fade, the state's branches) still have to cover
 *  every *real* animation, and an alias is data that cannot widen them. */
export type CollageAnimation = CollageAnim | CollageBridgeName
export type CollageBridgeName =
  | 'wiperight' | 'wipeleft' | 'wipeup' | 'wipedown'
  | 'wipetl' | 'wipetr' | 'wipebl' | 'wipebr'
  | 'slideleft' | 'slideright' | 'slideup' | 'slidedown'
  | 'circleopen' | 'circleclose' | 'vertopen' | 'vertclose' | 'horzopen' | 'horzclose'
  | 'squeezeh' | 'squeezev' | 'zoomin'
  | 'fadegrays' | 'fadewhite' | 'fadeblack' | 'fadefast' | 'fadeslow'
  | 'radial' | 'rectcrop'
  | 'smoothleft' | 'smoothright' | 'smoothup' | 'smoothdown'
  | 'hlslice' | 'hrslice' | 'vuslice' | 'vdslice'
  | 'dissolve' | 'pixelize'
export type CollageBridge = {
  label: string, hint: string, via: CollageBridgeVia,
  /** the animation this name runs when `via` is not 'bridge' */
  target: CollageAnim
  /** and the direction it forces, because FFmpeg's names carry one
   *  (`slideleft` pushes the new photo in from the right; ours enters from the
   *  left) and a name that silently meant the other way would be a lie. */
  dir?: 0 | 1
  /** the feather the preview draws for a bridged name, as a share of the photo's
   *  width — the render's own edge comes from FFmpeg, which is the point. */
  soft?: number
}

export const COLLAGE_BRIDGE: Record<CollageBridgeName, CollageBridge> = {
  wiperight: { label: 'Wipe right', hint: 'The photo is uncovered left to right', via: 'mask', target: 'wipeRight' },
  wipeleft: { label: 'Wipe left', hint: 'The photo is uncovered right to left', via: 'mask', target: 'wipeLeft' },
  wipeup: { label: 'Wipe up', hint: 'The photo is uncovered from the bottom edge upward', via: 'mask', target: 'wipeUp' },
  wipedown: { label: 'Wipe down', hint: 'The photo is uncovered from the top edge downward', via: 'mask', target: 'wipeDown' },
  wipetl: { label: 'Wipe to top-left', hint: 'Uncovered along the diagonal towards the top-left corner', via: 'mask', target: 'diagDownLeft', dir: 1 },
  wipetr: { label: 'Wipe to top-right', hint: 'Uncovered along the diagonal towards the top-right corner', via: 'mask', target: 'diagDownRight', dir: 1 },
  wipebl: { label: 'Wipe to bottom-left', hint: 'Uncovered along the diagonal towards the bottom-left corner', via: 'mask', target: 'diagDownLeft' },
  wipebr: { label: 'Wipe to bottom-right', hint: 'Uncovered along the diagonal towards the bottom-right corner', via: 'mask', target: 'diagDownRight' },
  slideleft: { label: 'Slide left', hint: 'The photo travels in from the right, as a slide transition would', via: 'geom', target: 'fromRight' },
  slideright: { label: 'Slide right', hint: 'The photo travels in from the left', via: 'geom', target: 'fromLeft' },
  slideup: { label: 'Slide up', hint: 'The photo rises in from below, without the pendulum or tilt a `rise` adds', via: 'geom', target: 'fromBottom' },
  slidedown: { label: 'Slide down', hint: 'The photo drops in from above, straight — no settling bounce', via: 'geom', target: 'fromTop' },
  circleopen: { label: 'Circle open', hint: 'A circle opening from the centre out', via: 'mask', target: 'iris' },
  circleclose: { label: 'Circle close', hint: 'The edges closing in on the centre', via: 'mask', target: 'irisOut' },
  vertopen: { label: 'Vertical open', hint: 'Two halves drawing open from the middle', via: 'mask', target: 'curtain' },
  vertclose: { label: 'Vertical close', hint: 'Two halves closing towards the middle', via: 'mask', target: 'curtain', dir: 1 },
  horzopen: { label: 'Horizontal open', hint: 'Top and bottom opening from the middle line', via: 'mask', target: 'curtain', dir: 1 },
  horzclose: { label: 'Horizontal close', hint: 'Top and bottom closing to the middle line', via: 'mask', target: 'curtain' },
  squeezeh: { label: 'Squeeze horizontal', hint: 'Squashed flat sideways and released', via: 'geom', target: 'fold' },
  squeezev: { label: 'Squeeze vertical', hint: 'Squashed flat from top to bottom and released', via: 'geom', target: 'unfold' },
  zoomin: { label: 'Zoom in', hint: 'Grows into place from a half size', via: 'geom', target: 'zoom' },
  fadegrays: { label: 'Fade from grey', hint: 'Colourless at first, its colours coming back as it lands', via: 'look', target: 'colourFlood' },
  fadewhite: { label: 'Fade from white', hint: 'Arrives blown out and settles to its real exposure', via: 'look', target: 'flashIn' },
  fadeblack: { label: 'Fade from black', hint: 'Lifts out of black', via: 'look', target: 'shadowLift' },
  fadefast: { label: 'Fade (fast)', hint: 'A plain dissolve in, over half the usual time', via: 'mask', target: 'fade' },
  fadeslow: { label: 'Fade (slow)', hint: 'A plain dissolve in, unhurried', via: 'mask', target: 'fade' },
  radial: { label: 'Radial', hint: 'A clock sweep from twelve o’clock', via: 'mask', target: 'clock' },
  rectcrop: { label: 'Rect crop', hint: 'A window opening from the middle out — drawn as the diamond reveal this app has', via: 'mask', target: 'diamond' },
  smoothleft: { label: 'Smooth left', hint: 'A soft-edged wipe from the left — drawn as the hard-edged wipe for now', via: 'bridge', target: 'wipeLeft', soft: 0.22 },
  smoothright: { label: 'Smooth right', hint: 'A soft-edged wipe from the right — drawn as the hard-edged wipe for now', via: 'bridge', target: 'wipeRight', soft: 0.22 },
  smoothup: { label: 'Smooth up', hint: 'A soft-edged wipe upward — drawn as the hard-edged wipe for now', via: 'bridge', target: 'wipeUp', soft: 0.22 },
  smoothdown: { label: 'Smooth down', hint: 'A soft-edged wipe downward — drawn as the hard-edged wipe for now', via: 'bridge', target: 'wipeDown', soft: 0.22 },
  hlslice: { label: 'Slices in from left', hint: 'Vertical strips opening from the left, one after another', via: 'bridge', target: 'blindsRight', soft: 0 },
  hrslice: { label: 'Slices in from right', hint: 'Vertical strips, the right-hand one first', via: 'bridge', target: 'blindsRight', dir: 1, soft: 0 },
  vuslice: { label: 'Slices from above', hint: 'Horizontal strips, the top one first', via: 'bridge', target: 'blindsDown', soft: 0 },
  vdslice: { label: 'Slices from below', hint: 'Horizontal strips, the bottom one first', via: 'bridge', target: 'blindsDown', dir: 1, soft: 0 },
  dissolve: { label: 'Dissolve', hint: 'Grain by grain in — the app draws it as a fine mosaic', via: 'bridge', target: 'mosaic', soft: 0 },
  pixelize: { label: 'Pixelize', hint: 'Tiles resolving into detail — the app draws it as a mosaic appearing tile by tile', via: 'bridge', target: 'mosaic', soft: 0 },
}

/** Every bridged name, as the ids the engine accepts. */
export const COLLAGE_BRIDGE_NAMES = Object.keys(COLLAGE_BRIDGE) as CollageBridgeName[]

export function isCollageBridge (anim: string | undefined): anim is CollageBridgeName {
  return anim !== undefined && Object.prototype.hasOwnProperty.call(COLLAGE_BRIDGE, anim)
}

/** The animation a name runs: itself, or the row the bridge points at. Every
 *  consumer — the state, the length, the picker's hint, the render — resolves a
 *  name here, once, so a bridge cannot mean one thing to the preview and another
 *  to the MP4. */
export function resolveAnim (anim: string | undefined): CollageAnim {
  return isCollageBridge(anim) ? COLLAGE_BRIDGE[anim].target : ((anim as CollageAnim) ?? 'drop')
}

/** What a bridged name *runs*. The one place a name turns into an animation, so
 *  the state, the length table, the picker's hint and the render cannot each
 *  resolve it a little differently. */
export function bridgeTarget (anim: string | undefined): CollageAnim | undefined {
  return isCollageBridge(anim) ? COLLAGE_BRIDGE[anim].target : undefined
}

/** The direction a bridged name carries with it, or null when it inherits. */
export function bridgeDir (anim: string | undefined): 0 | 1 | null {
  return isCollageBridge(anim) ? COLLAGE_BRIDGE[anim].dir ?? null : null
}

/** Whether a name's edge belongs to FFmpeg's transition rather than to a shape
 *  this app draws — the set the tile badges and the hints qualify. Named after the
 *  deferred mask builder so the gap is a thing the code points at, not a comment. */
export function isApproxBridge (anim: CollageAnimation | undefined): boolean {
  return isCollageBridge(anim) && COLLAGE_BRIDGE[anim].via === 'bridge'
}

/** Names this app draws with FFmpeg's own transition as the alpha mask — the set
 *  the render sends through `xfade` and the preview can only approximate. */
export const COLLAGE_BRIDGE_XFADE: CollageBridgeName[] =
  COLLAGE_BRIDGE_NAMES.filter(n => COLLAGE_BRIDGE[n].via === 'bridge')

// ---------------------------------------------------------------------------
// The one catalogue: every entrance, its name, its hint and its family
// ---------------------------------------------------------------------------

/** What kind of thing an entrance is. The picker groups by it, the shuffle draws
 *  its pool from it, and the per-photo direction toggle only appears for the
 *  families that have an axis to flip — so it has to be derived from the tables
 *  the engines read rather than typed out again somewhere they cannot see. */
export type CollageAnimFamily = 'classic' | 'paper' | 'colour' | 'mask' | 'ffmpeg'
/** The families in list order — the shuffle's pool chips and the validator both
 *  read this, so a family cannot be selectable in one place and rejected in another. */
export const ANIM_FAMILIES: CollageAnimFamily[] = ['classic', 'paper', 'colour', 'mask', 'ffmpeg']
export interface CollageAnimRow {
  id: CollageAnimation
  label: string
  hint: string
  family: CollageAnimFamily
}

/** The whole entrance catalogue, in the order a list should show it. This is the
 *  single place an entrance has a *name*: the chips, the per-photo select, the
 *  browser's search index and the shuffle all read it, so a label cannot drift
 *  away from the animation it describes. */
/** Built on first use rather than at module load: the catalogue reads the choice
 *  lists of four other sections, and a const here would depend on where in the
 *  file those happen to be declared. */
let ANIM_ROWS: CollageAnimRow[] | null = null
export function collageAnimRows (): CollageAnimRow[] {
  if (ANIM_ROWS) return ANIM_ROWS
  const rows: CollageAnimRow[] = [
  { id: 'drop', label: 'Drop in', hint: 'Photos fall in from above, straightening as they land', family: 'classic' },
  { id: 'pop', label: 'Pop in', hint: 'Photos pop up from 55% with a springy overshoot', family: 'classic' },
  { id: 'swing', label: 'Swing', hint: 'Photos hang from a pin at the top of the mat and swing to rest', family: 'classic' },
  { id: 'flip', label: 'Flip in', hint: 'Cards flip open edge-on with a springy overshoot', family: 'classic' },
  { id: 'fade', label: 'Fade in', hint: 'Photos dissolve in place', family: 'classic' },
  { id: 'slide', label: 'Slide in', hint: 'Photos slide in from the left', family: 'classic' },
  { id: 'rise', label: 'Rise', hint: 'Photos rise from below', family: 'classic' },
  { id: 'tumble', label: 'Tumble', hint: 'Photos tumble in with a spin', family: 'classic' },
  { id: 'zoom', label: 'Zoom in', hint: 'Photos scale up from a small origin', family: 'classic' },
  { id: 'fold', label: 'Origami', hint: 'Cards fold open like origami around the vertical axis', family: 'classic' },
  { id: 'glitch', label: 'Glitch', hint: 'A Canva-style digital glitch settle', family: 'classic' },
  { id: 'ink', label: 'Ink', hint: 'An ink-blot mask that grows to reveal the photo', family: 'classic' },
  { id: 'brush', label: 'Brush', hint: 'A brush-stroke wipe from the left', family: 'classic' },
  ...COLLAGE_GEOM_CHOICES.map(r => ({ ...r, family: 'paper' as const })),
  ...COLLAGE_LOOK_ENTRANCE_CHOICES.map(r => ({ ...r, family: 'colour' as const })),
  ...COLLAGE_REVEAL_CHOICES.map(r => ({ ...r, family: 'mask' as const })),
  ...COLLAGE_BRIDGE_CHOICES.map(r => ({ ...r, family: 'ffmpeg' as const })),
    { id: 'none', label: 'None', hint: 'Photos appear with the slide — no entrance animation', family: 'classic' },
  ]
  ANIM_ROWS = rows
  return rows
}

/** The family an entrance belongs to — for a bridged name, the family of the
 *  mechanism it runs, because that is what decides whether it has a direction or
 *  a size ladder. `via: 'bridge'` names are their own family, since those are the
 *  ones whose edge comes from FFmpeg rather than from a shape we drew. */
export function animFamily (anim: CollageAnimation | undefined): CollageAnimFamily | null {
  return collageAnimRows().find(r => r.id === anim)?.family ?? null
}

/** The rows of one family, in catalogue order — the picker's tabs and the
 *  shuffle's pools both ask for these, so neither keeps its own copy. */
export function collageAnimFamilyRows (family: CollageAnimFamily): CollageAnimRow[] {
  return collageAnimRows().filter(r => r.family === family)
}

/** Labels and hints by id, for the places that only need to *name* a stored
 *  animation (the per-photo row, the direction toggle's tooltip). */
/** The name a stored animation is *called* — any name the picker can write, which is
 *  why the parameter is a plain string: `COLLAGE_ANIMS` alone does not know the
 *  bridged names or the reveals, and a label that falls back to "Drop" for a photo
 *  that is doing something else is a lie in the group header. */
export function animLabelOf (anim: string | undefined): string {
  return collageAnimRows().find(r => r.id === anim)?.label ?? 'Drop'
}
/** …and what it does, from the same rows the browser shows. */
export function animHintOf (anim: string | undefined): string | undefined {
  return collageAnimRows().find(r => r.id === anim)?.hint
}

/** True when a direction control would *do* something for this entrance: it runs
 *  a mask reveal, and that reveal has an axis to mirror. An iris or a diamond is
 *  round, so a checkbox that changed nothing would be a lie about what the render
 *  does — `revealGeom` is the file that decides which kinds have an axis, for the
 *  preview and the export alike. A bridged name whose own meaning already says
 *  which way it goes is excluded too: the toggle could only ever lie. */
export function animHasDirection (anim: CollageAnimation | undefined): boolean {
  if (!anim) return false
  if (isCollageBridge(anim) && COLLAGE_BRIDGE[anim].dir !== undefined) return false
  const target = resolveAnim(anim)
  return isCollageReveal(target) && COLLAGE_REVEAL_GEOM[target].mirror !== 'none'
}

/** Picker rows for every bridged name. */
export const COLLAGE_BRIDGE_CHOICES: CollageAnimChoice[] = COLLAGE_BRIDGE_NAMES.map(n => ({
  id: n as unknown as CollageAnim, label: COLLAGE_BRIDGE[n].label, hint: COLLAGE_BRIDGE[n].hint,
}))

export function isGeomAnim (anim: string): anim is CollageGeomAnim {
  return Object.prototype.hasOwnProperty.call(COLLAGE_GEOM, anim)
}

/** The twelve paper-and-card entrances. `dx`/`dy` are percent of the frame (the
 *  same unit the other entrances use), `rot` degrees, and the lengths are seconds
 *  at speed 1 — the number `photoState` divides by, so an entrance cannot take
 *  longer in the preview than in the MP4. */
export const COLLAGE_GEOM: Record<CollageGeomAnim, GeomRow & { label: string, hint: string, length: number }> = {
  cube: {
    label: 'Cube', hint: 'The photo turns in as the side face of a cube, thin until it squares up', length: 0.5,
    dx: ['settle3', 18], scaleX: ['hinge', 0.25, 0], dim: ['settle3', 0.15], fade: 0.14,
  },
  book: {
    label: 'Book', hint: 'Opens like a cover off its left hinge, straightening as it lies flat', length: 0.55,
    dx: ['one-smooth', -12], rot: ['one-smooth', -5], scaleX: ['hinge', 0.06, 1], dim: ['one-smooth', 0.12], fade: 0.12,
  },
  door: {
    label: 'Door', hint: 'Swings open on a hinge, coming out of shadow as it turns', length: 0.55,
    dx: ['one-smooth', -9], scaleX: ['hinge', 0.1, 1], dim: ['one-smooth', 0.25], fade: 0.1,
  },
  unfold: {
    // Only the height changes, which this model can express exactly: width is
    // scale × scaleX and height is scale, so height k at width 1 is scale k and
    // scaleX 1/k.
    label: 'Unfold', hint: 'A sheet unfolding from its middle line, widening in height as it flattens', length: 0.5,
    scale: ['hinge', 0.08, 0], scaleX: ['recip', 0.08, 0], fade: 0.12,
  },
  rollover: {
    label: 'Rollover', hint: 'Rolls up from below, turning over its own top edge as it lands', length: 0.6,
    dy: ['settle3', 28], rot: ['settle3', -28], scale: ['settle3', -0.18], fade: 0.16,
  },
  spiral: {
    label: 'Spiral', hint: 'Turns a quarter of the way round as it grows to size', length: 0.65,
    rot: ['settle3', 90], scale: ['one-back', -0.9, 1], fade: 0.18,
  },
  swish: {
    label: 'Swish', hint: 'Whipped in from the left with a lean that flicks back past upright', length: 0.5,
    dx: ['one-back', -30], rot: ['settle2', -14], fade: 0.1,
  },
  glide: {
    label: 'Glide', hint: 'A long, calm drift in from the lower right, unrotating as it goes', length: 0.7,
    dx: ['one-smooth', 16], dy: ['one-smooth', 12], rot: ['one-smooth', 3], fade: 0.28,
  },
  // Four straight travels, with no tilt and no scale: these exist because
  // FFmpeg's `slide*` transitions *are* plain translates, and pointing an alias
  // at `drop` or `glide` would quietly add a rotation the name does not promise.
  fromLeft: {
    label: 'From the left', hint: 'Travels in from the left edge, nothing else', length: 0.5,
    dx: ['one-smooth', -34], fade: 0.16,
  },
  fromRight: {
    label: 'From the right', hint: 'Travels in from the right edge, nothing else', length: 0.5,
    dx: ['one-smooth', 34], fade: 0.16,
  },
  fromTop: {
    label: 'From above', hint: 'Lowers into place from the top edge, straight', length: 0.5,
    dy: ['one-smooth', -26], fade: 0.16,
  },
  fromBottom: {
    label: 'From below', hint: 'Lifts into place from the bottom edge, straight', length: 0.5,
    dy: ['one-smooth', 26], fade: 0.16,
  },
  peek: {
    label: 'Peek', hint: 'Rises from behind the bottom edge, tilting back upright as it clears it', length: 0.5,
    dy: ['settle3', 16], rot: ['settle3', 7], scaleX: ['settle3', -0.1], fade: 0.14,
  },
  boomerang: {
    label: 'Boomerang', hint: 'Comes in short, throws past its resting place and settles back', length: 0.7,
    dx: ['one-back', -20], dy: ['one-back', -9], rot: ['settle3', 24], scale: ['one-back', -0.38, 1], fade: 0.16,
  },
  sling: {
    // The bow of the path is a half-sine of the part still to travel, so it
    // starts and ends on the straight line and is only ever in between.
    label: 'Sling', hint: 'Fired in along a bowed path that flattens as it arrives', length: 0.55,
    dx: ['one-smooth', 24], dy: ['bow', -18], rot: ['settle2', -16], fade: 0.12,
  },
  thread: {
    label: 'Thread', hint: 'Sweeps in from the corner, unspinning as it is pulled straight', length: 0.7,
    dx: ['settle3', -16], dy: ['settle3', -13], rot: ['settle3', -55], scale: ['settle3', -0.3], fade: 0.14,
  },
}

/** Which geometry entrances change a size, and therefore need the render's size
 *  ladder rather than a plain overlay. Derived, so a new row cannot be added
 *  with a scale and forget to ask for the ladder. */
export const COLLAGE_GEOM_SCALES: CollageGeomAnim[] =
  (Object.keys(COLLAGE_GEOM) as CollageGeomAnim[]).filter(id =>
    COLLAGE_GEOM[id].scale !== undefined || COLLAGE_GEOM[id].scaleX !== undefined)

/** The eight look-based entrances. A channel is one of the shared curves — the
 *  same `base + amp × curve(q)` the paper family uses — on the look's own scale:
 *  1 is untouched for `sat`/`bright`, 0 degrees for `hue`, and `inv` is the one
 *  channel with no amount (FFmpeg's `negate` is on or off, so it is a hard flip
 *  at the moment the photo lands, exactly as the preview's CSS `invert()` is). */
export const COLLAGE_LOOK_ENTRANCE: Record<CollageLookEntrance, {
  label: string, hint: string, length: number, fade: number,
  sat?: GeomCurve, bright?: GeomCurve, hue?: GeomCurve, inv?: boolean
}> = {
  develop: {
    label: 'Develop', hint: 'A print developing: it arrives dark and washed out, then gains its light and colour',
    length: 0.75, fade: 0.3, bright: ['one-smooth', -0.88, 1], sat: ['one-smooth', -0.75, 1],
  },
  flashIn: {
    label: 'Flash', hint: 'Overexposed on arrival — a blown-out highlight that settles back to its real exposure',
    length: 0.4, fade: 0.12, bright: ['one-smooth', 1.2, 1],
  },
  colourFlood: {
    label: 'Colour flood', hint: 'Black & white at first, colour running in over it',
    length: 0.6, fade: 0.2, sat: ['one-smooth', -0.95, 1],
  },
  hueSwing: {
    label: 'Hue swing', hint: 'A wrong colour cast turning back to true, a third of the wheel',
    length: 0.65, fade: 0.18, hue: ['one-smooth', 120],
  },
  negative: {
    label: 'Negative', hint: 'It arrives as a film negative and flips to its real colours as it lands',
    length: 0.45, fade: 0.15, inv: true,
  },
  shadowLift: {
    label: 'Out of shadow', hint: 'Lit from black: the photo lifts out of darkness without moving',
    length: 0.6, fade: 0.25, bright: ['one-smooth', -0.85, 1],
  },
  glowIn: {
    label: 'Glow', hint: 'A hot, faint version cooling into its colours',
    length: 0.5, fade: 0.16, bright: ['one-smooth', 0.45, 1], sat: ['one-smooth', -0.3, 1],
  },
  xerox: {
    label: 'Photocopy', hint: 'A copier flash — white, colourless, then the original underneath comes back',
    length: 0.6, fade: 0.18, bright: ['one-back', -0.35, 1.35], sat: ['one-smooth', -0.95, 1],
  },
}

export function isCollageLookEntrance (anim: string | undefined): anim is CollageLookEntrance {
  return anim !== undefined && Object.prototype.hasOwnProperty.call(COLLAGE_LOOK_ENTRANCE, anim)
}

/** One row of the entrance picker for each mask reveal. The label and hint come
 *  out of the table the two engines read, so the name in the UI, the name the
 *  validator accepts and the name the render switches on cannot drift apart. */
export type CollageAnimChoice = { id: CollageAnim, label: string, hint: string }
export const COLLAGE_LOOK_ENTRANCE_CHOICES: CollageAnimChoice[] =
  (Object.keys(COLLAGE_LOOK_ENTRANCE) as CollageLookEntrance[]).map(id => ({
    id, label: COLLAGE_LOOK_ENTRANCE[id].label, hint: COLLAGE_LOOK_ENTRANCE[id].hint,
  }))

export const COLLAGE_GEOM_CHOICES: CollageAnimChoice[] = (Object.keys(COLLAGE_GEOM) as CollageGeomAnim[])
  .map(id => ({ id, label: COLLAGE_GEOM[id].label, hint: COLLAGE_GEOM[id].hint }))

export const COLLAGE_REVEAL_CHOICES: CollageAnimChoice[] = COLLAGE_REVEALS.map(id => ({
  id,
  label: COLLAGE_REVEAL_GEOM[id].label,
  hint: COLLAGE_REVEAL_GEOM[id].hint ?? `Uncovers the photo as a ${COLLAGE_REVEAL_GEOM[id].fam} mask`,
}))

export function revealGeom (kind: string | undefined | null): RevealGeom | null {
  return isCollageReveal(kind) ? COLLAGE_REVEAL_GEOM[kind] : null
}

export function revealLength (kind: string | undefined | null): number {
  return isCollageReveal(kind) ? COLLAGE_REVEAL_LENGTH[kind] : 0
}

/** Entrance progress `q` (0…1) → the mask's own `p`, with the family's easing.
 *  The only easing step either engine applies: the render samples `p` at the same
 *  points the preview does, so an eased sweep cannot land a frame apart. */
export function revealProgress (kind: CollageRevealKind, q: number): number {
  const g = COLLAGE_REVEAL_GEOM[kind]
  const t = q < 0 ? 0 : q > 1 ? 1 : q
  return g ? EASE[g.fam](t) : t
}

const DEG = Math.PI / 180

/** Each family reduces a point to one number in 0…1: how far *into* the sweep
 *  that point sits. A point is uncovered when its number has been passed —
 *  `q <= p` — or, for the "out" kinds, when it is still ahead: `q >= 1 - p`.
 *  One comparison for seven families is what makes the Python twin and the FFmpeg
 *  `geq` expression the same maths and not a translation of it. */
export function revealMeasure (g: RevealGeom, x: number, y: number): number {
  switch (g.fam) {
    case 'linear': {
      // Project the point on the sweep direction and renormalise over the mat's
      // own extent in that direction, so p = 1 always means "the far corner is
      // just uncovered" — for a diagonal too, not only for the four axis wipes.
      const a = (g.angle ?? 0) * DEG
      const sx = Math.sin(a)
      const sy = -Math.cos(a)
      const extent = Math.abs(sx) + Math.abs(sy)
      return Math.max(0, Math.min(1, 0.5 + ((x - 0.5) * sx + (y - 0.5) * sy) / extent))
    }
    case 'curtain':
      return Math.abs(x - 0.5) * 2
    case 'diamond':
      // 0 at the centre, 1 at the four corners; the 0.5 contour is a diamond
      // through the edge midpoints, which is what the name asks for.
      return Math.abs(x - 0.5) + Math.abs(y - 0.5)
    case 'radial': {
      // Scaled by the corner distance so p = 1 is exactly the whole mat.
      return Math.min(1, Math.hypot((x - 0.5) * 2, (y - 0.5) * 2) / Math.SQRT2)
    }
    case 'wedge': {
      const n = Math.max(1, Math.round(g.n ?? 1))
      let a = Math.atan2(x - 0.5, 0.5 - y) / (2 * Math.PI)
      if (a < 0) a += 1
      return n === 1 ? a : (a * n) % 1
    }
    case 'repeat': {
      // n slats along the mirror axis, each opening along the other one, a fixed
      // fraction apart so they read as a sequence rather than all at once.
      const n = Math.max(1, Math.round(g.n ?? 6))
      const along = g.mirror === 'y' ? y : x
      const idx = Math.min(n - 1, Math.max(0, Math.floor(along * n)))
      const lead = n > 1 ? idx / (n - 1) * 0.6 : 0
      const across = ((along * n) % 1 + 1) % 1
      return Math.min(1, lead + across * 0.4)
    }
    case 'mosaic': {
      // n×n tiles growing square from their own centres, started in a diagonal
      // wave so it reads as a wave and not as noise.
      const n = Math.max(1, Math.round(g.n ?? 4))
      const cx = Math.min(n - 1, Math.floor(x * n))
      const cy = Math.min(n - 1, Math.floor(y * n))
      const lead = n > 1 ? (cx + cy) / (2 * n - 2) * 0.55 : 0
      const inX = Math.abs((x * n) % 1 - 0.5) * 2
      const inY = Math.abs((y * n) % 1 - 0.5) * 2
      return Math.min(1, lead + Math.max(inX, inY) * 0.45)
    }
  }
  return 1
}

/** Is the point (u, v) of the mat — 0…1 rightwards, 0…1 downwards — uncovered at
 *  progress `p` (0 = nothing shown, 1 = the whole photo)? `dir: 1` mirrors.
 *
 *  Deliberately plain arithmetic: Python reimplements it and FFmpeg runs it as a
 *  `geq` expression, and every operator that differs between those three is a
 *  photo that reveals on screen differently than in the file. */
export function revealAlpha (kind: CollageRevealKind, u: number, v: number, p: number, dir = 0): number {
  const g = COLLAGE_REVEAL_GEOM[kind]
  if (!g) return 1
  let x = u
  let y = v
  if (dir === 1) {
    if (g.mirror === 'x') x = 1 - x
    else if (g.mirror === 'y') y = 1 - y
    else if (g.mirror === 'both') { x = 1 - x; y = 1 - y }
  }
  const t = p < 0 ? 0 : p > 1 ? 1 : p
  const q = revealMeasure(g, x, y)
  // The "out" kinds are the same measure read from the far side: an iris that
  // closes in on the centre instead of opening out of it. They are still
  // *entrances* — nothing is visible at p = 0, everything at p = 1 — which is
  // what the complement of the predicate alone would have got wrong.
  if (g.out) return t > 0 && q >= 1 - t ? 1 : 0
  return q <= t ? 1 : 0
}

/** The uncovered fraction of the mat at progress p, by sampling — used by the
 *  picker's thumbnails, the tests, and the `out` variants' mirror check. */
export function revealCoverage (kind: CollageRevealKind, p: number, dir = 0, grid = 16): number {
  let hit = 0
  for (let r = 0; r < grid; r++) {
    for (let c = 0; c < grid; c++) {
      hit += revealAlpha(kind, (c + 0.5) / grid, (r + 0.5) / grid, p, dir)
    }
  }
  return hit / (grid * grid)
}

/** How finely a sweep is stepped, in BOTH engines: the preview caches one mask
 *  image per step and the render holds one masked sprite per step, so the same
 *  constant is what makes them show the same pixels at the same moment. 32 is
 *  well under a frame of difference at collage sizes on a 25 fps timeline. */
export const REVEAL_STEPS = 32

/** The centre of the step `p` falls in — the mask's own quantised progress.
 *  `revealQuantise` in backend/app/collage_reveal.py is the same function. */
export function revealQuantise (p: number): number {
  if (p >= 1) return 1
  const t = p < 0 ? 0 : p
  return (Math.min(REVEAL_STEPS - 1, Math.max(0, Math.floor(t * REVEAL_STEPS))) + 0.5) / REVEAL_STEPS
}

const maskCache = new Map<string, { [key: string]: string } | undefined>()

/** CSS for one frame of one reveal. The sampled SVG mask is the whole point: the
 *  browser and FFmpeg then rasterise the *same* 0/1 grid the twin test compares,
 *  instead of each interpreting a description of its own. */
export function revealMaskStyle (kind: CollageRevealKind, p: number, dir = 0): { [key: string]: string } | undefined {
  if (p >= 1) return undefined
  const q = revealQuantise(p)
  const step = Math.round(q * REVEAL_STEPS - 0.5)
  const key = `${kind}|${dir}|${step}`
  if (maskCache.has(key)) return maskCache.get(key)
  const grid = 12
  const cells: string[] = []
  for (let r = 0; r < grid; r++) {
    for (let c = 0; c < grid; c++) {
      if (revealAlpha(kind, (c + 0.5) / grid, (r + 0.5) / grid, q, dir) > 0) {
        cells.push(`<rect x="${c}" y="${r}" width="1" height="1"/>`)
      }
    }
  }
  const style = cells.length
    ? (() => {
        const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${grid} ${grid}" preserveAspectRatio="none"><g fill="#fff">${cells.join('')}</g></svg>`
        const url = `url("data:image/svg+xml,${encodeURIComponent(svg)}")`
        return { maskImage: url, WebkitMaskImage: url, maskSize: '100% 100%', WebkitMaskSize: '100% 100%' }
      })()
    : { maskImage: 'none', WebkitMaskImage: 'none' }
  maskCache.set(key, style)
  return style
}

// The entrance each photo plays. The mask reveals above are part of this type:
// one list of ids wherever an entrance is chosen, so a wipe cannot be offered
// in the picker and rejected by the engine.
export type CollageAnim = 'drop' | 'pop' | 'swing' | 'flip' | 'none' | 'fade' | 'slide' | 'rise' | 'tumble' | 'zoom' | 'fold' | 'glitch' | 'ink' | 'brush'
  | CollageGeomAnim | CollageLookEntrance | CollageRevealKind
/** The paper-and-card family: hinge, fold and swing motions that live entirely
 *  in the fields the render can build — offset, rotation, and the two scales.
 *  A real 3D cube or a book on a perspective hinge cannot be composited by
 *  FFmpeg's `scale`+`rotate` at all, and a preview that shows what the export
 *  cannot make is worse than no animation, so this family is expressed as
 *  foreshortening (`scaleX` following the hinge angle) instead of `rotateX`. */
export type CollageGeomAnim = 'cube' | 'book' | 'door' | 'unfold' | 'rollover' | 'spiral'
  // the four straight travels the bridge's `slide*` names run — see COLLAGE_GEOM
  | 'fromLeft' | 'fromRight' | 'fromTop' | 'fromBottom'
  | 'swish' | 'glide' | 'peek' | 'boomerang' | 'sling' | 'thread'
/** The look-based entrances: the photo sits still and its *colour* arrives.
 *  These are the only animation ids that are not in `PhotoState`'s transform at
 *  all — they ride the same channels the animated looks use (saturation,
 *  brightness, hue, an invert, and the dim multiplier), which is what lets the
 *  render put them through `hue=` and a sendcmd `eq` instead of inventing a
 *  third mechanism. */
export type CollageLookEntrance = 'develop' | 'flashIn' | 'colourFlood' | 'hueSwing'
  | 'negative' | 'shadowLift' | 'glowIn' | 'xerox'
/** Every entrance id, reveals included: what the pickers list and what
 *  `normalizeCollage` accepts. */
export type CollageExit = 'none' | 'sweep' | 'deal' | 'shuffle' | 'fade' | 'reverse'
export type CollageMotion = 'none' | 'drift' | 'float' | 'orbit' | 'shake' | 'sway' | 'breathe' | 'pulse' | 'beat' | 'move' | 'turn' | 'spin' | 'zoom'
/** An animated look: the photo's colour changes over time, on top of whatever
 *  static filter it already has. */
/** The six clocks an entrance can run on. `linear` is the identity and is never
 *  written; the twins are `CURVES` in backend/app/collage.py. */
export type CollageCurve = 'linear' | 'easeIn' | 'easeOut' | 'smooth' | 'back' | 'sineOut'
export const COLLAGE_CURVES: CollageCurve[] = ['linear', 'easeIn', 'easeOut', 'smooth', 'back', 'sineOut']
export const COLLAGE_CURVE_LABELS: Record<CollageCurve, string> = {
  linear: 'Linear', easeIn: 'Ease in', easeOut: 'Ease out',
  smooth: 'Ease in-out', back: 'Overshoot', sineOut: 'Sine out',
}
export const MOVE_DELAY_MAX = 6
export const MIN_MOVE_FLY = 0.02

export type CollageLookAnim = 'none' | 'toBw' | 'toColor' | 'flicker' | 'invert' | 'hueFlip'
export type CollageCamera = 'none' | 'pan' | 'zoom' | 'telescope' | 'droste'
export type CollageShape = '4:3' | 'square' | '3:4' | '16:9' | '9:16' | '3:2' | '2:3' | 'native'
/** The background sizing choices, as a table so both collage interfaces offer exactly
 *  the same fits. Lives here rather than in the app root so the second editor can use it
 *  without importing the app. */
export const COLLAGE_BG_FITS: { id: CollageBgFit; label: string; hint: string }[] = [
  { id: 'fill', label: 'Fill', hint: 'Cover the frame, cropping overflow' },
  { id: 'fit', label: 'Fit', hint: 'Whole picture visible, letterboxed' },
  { id: 'stretch', label: 'Stretch', hint: 'Stretch to the frame, ignoring aspect' },
  { id: 'tile', label: 'Tile', hint: 'Repeat the picture across the frame' },
  { id: 'center', label: 'Center', hint: 'Original size, centred' },
  { id: 'span', label: 'Span', hint: 'Scale to the frame width, crop top and bottom if needed' },
]

export type CollageBgFit = 'fill' | 'fit' | 'stretch' | 'tile' | 'center' | 'span'
export type CollageFrameShape = 'polaroid' | 'none' | 'rect' | 'rounded' | 'circle' | 'oval' | 'heart' | 'star' | 'diamond' | 'hexagon' | 'triangle' | 'octagon' | 'cloud' | 'arch' | 'ticket'
export type CollageStickers = 'none' | 'tape' | 'pin' | 'mix'

export const COLLAGE_LAYOUTS_ALL: CollageLayout[] = ['stack', 'grid', 'scatter', 'filmstrip', 'fan', 'masonry', 'free', 'template', 'honeycomb', 'zigzag', 'arc', 'photowall', 'booth', 'silhouette', 'cube']
export const COLLAGE_SHAPES_ALL: CollageShape[] = ['native', '4:3', 'square', '3:4', '16:9', '9:16', '3:2', '2:3']
// The paper and colour ids come from their own tables rather than being repeated
// here: a row added to `COLLAGE_GEOM` that this list did not hear about is an
// entrance the picker offers and the validator silently deletes on save.
export const COLLAGE_ANIMS_ALL: CollageAnim[] = ['drop', 'pop', 'swing', 'flip', 'fade', 'slide', 'rise', 'tumble', 'zoom', 'fold', 'glitch', 'ink', 'brush',
  ...(Object.keys(COLLAGE_GEOM) as CollageGeomAnim[]),
  ...(Object.keys(COLLAGE_LOOK_ENTRANCE) as CollageLookEntrance[]),
  'none', ...COLLAGE_REVEALS]

/** Every id a spec may carry, aliases included: what the validator accepts and
 *  the pickers list. */
export const COLLAGE_ANIM_IDS_ALL: CollageAnimation[] = [...COLLAGE_ANIMS_ALL, ...COLLAGE_BRIDGE_NAMES]

/** Motion one photo keeps doing while it is on screen — the "while" lane of
 *  the three-lane model the text layers use (enter / while / exit). These
 *  five only move and turn the photo, which a render can do per frame; the
 *  scaling ones are separate because FFmpeg can only hold discrete sizes. */
/** Motions that only move and turn a photo: a render can follow them per
 *  frame, so they cost nothing but two expression terms. */
export const COLLAGE_MOTIONS: CollageMotion[] = ['none', 'drift', 'float', 'orbit', 'shake', 'sway', 'breathe', 'pulse', 'beat', 'move', 'turn', 'spin', 'zoom']
/** Motions that change SIZE. FFmpeg's `scale` freezes its output dimensions at
 *  init, so these ride the size ladder: the ladder samples the twin, quantises
 *  the tail and holds each size for its window. Slower to render, which is why
 *  they are a separate group in the picker. */
export const COLLAGE_SCALE_MOTIONS: CollageMotion[] = ['breathe', 'pulse', 'beat', 'zoom']
export const COLLAGE_LOOK_ANIMS: CollageLookAnim[] = ['none', 'toBw', 'toColor', 'flicker', 'invert', 'hueFlip']
/** Motions that travel to an end state and hold it, rather than looping. With
 *  a `motionDuration` they finish at that moment; looping motions settle back
 *  to rest instead, because freezing mid-bob looks broken. */
export const COLLAGE_ONESHOT_MOTIONS: CollageMotion[] = ['move', 'turn', 'spin', 'drift', 'breathe', 'zoom']
/** Motions whose end state the user picks rather than the strength slider: the
 *  editor offers a target handle instead of an amplitude. */
export const COLLAGE_TARGET_MOTIONS: CollageMotion[] = ['move', 'turn', 'zoom']
/** Amplitudes of the per-photo motions: dx / dy in % of the frame, rot in
 *  degrees, speed in radians per second, decay in 1/s (0 = no decay) and scale
 *  as a fraction of the resting size. Both engines build their numbers from
 *  this table, so the MP4 and the preview cannot drift apart. */
export const MOTION: Record<Exclude<CollageMotion, 'none'>, {
  dx: number; dy: number; rot: number; speed: number; decay: number; scale: number
}> = {
  drift: { dx: 9, dy: 3, rot: 0, speed: 0, decay: 0, scale: 0 },
  float: { dx: 0.7, dy: 1.6, rot: 1.2, speed: 1.1, decay: 0, scale: 0 },
  orbit: { dx: 1.8, dy: 1.3, rot: 0, speed: 0.9, decay: 0, scale: 0 },
  shake: { dx: 2.2, dy: 1.4, rot: 1.8, speed: 34, decay: 2.2, scale: 0 },
  sway: { dx: 0, dy: 0, rot: 1.5, speed: 2.15, decay: 0, scale: 0 },
  breathe: { dx: 0, dy: 0, rot: 0, speed: 0, decay: 0, scale: 0.08 },
  pulse: { dx: 0, dy: 0, rot: 0, speed: 2.4, decay: 0, scale: 0.035 },
  beat: { dx: 0, dy: 0, rot: 0, speed: 0, decay: 7, scale: 0.09 },
  // move and turn take their amplitude from the photo's own target (moveX /
  // moveY / turnTo), so their row is all zeros; spin's rot is degrees/second.
  move: { dx: 0, dy: 0, rot: 0, speed: 0, decay: 0, scale: 0 },
  turn: { dx: 0, dy: 0, rot: 0, speed: 0, decay: 0, scale: 0 },
  zoom: { dx: 0, dy: 0, rot: 0, speed: 0, decay: 0, scale: 0 },
  spin: { dx: 0, dy: 0, rot: 45, speed: 0, decay: 0, scale: 0 },
}
/** The turn a motion reaches at full amplitude, in degrees — sprite-canvas
 *  headroom, exactly like an entrance spin. */
export const MOTION_SPIN: Record<Exclude<CollageMotion, 'none'>, number> = {
  drift: 0, float: 1.2, orbit: 0, shake: 1.8, sway: 1.5, breathe: 0, pulse: 0, beat: 0,
  move: 0, turn: 180, spin: 180, zoom: 0,
}
/** Amplitudes of the animated looks: how far the colour travels (saturation
 *  multiplier or brightness multiplier) and how fast it dies out. */
export const LOOK_ANIM: Record<Exclude<CollageLookAnim, 'none'>, {
  sat: number; bright: number; speed: number; decay: number; hue: number
}> = {
  toBw: { sat: 1, bright: 0, speed: 0, decay: 0, hue: 0 },
  toColor: { sat: 1, bright: 0, speed: 0, decay: 0, hue: 0 },
  flicker: { sat: 0, bright: 0.16, speed: 41, decay: 1.8, hue: 0 },
  // invert is a hard flip — FFmpeg's `negate` is on or off, it has no amount —
  // and hueFlip turns the colour wheel half way round.
  invert: { sat: 0, bright: 0, speed: 0, decay: 0, hue: 0 },
  hueFlip: { sat: 0, bright: 0, speed: 0, decay: 0, hue: 180 },
}
/** Most beat punches one photo renders. A long slide of fast music would
 *  otherwise put hundreds of terms into one expression; both engines thin the
 *  list the same way, so they still agree. */
export const BEAT_PUNCH_MAX = 24
export const MOTION_AMOUNT_MIN = 0.25
export const MOTION_AMOUNT_MAX = 2
/** Bounds of a motion's own duration, in seconds (0 = the rest of the slide). */
export const MOTION_DURATION_MIN = 0.3
export const MOTION_DURATION_MAX = 12
/** How far a `move` target may travel, in % of the frame, and how far a `turn`
 *  target may rotate, in degrees. Both clamp, neither fold. */
// How far a `zoom` motion may take the photo, and the fix point's own bounds. A
// destination of 1.0 and an anchor at 50 mean "nothing chosen" and are never written.
// How far an authored finish state may reach. A destination is an offset from the generated
// one, so these are bounds on the offset, and 0 (a zoom of 1) means "nobody wrote anything".
export const END_RANGE = 60
export const END_ZOOM_MIN = 0.3
export const END_ZOOM_MAX = 3
export const END_ROT_MAX = 180
export const END_FIELDS = [
  ['endX', 'dx', -END_RANGE, END_RANGE, 0],
  ['endY', 'dy', -END_RANGE, END_RANGE, 0],
  ['endZoom', 'zoom', END_ZOOM_MIN, END_ZOOM_MAX, 1],
  ['endRotate', 'rot', -END_ROT_MAX, END_ROT_MAX, 0],
] as const
export const ZOOM_RANGE_MIN = 0.4
export const ZOOM_RANGE_MAX = 2.6
export const FOCUS_DEFAULT = 50
export const MOVE_RANGE = 60
export const TURN_RANGE = 180
/** Seconds of negative an `invert` look lasts on a photo that has no entrance
 *  to arrive in, so the flip is always visible. */
export const INVERT_MIN = 0.45
/** Seconds a motion takes to fade in once the photo has landed, so it starts
 *  from exactly the resting pose instead of jumping. */
export const MOTION_RAMP = 0.35
export const COLLAGE_FRAME_SHAPES: CollageFrameShape[] = ['polaroid', 'none', 'rect', 'rounded', 'circle', 'oval', 'heart', 'star', 'diamond', 'hexagon', 'triangle', 'octagon', 'cloud', 'arch', 'ticket']

export interface CollageFrame {
  /** Missing = rect (plain rectangular border). */
  shape?: CollageFrameShape
  /** Border thickness as % of the frame width (0 = none). Missing = 0.5; ignored for `none`. */
  width?: number
  /** Border / mat colour. Missing = #ffffff. */
  color?: string
  /** Corner radius as % of the shorter side, for `rounded`. Missing = 5. */
  radius?: number
  /** Soft drop shadow under the mat. Missing = on. */
  shadow?: boolean
}

export interface CollagePhotoLook {
  filter?: string
  filterAmount?: number
  filterAdjust?: Record<string, number>
  crop?: {
    rect?: { x: number; y: number; w: number; h: number } | null
    degrees?: number | null
    lasso?: [number, number][] | null
    feather?: number | null
  } | null
}

export interface CollagePhoto extends CollagePhotoLook {
  path: string
  name?: string
  /** Seconds after the PREVIOUS photo appears (photo 0: after the slide's
   *  visible hold starts). Missing = the auto stagger default. The slide's
   *  duration follows from these: total = Σ delays + entrance + hold. */
  delay?: number
  /** The photo's OWN arrival, seconds from the start of the collage's content
   *  (after the lead-in). Written by the timing lane's left edge; missing = the
   *  stagger schedule (`delay` summed over the pile) still owns it. An authored
   *  time is exact — it is never snapped to a beat, because a number someone
   *  typed is not a guess that needs rescuing. */
  at?: number
  /** When this photo's entrance is FINISHED, same clock. Written by the timing bar's
   *  inner-left edge; missing = the animation and its speed own the length. With one,
   *  the entrance is stretched or squeezed to fill `land - photoStart` — the four
   *  boundaries `at → land → leave → until` are the whole story of a photo's window, and
   *  they are what a bar that means "exactly what the MP4 does" has to draw. */
  land?: number
  /** When this photo's departure BEGINS, same clock. Written by the timing bar's
   *  inner-right edge; missing = the hold's end plus the exit schedule's offset. With one
   *  and an `until`, the span between them is the fly, so the two edges set the departure
   *  and its length independently. Mirrors `leave` in backend/app/collage.py. */
  leave?: number
  /** The instant this photo is fully gone, same clock. Written by the lane's
   *  right edge, so it is the END of the departure, not its start: what the edge
   *  of a block means to the hand dragging it. With no exit chosen it is a cut
   *  (the photo stops being composited); with one, the fly is read back from it. */
  until?: number
  /** How see-through this photo is, 0.05–1. Missing = 1 (the picture, not a watermark).
   *  One number the layer slider writes, the stage multiplies `alpha` by, and the render
   *  multiplies the sprite's alpha by. */
  opacity?: number
  /** Mirror the picture itself, not its mat: the frame, the shadow and the shape mask stay
   *  upright around it. Two flags, because a flop and a flip are different requests. */
  flipH?: boolean
  flipV?: boolean
  /** Switched off: the photo keeps its slot, its order and its timing, and nothing of it is
   *  composited. This is the bar's eye button and the solo, and the reason the slide does
   *  not stay open for a photo nobody can see. */
  hidden?: boolean
  /** Editor state: no group edit moves, sizes, rotates or reorders a locked photo. Kept on
   *  save like `animLock`, read by the popup and never by the render. */
  locked?: boolean
  /** The three pile-wide effects, asked of this photo alone. Tri-state: absent inherits the
   *  pile, `true` forces it on, `false` forces it off — which is the only way "no Ken Burns
   *  on this one" can survive a save. Twins of `photo_depth()` / `photo_ken_burns()` /
   *  `photo_sway()` in backend/app/collage.py. */
  depth?: boolean
  kenBurns?: boolean
  sway?: boolean
  /** One line of text that belongs to this photo and rides its window: it arrives with the
   *  entrance, tilts with the resting angle, dims with the opacity and leaves with the exit.
   *  A string is accepted as shorthand for `{ text }`. */
  caption?: CollageCaption | string
  /** Mat size multiplier for this photo (1 = the layout's default width,
   *  0.5 = half, 3 = 300%). Missing = 1. */
  size?: number
  /** Free-layout resting position (percent of the frame). Missing = 50/50. */
  cx?: number
  cy?: number
  /** Free-layout mat width (percent of the frame width, before the size
   *  multiplier). Set when an arrangement is turned into Free so every mat
   *  keeps the size it had; missing = Free's own rule by photo count. */
  w?: number
  /** Per-photo frame override (shape / colour / thickness). Missing = the spec default. */
  frame?: CollageFrame
  /** Free-layout resting tilt in degrees, clockwise (the rotate handle on the
   *  preview or the tilt slider write it). Missing = 0 (straight). */
  rot?: number
  /** Arrangement position: which slot of the layout this photo occupies
   *  (0 = the first slot). Missing = its own index in the list. The appear
   *  order (list order, `delay`) is independent of this. Free ignores it. */
  slot?: number
  /** Per-photo shape override (the collage-wide `shape` is the default for
   *  photos without one). Missing = the collage's shape. */
  shape?: CollageShape
  /** Enter lane: this photo's own entrance, overriding `spec.animation`.
   *  Missing = inherit, which is what every existing project does. */
  anim?: CollageAnimation
  /** the entrance survives a random shuffle — a photo the user pinned keeps it */
  animLock?: boolean
  /** Which way this photo's mask reveal runs: 1 mirrors the kind on its own
   *  axis (a "wipe up" becomes a wipe down). Missing = the collage's `animDir`. */
  animDir?: 0 | 1
  /** Speed multiplier on the entrance — 2 halves it, 0.5 doubles it, and it
   *  scales the whole arrival: sweep, alpha ramp, pendulum and the render's size
   *  ladder together. Clamped to [0.05, 2]; missing = the collage's. */
  animSpeed?: number
  /** Exit lane: how this photo leaves, overriding `spec.exit` — one of the five
   *  modes or any entrance id, which then plays backwards as the departure.
   *  'none' is a
   *  real choice here — it keeps this one on screen while the others go. */
  exit?: CollageExitChoice
  /** While lane: motion this photo keeps doing once it has landed. */
  motion?: CollageMotion
  /** How strong that motion is, MOTION_AMOUNT_MIN…MAX (1 = MOTION's numbers).
   *  `move` and `turn` ignore it: their strength IS the target you picked. */
  motionAmount?: number
  /** How long the motion plays, in seconds from the photo's landing. Missing
   *  or 0 = the rest of the slide. A one-shot motion (move, turn, spin, drift,
   *  breathe) travels across it and holds the end state; a looping one plays
   *  for it and settles back to rest, so it cannot freeze mid-bob. */
  motionDuration?: number
  /** End position of the `move` motion: how far the photo travels from where
   *  it rests, in % of the frame width / height — the units `photoState`'s
   *  dx / dy use, so the render needs no new machinery. */
  moveX?: number
  moveY?: number
  /** End angle of the `turn` motion, in degrees clockwise from the photo's
   *  resting tilt. */
  turnTo?: number
  /** An animated look: this photo's colour changes over time, on top of the
   *  static filter it already has. */
  lookAnim?: CollageLookAnim,
  /** The size a `zoom` motion ends at, 1 = the size it rests at. The authored half of a
   *  pan-and-zoom; `fx` / `fy` decide which point of the mat stays put while it grows. */
  zoomTo?: number
  /** Where the photo is authored to end up, as an offset from where the cascade would have
   *  left it: % of the frame, a multiplier of its resting size, degrees from its resting tilt.
   *  The exception to the generator, and only for the end of the path — the start stays ours. */
  endX?: number
  endY?: number
  endZoom?: number
  endRotate?: number
  /** The fix point, percent of the mat. The point that does NOT move while the photo
   *  scales: zoom about a face and the face holds its place while the frame slides away
   *  from it. 50/50 — the centre, what every project means — is never written. */
  fx?: number
  fy?: number
  /** Which clock the arrival runs on — the same move, sampled on a different
   *  curve. It warps the progress every channel reads, so the offsets, the tilt,
   *  the size ladder and a mask sweep cannot separate. Missing / `linear` = the
   *  machine's own shape, which is what every project saved before this means. */
  curve?: CollageCurve
  /** Seconds of standing still at the front and the back of the arrival window.
   *  Taken OUT of the window, never added to it: the slide's length is decided by
   *  `until` and the transition handle, not by how someone eased a start. */
  moveIn?: number
  moveEnd?: number
}

export interface CollageSpec {
  photos: CollagePhoto[]
  layout: CollageLayout
  animation: CollageAnimation
  /** Direction of the mask reveals: 1 mirrors every one on its own axis, so a
   *  slide of "wipe up" photos becomes a slide of wipes going down without
   *  re-picking all of them. Per photo, `photos[].animDir` overrides it. */
  animDir?: 0 | 1
  /** How fast every photo in this collage arrives; see `CollagePhoto.animSpeed`. */
  animSpeed?: number
  /** Which families a random shuffle drew from; missing = all of them. The
   *  entrances a shuffle picked are stored concretely on the photos, so the
   *  render never reads this — it is the roll's own memory. */
  animFamilies?: CollageAnimFamily[]
  /** the shuffle avoided repeats while its pool could supply them */
  animOneOfEach?: boolean
  /** the seed the last roll used, so "roll again" is reproducible and the number
   *  in the UI is the number that made the file */
  animSeed?: number
  shape: CollageShape
  seed: number
  /** Seconds the finished collage stays on screen after the last photo has
   *  landed. Missing = 2. The slide duration is derived from the photo
   *  timings plus this hold (collageDuration). */
  hold?: number
  /** Snap photo arrivals to the music: with this on, each photo's nominal
   *  arrival rolls forward to the next stored beat (see `beats`). */
  beatSync?: boolean
  /** Beat times in the slide's own hold clock (0 = the hold starts, i.e.
   *  before the first photo appears), seconds, ascending. The editor maps
   *  the soundtrack's detected onsets into this clock and stores the result
   *  here — the render uses the stored list, so preview and MP4 agree. */
  beats?: number[]
  /** B8: markers the person switched off. Never read by the engines — `beats` is the engine's
   *  currency — so the strip can show them and switch them back on. */
  beatsOff?: number[]
  /** B8: the markers in `beats` are the person's, not the detector's. While this is set the editor
   *  leaves `beats` alone instead of re-detecting from the music. */
  beatsAuthored?: boolean
  /** Depth push-back: when a new photo lands, the photos already on the
   *  pile shrink back a little and dim (drop / pop / flip animations). */
  depth?: boolean
  /** How the photos leave at the end of the slide (after the hold): sweep
   *  outward from the centre, deal off one-by-one, or scatter in seeded
   *  directions. Missing = they stay on until the transition takes over. */
  exit?: CollageExitChoice
  /** Virtual camera over the composed collage: pan across, or zoom into
   *  the last photo (telescope = deep, droste = accelerating deep zoom). */
  camera?: CollageCamera
  /** Optional library picture behind the photos (path like /photos/x.jpg).
   *  Missing = plain background colour. */
  backgroundImage?: string
  /** Background blur strength 0..1 (0 = sharp). Missing = 0. */
  backgroundBlur?: number
  /** How the background picture fills the frame. Missing = fill (cover). */
  backgroundFit?: CollageBgFit
  /** Look (filters/crop) applied to the background picture. */
  backgroundLook?: CollagePhotoLook
  /** Seeded random mat sizes between randomSizeMin and randomSizeMax. A
   *  per-photo size override wins for that photo; Shuffle changes the pattern. */
  randomSize?: boolean
  randomSizeMin?: number
  randomSizeMax?: number
  /** Speed of the photo exit animation, 0.05 (slow) .. 2 (fast). Scales both
   *  the fly-out of each photo and the gap between photos leaving. Missing = 1. */
  exitSpeed?: number
  /** Reverse the exit order: the last (top) photo leaves first instead of
   *  the first one. Missing = off. */
  exitReverse?: boolean
  /** Predefined template id when layout is 'template'. */
  template?: string
  /** Default frame for every photo (per-photo `frame` wins). */
  frame?: CollageFrame
  /** Gutter between photos for grid / photowall / honeycomb, % of the frame. Missing = layout default. */
  gap?: number
  /** Slow pan/zoom inside each photo after it lands (Apple Memories). */
  kenBurns?: boolean
  /** The style every photo without its own caption inherits: same shape, and a bare string
   *  is allowed. Mirrors `spec["caption"]` in the backend's validator. */
  /** The pile's caption is a *look*, never a line: the same shape `cleanCaptionStyle()` returns and
   *  the same shape `normalize_collage()` stores under `spec["caption"]`. `text` is dropped by
   *  `photoCaption()`, so a sentence written for the collage cannot print itself on every photo. */
  caption?: Partial<CollageCaption> | string
  /** Gentle idle sway after landing (corkboard). */
  sway?: boolean
  /** Corner decorations: washi tape, a pin, or a mix. Missing = none. */
  stickers?: CollageStickers
}

export const MAX_COLLAGE_PHOTOS = 12

/** One photo's resting geometry: mat centre (% of frame), mat width (% of
 *  frame width) and resting tilt (degrees). */
export interface Placement { cx: number; cy: number; w: number; rot: number }

/** Animated offsets of one photo at time t (seconds since the slide's own
 *  segment start, lead-in handles included — pass leadIn so entrances start
 *  after the incoming transition handle). */
export interface PhotoState {
  dx: number; dy: number; rot: number; scale: number; scaleX: number; alpha: number; dim: number
  /** Set while a mask reveal is uncovering this photo: which kind, how far the
   *  sweep has got (0 = nothing shown, 1 = the whole photo) and which way it
   *  runs. Three flat fields rather than one object because the render's twin
   *  returns the same three and the comparison is field by field. The transform
   *  fields stay at rest — a reveal does not move the photo, it uncovers it —
   *  and `alpha` stays 1 because the mask *is* the opacity. */
  revealKind?: CollageRevealKind
  revealP?: number
  revealDir?: 0 | 1
}

// Deterministic pseudo-random number in [0, 1) — bit-identical to
// hash01() in backend/app/collage.py (and the text engines' hash).
export function hash01 (...values: number[]): number {
  let h = 2166136261 >>> 0
  for (const v of values) {
    h = (h ^ (Math.trunc(v) >>> 0)) >>> 0
    h = Math.imul(h, 16777619) >>> 0
  }
  h = (h ^ (h >>> 13)) >>> 0
  h = Math.imul(h, 0x5BD1E995) >>> 0
  h = (h ^ (h >>> 15)) >>> 0
  return h / 4294967296
}

const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v)
/** Ease in and out of a 0…1 progress: no jolt at either end, which is what a
 *  photo travelling to a picked position or angle needs. */
const smoothstep = (v: number) => v * v * (3 - 2 * v)

export const COLLAGE_SHAPES: CollageShape[] = ['native', '4:3', '16:9', '3:2', 'square', '2:3', '3:4', '9:16']

/** Resolve the aspect ratio to use for a photo. For fixed shapes it's the
 *  shape's constant; for 'native' it's the photo's own measured w/h, falling
 *  back to 4:3 when the photo hasn't been measured yet. When classifying an
 *  UNKNOWN photo (no ratio yet, e.g. on the server before probing) we bucket
 *  via snapNativeAspect so mats stay at one of the common shapes. */
export function snapNativeAspect (ratio: number): number {
  const r = Number(ratio)
  if (!Number.isFinite(r) || r <= 0) return 4 / 3
  if (r >= 1.15) {
    return Math.abs(r - 16 / 9) < Math.abs(r - 4 / 3) ? 16 / 9 : 4 / 3
  }
  if (r <= 1 / 1.15) {
    return Math.abs(r - 9 / 16) < Math.abs(r - 3 / 4) ? 9 / 16 : 3 / 4
  }
  return 1
}

export function photoAspect (shape: CollageShape | string, nativeRatio?: number): number {
  if (shape === 'native') {
    // Measured: use the real ratio so the mat matches the photo exactly.
    // Unmeasured: fall back to a safe 4:3 default until dimensions arrive.
    const r = Number(nativeRatio)
    return Number.isFinite(r) && r > 0 ? r : 4 / 3
  }
  if (shape === 'square') return 1
  if (shape === '3:4') return 3 / 4
  if (shape === '16:9') return 16 / 9
  if (shape === '9:16') return 9 / 16
  if (shape === '3:2') return 3 / 2
  if (shape === '2:3') return 2 / 3
  return 4 / 3
}

/** The effective shape of photo i: its own override when set, else the
 *  collage-wide default shape. */
export function photoShape (spec: CollageSpec, i: number): CollageShape {
  const s = spec.photos[i]?.shape
  return COLLAGE_SHAPES_ALL.includes(s as CollageShape) ? s as CollageShape : spec.shape
}

/** Aspect ratio of photo i in a spec — its effective shape, or the measured
 *  native ratio of that photo when that shape is 'native'. */
export function photoAspectFor (spec: CollageSpec, i: number, ratios?: ArrayLike<number | undefined>): number {
  const shape = photoShape(spec, i)
  if (shape !== 'native') return photoAspect(shape)
  return photoAspect('native', ratios?.[i])
}

export function photoFrame (spec: { frame?: CollageFrame } | null | undefined, photo?: { frame?: CollageFrame } | null): { shape: CollageFrameShape; width: number; color: string; radius: number; shadow: boolean } {
  const a = spec?.frame || {}
  const b = photo?.frame || {}
  const shape = (COLLAGE_FRAME_SHAPES as string[]).includes(b.shape as string) ? b.shape as CollageFrameShape
    : (COLLAGE_FRAME_SHAPES as string[]).includes(a.shape as string) ? a.shape as CollageFrameShape : 'rect'
  const rawW: unknown = b.width !== undefined ? b.width : a.width
  const numericW = rawW === null || typeof rawW === 'boolean' || (typeof rawW === 'string' && rawW.trim() === '') ? NaN : Number(rawW)
  const width = Number.isFinite(numericW) ? Math.max(0, Math.min(12, numericW)) : 0.5
  const color = (typeof b.color === 'string' && /^#[0-9a-fA-F]{6}$/.test(b.color) ? b.color : (typeof a.color === 'string' && /^#[0-9a-fA-F]{6}$/.test(a.color) ? a.color : '#ffffff'))
  const rawR = b.radius !== undefined ? b.radius : a.radius
  const radius = Number.isFinite(Number(rawR)) ? Math.max(0, Math.min(50, Number(rawR))) : 5
  const shadow = (b.shadow !== undefined ? b.shadow : a.shadow) !== false
  return { shape, width, color, radius, shadow }
}

/** Border width as a share of the FRAME width (0.045 = 4.5 %). It does not
 *  grow with the photo: a big photo and a small one get the same frame
 *  thickness, exactly like the frame's share of the picture on screen. */
export function frameBorderFrac (frame: { shape: CollageFrameShape; width: number }): number {
  if (frame.shape === 'none') return 0
  return Math.max(0, Math.min(0.12, frame.width / 100))
}

/** Height of the mat for a mat width `w` (% of frame width), as a
 *  percentage of the frame HEIGHT. aspect = frameW / frameH. Polaroid
 *  keeps the classic white border + caption strip. */
export function matHeight (w: number, shape: CollageShape, aspect: number, frame?: CollageFrame): number {
  // For callers that don't have per-photo ratios (e.g. the drag ghost), treat
  // 'native' as a 4:3 default. The actual placements path uses photoMatHeight.
  const effShape: CollageShape = shape === 'native' ? '4:3' : shape
  const { k, c } = matLine(effShape, photoFrame({ frame }, null), aspect)
  return k * w + c
}

/** CSS clip-path for a non-rectangular photo frame. Undefined = rectangle. */
export function frameClipPath (shape: CollageFrameShape | string | undefined): string | undefined {
  if (shape === 'circle') return 'circle(50%)'
  if (shape === 'oval') return 'ellipse(50% 42%)'
  if (shape === 'diamond') return 'polygon(50% 0%, 100% 50%, 50% 100%, 0% 50%)'
  if (shape === 'hexagon') return 'polygon(25% 6.7%, 75% 6.7%, 100% 50%, 75% 93.3%, 25% 93.3%, 0% 50%)'
  if (shape === 'triangle') return 'polygon(50% 4%, 96% 92%, 4% 92%)'
  if (shape === 'octagon') return 'polygon(30% 0%, 70% 0%, 100% 30%, 100% 70%, 70% 100%, 30% 100%, 0% 70%, 0% 30%)'
  if (shape === 'star') return 'polygon(50% 2%, 61% 35%, 98% 35%, 68% 57%, 79% 91%, 50% 70%, 21% 91%, 32% 57%, 2% 35%, 39% 35%)'
  // `path()` uses fixed CSS-pixel coordinates, so a 100×100 path only showed
  // a tiny corner of larger mats. Percent-based polygons scale with every mat.
  if (shape === 'heart') return 'polygon(50% 96%, 37% 84%, 23% 71%, 12% 58%, 4% 46%, 1% 37%, 3% 29%, 9% 21%, 18% 15%, 28% 13%, 38% 17%, 46% 25%, 50% 34%, 54% 25%, 62% 17%, 72% 13%, 82% 15%, 91% 21%, 97% 29%, 99% 37%, 96% 46%, 88% 58%, 77% 71%, 63% 84%)'
  if (shape === 'cloud') return 'polygon(18% 62%, 13% 62%, 9% 59%, 7% 54%, 7% 48%, 9% 43%, 14% 40%, 18% 39%, 19% 34%, 22% 27%, 28% 21%, 36% 18%, 44% 19%, 51% 23%, 56% 30%, 61% 25%, 67% 21%, 74% 20%, 81% 22%, 87% 27%, 90% 34%, 90% 40%, 88% 46%, 86% 49%, 92% 50%, 97% 54%, 99% 60%, 98% 66%, 95% 71%, 90% 73%, 84% 72%, 80% 77%, 74% 81%, 67% 83%, 59% 83%, 51% 82%, 44% 80%, 38% 76%, 33% 72%, 27% 74%, 22% 73%, 18% 70%, 16% 66%)'
  if (shape === 'arch') return 'polygon(8% 100%, 8% 48%, 9% 38%, 12% 29%, 17% 21%, 23% 14%, 31% 8%, 39% 4%, 46% 2%, 54% 2%, 61% 4%, 69% 8%, 77% 14%, 83% 21%, 88% 29%, 91% 38%, 92% 48%, 92% 100%)'
  if (shape === 'ticket') return 'polygon(0% 12%, 6% 0%, 94% 0%, 100% 12%, 100% 88%, 94% 100%, 6% 100%, 0% 88%)'
  if (shape === 'rounded') return undefined
  return undefined
}

/** Predefined fixed layouts: magazine mosaics (no tilt) and polaroid-wall
 *  scrapbook pages (tilted overlapping mats). Slot coordinates are % of the
 *  frame; extra photos beyond the slot count overlay with a seeded offset.
 *
 *  A slot is a box, not a mat size: `w` is the widest the mat may be (% of
 *  the frame width) and `h` the tallest (% of the frame HEIGHT). The mat is
 *  scaled down to fit both — see placements() — so a stacked 2-up stays two
 *  rows with tall polaroid mats or portrait photos instead of overflowing.
 *  Magazine boxes tile the page with ~4 % gaps; the polaroid-wall piles only
 *  cap the height (their overlap is the point) so a 9:16 polaroid cannot
 *  run off the frame. */
export interface TemplateSlot extends Placement { h?: number }

export interface CollageTemplate {
  id: string
  family: 'magazine' | 'polaroid'
  label: string
  hint: string
  slots: TemplateSlot[]
}

export const COLLAGE_TEMPLATES: CollageTemplate[] = [
  { id: 'split-v', family: 'magazine', label: '2-up split', hint: 'Two photos side by side', slots: [
    { cx: 26, cy: 50, w: 46, h: 88, rot: 0 }, { cx: 74, cy: 50, w: 46, h: 88, rot: 0 },
  ] },
  { id: 'split-h', family: 'magazine', label: '2-up stacked', hint: 'Two photos one above the other', slots: [
    { cx: 50, cy: 27, w: 70, h: 42, rot: 0 }, { cx: 50, cy: 73, w: 70, h: 42, rot: 0 },
  ] },
  { id: 'triptych', family: 'magazine', label: 'Triptych', hint: 'Three equal columns', slots: [
    { cx: 18, cy: 50, w: 30, h: 88, rot: 0 }, { cx: 50, cy: 50, w: 30, h: 88, rot: 0 }, { cx: 82, cy: 50, w: 30, h: 88, rot: 0 },
  ] },
  { id: 'trio-left', family: 'magazine', label: '1 + 2 left', hint: 'One large photo on the left, two stacked on the right', slots: [
    { cx: 30, cy: 50, w: 54, h: 88, rot: 0 }, { cx: 78, cy: 28, w: 36, h: 42, rot: 0 }, { cx: 78, cy: 72, w: 36, h: 42, rot: 0 },
  ] },
  { id: 'trio-right', family: 'magazine', label: '1 + 2 right', hint: 'Two stacked on the left, one large on the right', slots: [
    { cx: 22, cy: 28, w: 36, h: 42, rot: 0 }, { cx: 22, cy: 72, w: 36, h: 42, rot: 0 }, { cx: 70, cy: 50, w: 54, h: 88, rot: 0 },
  ] },
  { id: 'trio-top', family: 'magazine', label: '1 + 2 top', hint: 'One wide photo on top, two below', slots: [
    { cx: 50, cy: 27, w: 88, h: 46, rot: 0 }, { cx: 26, cy: 74, w: 42, h: 40, rot: 0 }, { cx: 74, cy: 74, w: 42, h: 40, rot: 0 },
  ] },
  { id: 'quad', family: 'magazine', label: '2 × 2', hint: 'Four equal tiles', slots: [
    { cx: 26, cy: 28, w: 44, h: 42, rot: 0 }, { cx: 74, cy: 28, w: 44, h: 42, rot: 0 },
    { cx: 26, cy: 72, w: 44, h: 42, rot: 0 }, { cx: 74, cy: 72, w: 44, h: 42, rot: 0 },
  ] },
  { id: 'one-plus-three', family: 'magazine', label: '1 + 3', hint: 'One large left, three stacked right', slots: [
    { cx: 32, cy: 50, w: 56, h: 88, rot: 0 }, { cx: 80, cy: 20, w: 32, h: 26, rot: 0 },
    { cx: 80, cy: 50, w: 32, h: 26, rot: 0 }, { cx: 80, cy: 80, w: 32, h: 26, rot: 0 },
  ] },
  { id: 'hero-row', family: 'magazine', label: 'Hero + 3', hint: 'Wide hero on top, three across the bottom', slots: [
    { cx: 50, cy: 30, w: 90, h: 52, rot: 0 }, { cx: 18, cy: 77, w: 28, h: 34, rot: 0 },
    { cx: 50, cy: 77, w: 28, h: 34, rot: 0 }, { cx: 82, cy: 77, w: 28, h: 34, rot: 0 },
  ] },
  { id: 'five-mosaic', family: 'magazine', label: '1 + 4', hint: 'One large photo on the left, four small in a block on the right', slots: [
    { cx: 30, cy: 50, w: 54, h: 88, rot: 0 }, { cx: 68, cy: 28, w: 18, h: 42, rot: 0 },
    { cx: 88, cy: 28, w: 18, h: 42, rot: 0 }, { cx: 68, cy: 72, w: 18, h: 42, rot: 0 }, { cx: 88, cy: 72, w: 18, h: 42, rot: 0 },
  ] },
  { id: 'six-grid', family: 'magazine', label: '3 × 2', hint: 'Six equal tiles', slots: [
    { cx: 18, cy: 28, w: 30, h: 42, rot: 0 }, { cx: 50, cy: 28, w: 30, h: 42, rot: 0 }, { cx: 82, cy: 28, w: 30, h: 42, rot: 0 },
    { cx: 18, cy: 72, w: 30, h: 42, rot: 0 }, { cx: 50, cy: 72, w: 30, h: 42, rot: 0 }, { cx: 82, cy: 72, w: 30, h: 42, rot: 0 },
  ] },
  { id: 'polaroid-pile', family: 'polaroid', label: 'Pile', hint: 'A fixed overlapping pile in the middle', slots: [
    { cx: 42, cy: 48, w: 34, h: 78, rot: -11 }, { cx: 58, cy: 44, w: 34, h: 78, rot: 8 },
    { cx: 48, cy: 56, w: 36, h: 78, rot: 3 }, { cx: 36, cy: 40, w: 30, h: 78, rot: -18 },
    { cx: 64, cy: 58, w: 30, h: 78, rot: 14 }, { cx: 50, cy: 38, w: 28, h: 78, rot: -4 },
  ] },
  { id: 'polaroid-diagonal', family: 'polaroid', label: 'Diagonal', hint: 'Photos stepping down from left to right', slots: [
    { cx: 22, cy: 28, w: 32, h: 78, rot: -8 }, { cx: 40, cy: 40, w: 32, h: 78, rot: 4 },
    { cx: 58, cy: 52, w: 32, h: 78, rot: -5 }, { cx: 74, cy: 66, w: 32, h: 78, rot: 7 },
    { cx: 50, cy: 24, w: 26, h: 78, rot: 12 },
  ] },
  { id: 'polaroid-rows', family: 'polaroid', label: 'Two rows', hint: 'Two overlapping rows of tilted polaroids', slots: [
    { cx: 22, cy: 32, w: 30, h: 78, rot: -7 }, { cx: 50, cy: 28, w: 30, h: 78, rot: 5 }, { cx: 78, cy: 34, w: 30, h: 78, rot: -4 },
    { cx: 28, cy: 70, w: 30, h: 78, rot: 6 }, { cx: 56, cy: 74, w: 30, h: 78, rot: -8 }, { cx: 82, cy: 68, w: 30, h: 78, rot: 3 },
  ] },
  { id: 'polaroid-stairs', family: 'polaroid', label: 'Staircase', hint: 'A stepped flight of overlapping frames', slots: [
    { cx: 20, cy: 70, w: 30, h: 78, rot: -6 }, { cx: 36, cy: 56, w: 30, h: 78, rot: 4 },
    { cx: 52, cy: 42, w: 30, h: 78, rot: -3 }, { cx: 68, cy: 28, w: 30, h: 78, rot: 7 },
    { cx: 82, cy: 18, w: 26, h: 78, rot: -10 },
  ] },
  { id: 'polaroid-heart', family: 'polaroid', label: 'Heart', hint: 'A loose heart-shaped cluster', slots: [
    { cx: 32, cy: 32, w: 28, h: 78, rot: -14 }, { cx: 68, cy: 32, w: 28, h: 78, rot: 14 },
    { cx: 22, cy: 52, w: 26, h: 78, rot: -8 }, { cx: 78, cy: 52, w: 26, h: 78, rot: 8 },
    { cx: 50, cy: 48, w: 30, h: 78, rot: 2 }, { cx: 50, cy: 76, w: 28, h: 78, rot: -3 },
  ] },
  { id: 'polaroid-strip', family: 'polaroid', label: 'Strip', hint: 'A band of overlapping frames across the middle', slots: [
    { cx: 16, cy: 50, w: 28, h: 78, rot: -6 }, { cx: 34, cy: 46, w: 28, h: 78, rot: 5 },
    { cx: 52, cy: 52, w: 28, h: 78, rot: -4 }, { cx: 70, cy: 47, w: 28, h: 78, rot: 7 },
    { cx: 86, cy: 53, w: 26, h: 78, rot: -5 },
  ] },
  { id: 'polaroid-corners', family: 'polaroid', label: 'Corners', hint: 'Four polaroids pinning the corners, one in the middle', slots: [
    { cx: 20, cy: 22, w: 30, h: 78, rot: -10 }, { cx: 80, cy: 22, w: 30, h: 78, rot: 9 },
    { cx: 20, cy: 78, w: 30, h: 78, rot: 7 }, { cx: 80, cy: 78, w: 30, h: 78, rot: -8 },
    { cx: 50, cy: 50, w: 36, h: 78, rot: 3 },
  ] },
]

export function collageTemplate (id: string | undefined): CollageTemplate {
  return COLLAGE_TEMPLATES.find(t => t.id === id) || COLLAGE_TEMPLATES[0]
}

function templateSlots (id: string | undefined, n: number): TemplateSlot[] {
  const slots = collageTemplate(id).slots
  const out: TemplateSlot[] = []
  for (let i = 0; i < n; i++) {
    if (i < slots.length) { out.push({ ...slots[i] }); continue }
    const base = slots[i % slots.length]
    const k = Math.floor(i / slots.length)
    out.push({
      cx: Math.max(8, Math.min(92, base.cx + (hash01(i, 11) - 0.5) * 10 * k)),
      cy: Math.max(10, Math.min(90, base.cy + (hash01(i, 13) - 0.5) * 10 * k)),
      w: base.w * 0.85,
      ...(base.h !== undefined ? { h: base.h * 0.85 } : {}),
      rot: base.rot + (hash01(i, 17) - 0.5) * 14,
    })
  }
  return out
}

/** Mat height in % of frame HEIGHT as a line of the mat width w (% of frame
 *  width): height = k * w + c. The border is a fixed share of the frame, so
 *  it adds a constant c; the polaroid caption strip (0.205 of the mat width)
 *  stays proportional. Derived from the pixel maths of the stage and the MP4
 *  sprite: photo = (w - 2b) / photoAspect, mat = photo + top/side b + bottom,
 *  with b the border in % of frame width. Twin of mat_line() in
 *  backend/app/collage.py.
 *  When `photoNativeRatio` is supplied and shape is 'native', the mat line
 *  uses that photo's snapped native aspect instead of the global shape. */
function matLineFor (shape: CollageShape, fr: ReturnType<typeof photoFrame>, aspect: number, photoNativeRatio?: number): { k: number, c: number } {
  const b = frameBorderFrac(fr) * 100
  const a = photoAspect(shape, photoNativeRatio)
  const inv = 1 / a
  if (fr.shape === 'polaroid') return { k: (inv + 0.205) * aspect, c: (b - 2 * b * inv) * aspect }
  return { k: inv * aspect, c: (2 * b - 2 * b * inv) * aspect }
}

/** Default frame's mat line (for the global shape, no per-photo override). */
function matLine (shape: CollageShape, fr: ReturnType<typeof photoFrame>, aspect: number): { k: number, c: number } {
  return matLineFor(shape, fr, aspect)
}

/** Widest mat that fits a template slot's box for this photo's frame — the
 *  slot width, or less when the mat would be taller than the slot height. */
function templateSlotWidth (slot: TemplateSlot, spec: CollageSpec, i: number, aspect: number, ratios?: ArrayLike<number | undefined>): number {
  if (slot.h === undefined || !(slot.h > 0)) return slot.w
  const { k, c } = matLineFor(photoShape(spec, i), photoFrame(spec, spec.photos[i]), aspect, ratios?.[i])
  return Math.min(slot.w, (slot.h - c) / k)
}

/** Resting placement of every photo. Deterministic given the spec. */
/** Arrangement slot of every photo (index = photo index, value = slot index).
 *  Stored slots are used when they form a valid permutation; photos with a
 *  missing, duplicate or out-of-range slot take the lowest free slots in
 *  list order, so adding or removing photos never leaves a hole. */
export function arrangementSlots (spec: CollageSpec): number[] {
  const n = spec.photos?.length ?? 0
  const out: number[] = new Array(n).fill(-1)
  const taken = new Set<number>()
  for (let i = 0; i < n; i++) {
    const v = Number(spec.photos[i]?.slot)
    if (Number.isInteger(v) && v >= 0 && v < n && !taken.has(v)) { out[i] = v; taken.add(v) }
  }
  let free = 0
  for (let i = 0; i < n; i++) {
    if (out[i] >= 0) continue
    while (taken.has(free)) free++
    out[i] = free; taken.add(free)
  }
  return out
}

export function placements (spec: CollageSpec, aspect: number, ratios?: ArrayLike<number | undefined>): Placement[] {
  const raw = basePlacements(spec, aspect, ratios)
  if (spec.layout === 'free' || spec.photos.length < 2) return raw
  // Move each photo onto its slot's spot. Its own size multiplier stays with
  // the photo, so a big photo moved to a small slot stays big.
  const slots = arrangementSlots(spec)
  if (slots.every((slot, i) => slot === i)) return raw
  return slots.map((slot, i) => {
    const from = raw[slot]
    if (!from) return raw[i]
    const base = from.w / photoSize(spec, slot)
    return { cx: from.cx, cy: from.cy, rot: from.rot, w: base * photoSize(spec, i) }
  })
}

/** Mat height (% of frame HEIGHT) for photo i given its mat width w (% of frame
 *  width). Uses the photo's own shape (override or the collage default); a
 *  'native' shape uses the photo's measured aspect. */
export function photoMatHeight (spec: CollageSpec, i: number, w: number, aspect: number, ratios?: ArrayLike<number | undefined>): number {
  const fr = photoFrame(spec, spec.photos[i])
  const { k, c } = matLineFor(photoShape(spec, i), fr, aspect, ratios?.[i])
  return k * w + c
}

function basePlacements (spec: CollageSpec, aspect: number, ratios?: ArrayLike<number | undefined>): Placement[] {
  const n = Math.max(1, spec.photos.length)
  const seed = Math.trunc(spec.seed) || 1
  const out: Placement[] = []
  const cells = (count: number): { cols: number; rows: number; cellW: number; cellH: number } => {
    const cols = Math.max(1, Math.ceil(Math.sqrt(count)))
    const rows = Math.ceil(count / cols)
    const marginX = 7
    const marginY = 8
    return { cols, rows, cellW: (100 - 2 * marginX) / cols, cellH: (100 - 2 * marginY) / rows, }
  }
  // Mat height (% of frame HEIGHT) = k * w + c for the collage's default
  // frame — the pixel maths of the stage and the MP4. Every layout that fits
  // mats into cells limits their height with it, so rows never overlap
  // whatever the photo shape or frame style. For 'native' shape we use a
  // 4:3 default for cell sizing (the preview may not have measured every
  // photo yet); per-photo photoMatHeight is used by masonry/photowall where
  // heights differ meaningfully between photos.
  const { k: lineK, c: lineC } = matLine(spec.shape, photoFrame(spec, null), aspect)
  // Largest mat width (as % of frame width) that fits a grid cell: 80 % of
  // the cell width, and no taller than 90 % of the cell height (the seeded
  // tilt needs the rest).
  const fitWidth = (cellW: number, cellH: number): number => Math.min(cellW * 0.8, (cellH * 0.9 - lineC) / lineK)
  // Per-photo size: each photo's mat is the layout width times its multiplier
  // (bigger photos overlap their neighbours — that is the point).
  const widthOf = (base: number, i: number): number => base * photoSize(spec, i)
  // Per-photo mat height helper used by masonry/photowall where photos may
  // legitimately differ in shape.
  const matHof = (w: number, i: number): number => {
    const fr = photoFrame(spec, spec.photos[i])
    const { k, c } = matLineFor(photoShape(spec, i), fr, aspect, ratios?.[i])
    return k * w + c
  }
  if (spec.layout === 'grid') {
    const { cols, cellW, cellH } = cells(n)
    const w = fitWidth(cellW, cellH)
    for (let i = 0; i < n; i++) {
      const col = i % cols
      const row = Math.floor(i / cols)
      // Seeded tilt so Shuffle visibly rearranges even a strict grid.
      out.push({ cx: 7 + cellW * (col + 0.5), cy: 8 + cellH * (row + 0.5), w: widthOf(w, i), rot: (hash01(seed, i, 37) - 0.5) * 10 })
    }
  } else if (spec.layout === 'scatter') {
    const { cols, cellW, cellH } = cells(n)
    const w = fitWidth(cellW, cellH) * 0.94
    for (let i = 0; i < n; i++) {
      const col = i % cols
      const row = Math.floor(i / cols)
      const cx = 7 + cellW * (col + 0.28 + 0.44 * hash01(seed, i, 29))
      const cy = 8 + cellH * (row + 0.28 + 0.44 * hash01(seed, i, 31))
      out.push({ cx, cy, w: widthOf(w, i), rot: (hash01(seed, i, 37) - 0.5) * 26 })
    }
  } else if (spec.layout === 'filmstrip') {
    // A horizontal band of overlapping frames, like film frames edge to
    // edge — one row up to 5 photos, two rows beyond.
    const rows = n <= 5 ? 1 : 2
    const perRow = Math.ceil(n / rows)
    const firstRow = n - perRow * (rows - 1)
    for (let i = 0; i < n; i++) {
      const row = i < firstRow ? 0 : 1
      const cols = row === 0 ? firstRow : perRow
      const col = row === 0 ? i : i - firstRow
      const cellWr = (100 - 2 * 5) / cols
      const cellH = (100 - 2 * 12) / rows
      const w = Math.min(cellWr * 1.1, (cellH * 0.9 - lineC) / lineK)
      out.push({ cx: 5 + cellWr * (col + 0.5), cy: 12 + cellH * (row + 0.5), w: widthOf(w, i), rot: (hash01(seed, i, 37) - 0.5) * 8 })
    }
  } else if (spec.layout === 'fan') {
    // Cards fanned out from a point below the frame — each card tilts
    // along its spoke, like a hand of cards offered to the viewer.
    const L = 46
    const spread = Math.min(48, 10 + 7 * n)
    const a0 = n === 1 ? 0 : (hash01(seed, 0, 19) - 0.5) * 10
    const w = n <= 3 ? 36 : n <= 6 ? 30 : 26
    for (let i = 0; i < n; i++) {
      const a = ((n === 1 ? 0 : (spread * (i / (n - 1) - 0.5))) + a0) * Math.PI / 180
      out.push({
        cx: 50 + L * aspect * Math.sin(a),
        cy: 96 - L * Math.cos(a),
        w: widthOf(w, i),
        rot: a * 180 / Math.PI,
      })
    }
  } else if (spec.layout === 'masonry') {
    // Pinterest-style columns: seeded size variety, each photo stacked into
    // the shortest column (a single photo is simply centred). Per-photo
    // heights respect each photo's own aspect when shape === 'native'.
    if (n === 1) {
      const wMax = photoShape(spec, 0) === 'native' ? 48 : Math.min(40, (76 - lineC) / lineK)
      out.push({ cx: 50, cy: 50, w: widthOf(wMax, 0), rot: 0 })
    } else {
      const cols = n <= 2 ? 2 : n <= 9 ? 3 : 4
      const marginX = 6
      const cellW = (100 - 2 * marginX) / cols
      const base = cellW * 0.88
      const ws: number[] = []
      for (let i = 0; i < n; i++) ws.push(base * (0.82 + 0.36 * hash01(seed, i, 41)) * photoSize(spec, i))
      const simulate = (scale: number) => {
        const fills = new Array<number>(cols).fill(0)
        const res: { cx: number; cy: number }[] = []
        const gap = 2.5 * scale
        for (let i = 0; i < n; i++) {
          let c = 0
          for (let j = 1; j < cols; j++) if (fills[j] < fills[c] - 1e-9) c = j
          const mh = matHof(ws[i] * scale, i)
          res.push({ cx: marginX + cellW * (c + 0.5), cy: 12 + fills[c] + gap / 2 + mh / 2 })
          fills[c] += gap + mh
        }
        return { res, maxFill: Math.max(...fills) }
      }
      let sim = simulate(1)
      let fit = 1
      if (sim.maxFill > 76) { fit = 76 / sim.maxFill; sim = simulate(fit) }
      for (let i = 0; i < n; i++) out.push({ cx: sim.res[i].cx, cy: sim.res[i].cy, w: ws[i] * fit, rot: (hash01(seed, i, 37) - 0.5) * 6 })
    }
  } else if (spec.layout === 'honeycomb') {
    const cols = n <= 2 ? n : n <= 6 ? 3 : 4
    const rows = Math.ceil(n / cols)
    const gap = Number.isFinite(Number(spec.gap)) ? Math.max(0, Math.min(12, Number(spec.gap))) : 1.6
    const cellW = (100 - 8) / (cols + 0.5)
    const cellH = (100 - 16) / Math.max(1, rows)
    // Brick-tight: the gutter between rows equals the gutter between columns.
    const w = Math.min(cellW - gap, (cellH - gap - lineC) / lineK)
    for (let i = 0; i < n; i++) {
      const row = Math.floor(i / cols)
      const col = i % cols
      const ox = (row % 2) * cellW * 0.5
      out.push({ cx: 6 + ox + cellW * (col + 0.5), cy: 10 + cellH * (row + 0.5), w: widthOf(w, i), rot: (hash01(seed, i, 37) - 0.5) * 4 })
    }
  } else if (spec.layout === 'zigzag') {
    const cols = Math.max(1, Math.ceil(Math.sqrt(n)))
    const rows = Math.ceil(n / cols)
    const cellW = (100 - 12) / cols
    const cellH = (100 - 18) / rows
    const w = fitWidth(cellW, cellH) * 0.92
    for (let i = 0; i < n; i++) {
      const col = i % cols
      const row = Math.floor(i / cols)
      // Alternate rows shift a little left / right of centre — symmetric, so
      // the outer tiles of both rows stay inside the frame.
      const ox = ((row % 2) ? 0.14 : -0.14) * cellW
      out.push({ cx: 6 + ox + cellW * (col + 0.5), cy: 10 + cellH * (row + 0.5), w: widthOf(w, i), rot: ((row + col) % 2 ? 1 : -1) * (6 + 4 * hash01(seed, i, 37)) })
    }
  } else if (spec.layout === 'arc') {
    const w = n <= 4 ? 28 : 22
    for (let i = 0; i < n; i++) {
      const t = n === 1 ? 0.5 : i / (n - 1)
      const a = (12 + 156 * t) * Math.PI / 180
      out.push({
        cx: 50 + 40 * Math.cos(a),
        cy: 62 - 34 * Math.sin(a),
        w: widthOf(w, i),
        rot: 90 - a * 180 / Math.PI,
      })
    }
  } else if (spec.layout === 'photowall') {
    // A compact block of equal tiles with a small gutter. The column count
    // is the one that gives the largest tile for this frame and mat shape
    // (ties: the fewest empty cells); the block is centred and a short last
    // row is centred too, so the wall never has a hole. For 'native' shape
    // we size every tile by the TALLEST photo so even portrait mats fit in
    // every cell.
    const gap = Number.isFinite(Number(spec.gap)) ? Math.max(0, Math.min(12, Number(spec.gap))) : 0.7
    // Per-photo mat-height for a given tile width w (uses ratios when known);
    // the default frame's line is used when ratios are missing.
    const tileH = (w: number): number => {
      let h = 0
      for (let i = 0; i < n; i++) h = Math.max(h, matHof(w, i))
      return h
    }
    let best = { cols: 1, rows: n, w: 0, empty: 0 }
    for (let cols = 1; cols <= n; cols++) {
      const rows = Math.ceil(n / cols)
      const wAvail = (100 - gap * (cols + 1)) / cols
      // Find the largest w <= wAvail such that tileH(w) fits the row height.
      // For a non-native shape matH is linear (k*w+c); for native the tallest
      // photo's (k,c) is also linear so binary search works fine.
      let lo = 2, hi = Math.max(lo, wAvail)
      for (let _ = 0; _ < 12; _++) {
        const mid = (lo + hi) / 2
        const mh = tileH(mid)
        if (mh * rows + gap * (rows + 1) <= 100) lo = mid
        else hi = mid
      }
      const w = lo
      const empty = cols * rows - n
      if (w > best.w + 1e-9 || (Math.abs(w - best.w) <= 1e-9 && empty < best.empty)) best = { cols, rows, w, empty }
    }
    const { cols, rows } = best
    const w = Math.max(2, best.w)
    const matH = tileH(w)
    const y0 = (100 - (rows * matH + (rows - 1) * gap)) / 2
    for (let i = 0; i < n; i++) {
      const col = i % cols
      const row = Math.floor(i / cols)
      const inRow = row === rows - 1 ? n - cols * (rows - 1) : cols
      const x0 = (100 - (inRow * w + (inRow - 1) * gap)) / 2
      out.push({ cx: x0 + w / 2 + col * (w + gap), cy: y0 + matH / 2 + row * (matH + gap), w: widthOf(w, i), rot: 0 })
    }
  } else if (spec.layout === 'booth') {
    const w = Math.min(22, 90 / Math.max(1, n))
    for (let i = 0; i < n; i++) {
      out.push({ cx: 50, cy: 14 + (72 / Math.max(1, n)) * (i + 0.5), w: widthOf(w, i), rot: (hash01(seed, i, 37) - 0.5) * 2 })
    }
  } else if (spec.layout === 'silhouette') {
    // Photos packed along a heart curve (FigrCollage / Canva silhouette).
    const w = n <= 4 ? 22 : n <= 8 ? 16 : 12
    for (let i = 0; i < n; i++) {
      const t = (i / Math.max(1, n)) * 2 * Math.PI
      const hx = 16 * Math.pow(Math.sin(t), 3)
      const hy = 13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t)
      out.push({
        cx: 50 + hx * 2.1 + (hash01(seed, i, 29) - 0.5) * 3,
        cy: 48 - hy * 1.7 + (hash01(seed, i, 31) - 0.5) * 3,
        w: widthOf(w, i),
        rot: (hash01(seed, i, 37) - 0.5) * 14,
      })
    }
  } else if (spec.layout === 'cube') {
    // Three visible isometric faces, leftover photos as a small row underneath.
    const faces = [
      { cx: 48, cy: 48, w: 34, rot: 0 },
      { cx: 70, cy: 44, w: 20, rot: 8 },
      { cx: 48, cy: 28, w: 28, rot: -6 },
    ]
    for (let i = 0; i < n; i++) {
      if (i < 3) out.push({ cx: faces[i].cx, cy: faces[i].cy, w: widthOf(faces[i].w, i), rot: faces[i].rot })
      else {
        const k = i - 3
        const m = n - 3
        out.push({ cx: 18 + (64 / Math.max(1, m)) * (k + 0.5), cy: 84, w: widthOf(16, i), rot: (hash01(seed, i, 37) - 0.5) * 6 })
      }
    }
  } else if (spec.layout === 'free') {
    const w = n <= 3 ? 42 : n <= 6 ? 34 : 30
    for (let i = 0; i < n; i++) {
      const p = spec.photos[i] || { path: '' }
      const cx = num(p.cx) ?? 50
      const cy = num(p.cy) ?? 50
      const rot = num(p.rot) ?? 0
      const own = num(p.w)
      const base = own !== undefined && own > 0 ? Math.max(FREE_MIN_W, Math.min(FREE_MAX_W, own)) : w
      out.push({
        cx: Math.max(0, Math.min(100, cx)),
        cy: Math.max(0, Math.min(100, cy)),
        w: widthOf(base, i),
        rot,
      })
    }
  } else if (spec.layout === 'template') {
    // Each mat is scaled down to fit its slot's box (width and height), so
    // the mosaic keeps its rows and columns whatever the photo shape or
    // frame style; the per-photo size multiplier still applies on top.
    const slots = templateSlots(spec.template, n)
    for (let i = 0; i < n; i++) out.push({ cx: slots[i].cx, cy: slots[i].cy, w: widthOf(templateSlotWidth(slots[i], spec, i, aspect, ratios), i), rot: slots[i].rot })
  } else {
    // stack: overlapping polaroids around the middle, seeded tilts
    const w = n <= 3 ? 42 : n <= 6 ? 34 : 30
    for (let i = 0; i < n; i++) {
      if (i === 0) { out.push({ cx: 50, cy: 46, w: widthOf(w, i), rot: (hash01(seed, i, 17) - 0.5) * 22 }); continue }
      const ang = hash01(seed, i, 11) * 2 * Math.PI
      const r = 5 + hash01(seed, i, 13) * 8
      out.push({
        cx: 50 + Math.cos(ang) * r * 0.9,
        cy: 46 + Math.sin(ang) * r / aspect,
        w: widthOf(w, i),
        rot: (hash01(seed, i, 17) - 0.5) * 22,
      })
    }
  }
  return out
}

/** Auto-stagger default for photo i's delay (seconds). Photo 0 appears 0.15 s
 *  after the hold starts; the rest spread over at most ~2.4 s, capped at
 *  0.32 s apart. These are the values an untouched collage uses. */
export function defaultDelay (n: number, i: number): number {
  if (i <= 0) return 0.15
  return n > 1 ? Math.min(0.32, 2.4 / (n - 1)) : 0
}

/** Photo i's delay in seconds — the stored value if present, the auto default
 *  otherwise. Clamped to 0..30. */
export function photoDelay (spec: CollageSpec, i: number): number {
  const photos = spec.photos ?? []
  const raw = photos[i]?.delay as number | string | boolean | undefined | null
  let d = NaN
  if (raw !== undefined && raw !== null && typeof raw !== 'boolean' && !(typeof raw === 'string' && raw.trim() === '')) d = Number(raw)
  if (!Number.isFinite(d)) d = defaultDelay(photos.length, i)
  return Math.max(0, Math.min(30, d))
}

/** Bounds for a photo's own Free-layout width (`CollagePhoto.w`). */
export const FREE_MIN_W = 4
export const FREE_MAX_W = 100

/** Centre reached by dragging a Free-layout mat: preserve the grab offset by
 *  applying pointer movement as a percentage of the stage dimensions. */
export function freeDragCenter (cx: number, cy: number, dx: number, dy: number, stageWidth: number, stageHeight: number): { cx: number; cy: number } {
  const px = stageWidth > 0 ? dx / stageWidth * 100 : 0
  const py = stageHeight > 0 ? dy / stageHeight * 100 : 0
  return {
    cx: Math.max(0, Math.min(100, cx + px)),
    cy: Math.max(0, Math.min(100, cy + py)),
  }
}

/** A tilt in degrees folded into (-180, 180] and rounded, so a dragged turn
 *  stores one tidy number that CSS and FFmpeg's rotate both read the same way
 *  (clockwise, y growing downwards). */
export function normalizeTilt (degrees: number, decimals = 1): number {
  const raw = Number(degrees)
  if (!Number.isFinite(raw)) return 0
  let d = ((raw + 180) % 360 + 360) % 360 - 180
  if (d <= -180) d = 180
  const f = Math.pow(10, Math.max(0, Math.min(6, Math.trunc(decimals))))
  const out = Math.round(d * f) / f
  return out === -180 ? 180 : out
}

/** A photo's stored Free tilt in degrees (0 when it has none, or junk). */
export function photoTilt (photo: CollagePhoto | null | undefined): number {
  const raw = photo?.rot as number | string | boolean | undefined | null
  if (raw === undefined || raw === null || typeof raw === 'boolean') return 0
  if (typeof raw === 'string' && raw.trim() === '') return 0
  return normalizeTilt(Number(raw))
}

/** Turn one photo in a Free arrangement (degrees, clockwise). 0 straightens it
 *  and drops the stored value, so an untouched photo keeps its original spec. */
export function setPhotoRot (photos: CollagePhoto[], index: number, degrees: number): CollagePhoto[] {
  const value = normalizeTilt(degrees)
  return photos.map((photo, i) => {
    if (i !== index) return photo
    const { rot, ...rest } = photo
    void rot
    return value === 0 ? rest : { ...rest, rot: value }
  })
}

/** Angle (degrees) of a pointer at (px, py) around a pivot (ox, oy) in client
 *  coordinates — the maths behind the preview's rotate handle. Screen y grows
 *  downwards, so a clockwise turn on screen is a positive angle, matching CSS. */
export function pointerAngle (ox: number, oy: number, px: number, py: number): number {
  return Math.atan2(py - oy, px - ox) * 180 / Math.PI
}

/** Tilt reached by a rotate drag: the tilt at grab time plus the angle the
 *  pointer travelled around the mat's pivot. A positive `snap` (Shift) rounds
 *  the result to whole steps of that many degrees. */
export function rotateDragTilt (startTilt: number, startAngle: number, angle: number, snap = 0): number {
  const step = Number.isFinite(Number(snap)) && Number(snap) > 0 ? Number(snap) : 0
  const next = startTilt + (angle - startAngle)
  return normalizeTilt(step ? Math.round(next / step) * step : next)
}

/** Signed distance of the preview's rotate knob from a mat's pivot, along the
 *  mat's own "above the top edge" direction after its turn (`upY` is that
 *  direction's y component, so a photo turned 180° lifts downwards on screen).
 *  `band` is the range of camera-local y the frame actually shows — the camera
 *  window — and `half` the knob's own half height in the same units. A knob
 *  that the frame would clip jumps to the other side of the mat; when neither
 *  side is on screen (a photo hanging over both edges) it sits on the pivot, so
 *  it stays visible and reachable whatever the arrangement. */
export function rotateKnobLift (gap: number, pivotY: number, upY: number, band: [number, number], half: number): number {
  const reach = Math.max(0, Number(gap) || 0)
  const fits = (lift: number) => {
    const y = pivotY + upY * lift
    return y - half >= band[0] && y + half <= band[1]
  }
  if (fits(reach)) return reach
  if (fits(-reach)) return -reach
  return 0
}

/** Where the selection ends up when the photo strip moves a photo from one
 *  index to another (drag to reorder, or the ‹ › buttons): it follows the photo
 *  it was on instead of silently pointing at whichever neighbour slid into that
 *  place. `selected` is null when nothing is selected. */
export function selectionAfterMove (selected: number | null, from: number, to: number): number | null {
  if (selected === null) return null
  if (from === to) return selected
  if (selected === from) return to
  const lo = Math.min(from, to)
  const hi = Math.max(from, to)
  if (selected < lo || selected > hi) return selected
  return from < to ? selected - 1 : selected + 1
}

/** Where the selection ends up when a photo leaves the collage: the selected
 *  photo itself deselects (its size and tilt controls would be about a photo
 *  that is gone), a later one keeps being the same photo. */
export function selectionAfterRemove (selected: number | null, removed: number): number | null {
  if (selected === null) return null
  if (selected === removed) return null
  return selected > removed ? selected - 1 : selected
}

/** Photos of a Free arrangement seeded from what another arrangement shows:
 *  each photo keeps its displayed centre, tilt and mat size (the size is
 *  stored as the photo's own width before its size multiplier, so the
 *  multiplier keeps working). `keepStored` prefers a photo's previously
 *  stored free position/size over the displayed one (the "Free" choice in
 *  the picker restores a manual layout that way); a drop onto the preview
 *  wants exactly what is on screen and passes false. */
export function freeFromDisplayed (spec: CollageSpec, aspect: number, keepStored: boolean, ratios?: ArrayLike<number | undefined>): CollagePhoto[] {
  if (spec.layout === 'free') return spec.photos
  const pls = placements(spec, aspect, ratios)
  return spec.photos.map((p, i) => {
    const pl = pls[i]
    const shown = pl ? { cx: pl.cx, cy: pl.cy, rot: pl.rot, w: pl.w / photoSize(spec, i) } : { cx: 50, cy: 50, rot: 0, w: undefined }
    return keepStored
      ? { ...p, cx: p.cx ?? shown.cx, cy: p.cy ?? shown.cy, rot: p.rot ?? shown.rot, w: p.w ?? shown.w }
      : { ...p, ...shown }
  })
}

/** Photo i's mat size multiplier — the stored value if present (clamped to
 *  0.5..3). When randomSize is on and this photo has no explicit size,
 *  a seeded value between randomSizeMin and randomSizeMax is used. */
export function photoSize (spec: CollageSpec, i: number): number {
  const raw = (spec.photos ?? [])[i]?.size as number | string | boolean | undefined | null
  let v = NaN
  if (raw !== undefined && raw !== null && typeof raw !== 'boolean' && !(typeof raw === 'string' && raw.trim() === '')) v = Number(raw)
  if (!Number.isFinite(v) && spec.randomSize === true) {
    const lo = Math.max(0.5, Math.min(1.5, Number.isFinite(Number(spec.randomSizeMin)) ? Number(spec.randomSizeMin) : 0.7))
    const hi = Math.max(0.5, Math.min(1.5, Number.isFinite(Number(spec.randomSizeMax)) ? Number(spec.randomSizeMax) : 1.3))
    const a = Math.min(lo, hi)
    const b = Math.max(lo, hi)
    v = a + (b - a) * hash01(Math.trunc(spec.seed) || 1, i, 41)
  }
  if (!Number.isFinite(v)) v = 1
  return Math.max(0.5, Math.min(3, v))
}

const clampPhotoSize = (value: number): number => Number.isFinite(value) ? Math.max(0.5, Math.min(3, value)) : 1

/** Change one photo's size without materialising defaults for its neighbours.
 *  In random-size mode, untouched photos therefore stay random. */
export function setPhotoSize (photos: CollagePhoto[], index: number, size: number): CollagePhoto[] {
  const value = clampPhotoSize(size)
  return photos.map((photo, i) => i === index ? { ...photo, size: value } : photo)
}

/** Scale the whole collage toward a target average size while keeping the
 *  current relative sizes (including seeded random sizes). The editor stores
 *  the result on each photo and turns random mode off, so the slider has a
 *  stable, visible effect until the user asks for a fresh random arrangement. */
export function scaleAllPhotoSizes (spec: CollageSpec, targetAverage: number): CollagePhoto[] {
  const photos = spec.photos ?? []
  if (!photos.length) return []
  const target = clampPhotoSize(targetAverage)
  const sizes = photos.map((_, i) => photoSize(spec, i))
  const average = sizes.reduce((sum, value) => sum + value, 0) / sizes.length || 1
  const ratio = target / average
  return photos.map((photo, i) => ({
    ...photo,
    size: Math.round(clampPhotoSize(sizes[i] * ratio) * 1000) / 1000,
  }))
}

/** The next stored beat at or after time t (in the hold clock), or null when
 *  the beat list runs out first. */
export function nextBeat (beats: number[], t: number): number | null {
  for (const b of beats) if (b >= t - 1e-9) return b
  return null
}

/** When photo i starts its entrance (seconds from segment start): the sum of
 *  the delays of photos 0..i plus the lead-in handle. With beat sync on, the
 *  nominal time rolls forward to the next stored beat — several photos may
 *  share a beat (the "pile lands on the drop" reveal). */
export function photoStart (spec: CollageSpec, i: number, leadIn = 0): number {
  const authored = photoAt(spec, i)
  // An authored arrival wins outright, beats included: see photoAt().
  if (authored !== undefined) return leadIn + authored
  let hold = 0
  for (let k = 0; k <= i; k++) hold += photoDelay(spec, k)
  if (spec.beatSync === true) {
    const beats = (Array.isArray(spec.beats) ? spec.beats : []).filter(b => typeof b === 'number' && Number.isFinite(b))
    const snapped = nextBeat(beats, hold)
    if (snapped !== null) hold = snapped
  }
  return leadIn + hold
}

/** How long an entrance takes from its start until the photo is fully at
 *  rest (drop 0.55 s fall, pop 0.5 s spring, swing ~2 s until the pendulum
 *  has visibly settled, none 0 — photos appear with the slide). */
export const ENTRANCE_LENGTH: Record<CollageAnim, number> = {
  drop: 0.55, pop: 0.5, swing: 2.0, flip: 0.45, none: 0,
  fade: 0.45, slide: 0.5, rise: 0.5, tumble: 0.6, zoom: 0.55,
  fold: 0.55, glitch: 0.5, ink: 0.55, brush: 0.5,
  // The mask reveals take their lengths from the same table the render's twin
  // reads, so a reveal cannot be a different length in the preview than in the
  // MP4 — and adding a kind there cannot leave one missing here.
  ...Object.fromEntries(
    (Object.keys(COLLAGE_GEOM) as CollageGeomAnim[]).map(id => [id, COLLAGE_GEOM[id].length])),
  ...Object.fromEntries((Object.keys(COLLAGE_LOOK_ENTRANCE) as CollageLookEntrance[])
    .map(id => [id, COLLAGE_LOOK_ENTRANCE[id].length])),
  ...COLLAGE_REVEAL_LENGTH,
} as Record<CollageAnim, number>

/** One entrance's alpha ramp in seconds, at speed 1. Both engines read this
 *  number — the preview as the divisor of a ramp, the export as `fade=t=in:` —
 *  so a photo cannot be a different opacity in the MP4 than in the editor at the
 *  same frame. `fade` and `ink` are the two whose preview alpha is a curve
 *  rather than a ramp; the export keeps the ramp, which is close on purpose and
 *  has always been. */
export const ENTRANCE_FADE: Record<CollageAnim, number> = {
  drop: 0.22, pop: 0.18, swing: 0.15, flip: 0.15, none: 0, fade: 0.45,
  slide: 0.18, rise: 0.18, tumble: 0.16, zoom: 0.16, fold: 0.14, glitch: 0.12,
  ink: 0.4, brush: 0.16,
  ...Object.fromEntries((Object.keys(COLLAGE_GEOM) as CollageGeomAnim[])
    .map(id => [id, COLLAGE_GEOM[id].fade])),
  ...Object.fromEntries((Object.keys(COLLAGE_LOOK_ENTRANCE) as CollageLookEntrance[])
    .map(id => [id, COLLAGE_LOOK_ENTRANCE[id].fade])),
  ...Object.fromEntries(COLLAGE_REVEALS.map(id => [id, 0])),
} as Record<CollageAnim, number>

/** Bounds of the entrance speed multiplier: the range the exits already use, so
 *  one slider grammar means the same thing for arriving and for leaving. */
export const ENTRANCE_SPEED_MIN = 0.05
export const ENTRANCE_SPEED_MAX = 2

/** The speed multiplier on photo i's entrance — its own if it has one, the
 *  collage's otherwise, 1 when either is missing or malformed (twin of
 *  `anim_speed`). */
export function animSpeed (spec: CollageSpec, i?: number): number {
  const raw = i === undefined ? spec.animSpeed
    : (i < (spec.photos?.length ?? 0) ? spec.photos?.[i]?.animSpeed : undefined) ?? spec.animSpeed
  const v = Number(raw)
  return Number.isFinite(v) && v > 0 ? Math.max(ENTRANCE_SPEED_MIN, Math.min(ENTRANCE_SPEED_MAX, v)) : 1
}

/** Seconds photo i's entrance takes at its speed. EVERY length in the engine is
 *  read through here: a speed that scaled the sweep but not the alpha ramp, the
 *  pendulum or the size ladder would produce a photo that arrives in one shot
 *  and settles in another. */
// ---------------------------------------------------------------------------
// Random entrances
// ---------------------------------------------------------------------------

/** mulberry32: 12 lines of deterministic noise. The shuffle needs to be
 *  repeatable from its seed — the same seed and the same pool must hand back the
 *  same assignment, so a "roll again" can be undone and a screenshot of the
 *  picker still describes the file. */
function rngFrom (seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6D2B79F5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export interface CollageShuffleOptions {
  /** families to draw from; missing = every family in the catalogue */
  families?: CollageAnimFamily[]
  /** no photo gets the same entrance as another, while the pool can supply it */
  oneOfEach?: boolean
  /** the seed actually used, so the caller can store it next to the result */
  seed?: number
  /** which lane to roll: the arrival, or the departure that replays an arrival
   *  backwards. One roll per lane over the same pool and the same per-photo lock,
   *  because the catalogue is shared and a photo's lock means "its choreography". */
  lane?: 'anim' | 'exit'
}

/** Pick a random entrance per photo and hand back the concrete ids.
 *
 *  The result is **materialised**, not a `random` marker in the spec: the engines
 *  then see ordinary ids, so nothing has to agree about a random number generator
 *  across two languages, and reopening the project shows and renders exactly the
 *  file you previewed. The seed is stored alongside so a re-roll can be
 *  reproduced, and a photo the user locked keeps its own entrance either way. */
export function collageShuffle (spec: CollageSpec, count: number, opts: CollageShuffleOptions = {}) {
  const seed = Number.isFinite(opts.seed) ? (opts.seed as number) >>> 0 : (Date.now() & 0x7fffffff) >>> 0
  const rng = rngFrom(seed || 1)
  const wanted = opts.families?.length ? opts.families : null
  const pool = collageAnimRows().filter(r => r.id !== 'none' && (!wanted || wanted.includes(r.family)))
  const lane = opts.lane ?? 'anim'
  const locked = new Set<number>()
  spec.photos?.forEach((p, i) => { if (p?.animLock && (lane === 'exit' ? p.exit : p.anim)) locked.add(i) })
  const chosen: (CollageAnimation | undefined)[] = []
  const used = new Set<string>()
  let spare = pool.slice()
  for (let i = 0; i < count; i++) {
    const own = (lane === 'exit' ? spec.photos?.[i]?.exit : spec.photos?.[i]?.anim) as CollageAnimation | undefined
    if (locked.has(i) && own) { chosen.push(own); continue }
    if (!pool.length) { chosen.push(own); continue }
    let pick: CollageAnimRow | undefined
    if (opts.oneOfEach) {
      if (!spare.length) spare = pool.slice()        // fewer names than photos: repeat, but not in the same order
      const j = Math.floor(rng() * spare.length) % spare.length
      pick = spare.splice(j, 1)[0]
      // a locked photo's name is out of the running too, so "one of each" cannot
      // hand the same entrance to the locked photo and to a rolled one
      if (own && pick.id === own) pick = spare.length ? spare.splice(Math.floor(rng() * spare.length), 1)[0] : pick
    } else {
      pick = pool[Math.floor(rng() * pool.length) % pool.length]
    }
    used.add(pick.id)
    chosen.push(pick.id)
  }
  return { anims: chosen, seed }
}

/** The shortest entrance either engine will run, and the narrowest window the timing
 *  bar offers — the same 0.12 the lane calls `MIN_WINDOW`, kept as its own constant here
 *  because the engine must not depend on the editor's file. `MIN_ENTRANCE_WINDOW` in
 *  backend/app/collage.py. */
export const MIN_ENTRANCE_WINDOW = 0.12

export function entranceLength (spec: CollageSpec, i: number): number {
  // An authored `land` outranks the speed: the bar says when the photo is finished
  // arriving and the animation fills that span. Floored so a window dragged shut still
  // gives the curves something to run instead of arriving before they start.
  const start = photoStart(spec, i, 0)
  const land = photoLand(spec, i)
  if (land !== undefined && land > start) return Math.max(MIN_ENTRANCE_WINDOW, land - start)
  return (ENTRANCE_LENGTH[resolveAnim(photoAnim(spec, i))] ?? 0) / animSpeed(spec, i)
}

/** …and the same for the alpha ramp, so the fade keeps pace with the motion.
 *  Stretched with the window when an authored `land` outranks the speed, so the picture is
 *  fully opaque at the instant the bar says it has finished arriving. Identical without a
 *  `land`, because then the window and the animation's own length are the same number.
 *  Mirrors `entrance_fade()` in backend/app/collage.py. */
export function entranceFade (spec: CollageSpec, i: number): number {
  const spd = animSpeed(spec, i)
  const own = (ENTRANCE_LENGTH[resolveAnim(photoAnim(spec, i))] ?? 0) / spd
  const base = (ENTRANCE_FADE[resolveAnim(photoAnim(spec, i))] ?? 0) / spd
  if (!(own > 0) || !(base > 0)) return base
  const window = entranceLength(spec, i)
  return Math.min(window, base * (window / own))
}

// ---------------------------------------------------------------------------
// The shape of an arrival: which curve it runs on, and where it stands still
// ---------------------------------------------------------------------------
// A curve does not choose a different move, it chooses a different clock for the
// move the photo already has — so the warp is applied to the progress every
// channel is read at, and the offsets, the rotation, the size ladder the render
// samples and a reveal's sweep cannot drift apart. Twins of the same names in
// backend/app/collage.py; tests/test_collage_motion_curve.py compares them.
export function cleanCurve (raw: unknown): CollageCurve | undefined {
  return COLLAGE_CURVES.includes(raw as CollageCurve) && raw !== 'linear' ? raw as CollageCurve : undefined
}

export function photoCurve (spec: CollageSpec, i: number): CollageCurve {
  return cleanCurve(spec.photos[i]?.curve) ?? 'linear'
}

function secondsOf (raw: unknown): number {
  const v = typeof raw === 'number' && Number.isFinite(raw) ? raw : 0
  return Math.max(0, Math.min(MOVE_DELAY_MAX, v))
}

/** The dead seconds this photo spends standing still at each end of its arrival. */
export function moveDelays (spec: CollageSpec, i: number): [number, number] {
  const p = spec.photos[i]
  return [secondsOf(p?.moveIn), secondsOf(p?.moveEnd)]
}

/** Where the fly actually happens, given the window: an offset and a length. The
 *  delays are taken out of the window, never added to it, and a photo whose delays
 *  eat it keeps `MIN_MOVE_FLY` so it still arrives. */
export function moveSpan (spec: CollageSpec, i: number, ent: number): [number, number] {
  const window = ent > 0 ? ent : 0
  const [headIn, tailIn] = moveDelays(spec, i)
  const budget = Math.max(0, window - MIN_MOVE_FLY)
  const head = Math.min(headIn, budget)
  const tail = Math.min(tailIn, budget - head)
  return [head, Math.max(MIN_MOVE_FLY, window - head - tail)]
}

/** `q` on the clock named by `kind`. 0 at 0, 1 at 1, and `back` overshoots on the
 *  way, which is the whole point of choosing it. */
export function curveWarp (kind: CollageCurve, q: number): number {
  if (kind === 'easeIn') return q * q
  if (kind === 'easeOut') return q * (2 - q)
  if (kind === 'smooth') return q * q * (3 - 2 * q)
  if (kind === 'back') return 1 + 2.70158 * Math.pow(q - 1, 3) + 1.70158 * Math.pow(q - 1, 2)
  if (kind === 'sineOut') return Math.sin(Math.PI / 2 * q)
  return q
}

/** How far through its arrival photo i is at `ti`, on its own curve. The single
 *  place both ends read an entrance's progress from. */
export function entranceProgress (spec: CollageSpec, i: number, ti: number, t0: number, ent: number): number {
  const [head, fly] = moveSpan(spec, i, ent)
  return curveWarp(photoCurve(spec, i), clamp01((ti - t0 - head) / fly))
}

/** The offset a pendulum's clock starts at: `swing` shares the delays but its
 *  motion is a physical clock, not a progress, so no curve warps it. */
export function entranceClock (spec: CollageSpec, i: number, t0: number, ent: number): number {
  return t0 + moveSpan(spec, i, ent)[0]
}

// ---------------------------------------------------------------------------
// Exits - how the photos leave after the hold
// ---------------------------------------------------------------------------

/** How long one photo's exit fly takes. */
export const EXIT_LENGTH: Record<Exclude<CollageExit, 'none'>, number> = { sweep: 0.45, deal: 0.32, shuffle: 0.4, fade: 0.5, reverse: 0.5 }
/** Delay between consecutive photos leaving. */
export const EXIT_STAGGER: Record<Exclude<CollageExit, 'none'>, number> = { sweep: 0.05, deal: 0.22, shuffle: 0.1, fade: 0.08, reverse: 0.08 }

/** Every exit *mode* — the departures that are not an arrival read backwards.
 *  'none' (stay until the transition) first. The picker offers these plus every
 *  entrance animation, which is why this list is no longer the whole domain:
 *  `isExitChoice` is. */
/** The five departures that are not an arrival read backwards, with the words the
 *  editor shows for them. One list on purpose: the chips in the collage panel and the
 *  bottom of the exit browser are the same five buttons, and a hint that lives in two
 *  files is a hint that quietly stops matching. */
export const COLLAGE_EXIT_ROWS: { id: CollageExit, label: string, hint: string }[] = [
  { id: 'none', label: 'Stay on', hint: 'The photos stay on screen until the next slide takes over' },
  { id: 'sweep', label: 'Sweep out', hint: 'After the hold, every photo sweeps outward through its own position, fading as it goes' },
  { id: 'deal', label: 'Deal off', hint: 'The pile is dealt away one card at a time — top card first, off to the right' },
  { id: 'shuffle', label: 'Scatter off', hint: 'The photos scatter off in seeded random directions' },
  { id: 'fade', label: 'Fade out', hint: 'The photos fade away where they stand — no travel, no turn, the whole exit is the fade' },
  // Not a new motion but the photo's own entrance played backwards — the idea that
  // turned the exit list into the *entrance* list, so every animation in the
  // catalogue has a departure nobody had to write, and a wipe that opened the way it
  // closes. Picking any name above this row is that mode with a chosen curve.
  { id: 'reverse', label: 'Back the way it came', hint: 'Each photo re-runs its own entrance in reverse: a wipe wipes shut, a pop shrinks back, an iris closes' },
]

/** What `spec.exit` / `photo.exit` store: the five modes, or the id of the
 *  entrance to play backwards. Deliberately a plain string — the domain is the
 *  entrance catalogue, which grows — validated on read and on write by
 *  `isExitChoice` rather than by the type. */
export type CollageExitChoice = string

export const COLLAGE_EXITS: CollageExit[] = ['none', 'sweep', 'deal', 'shuffle', 'fade', 'reverse']

/** Can this name be stored as a photo's (or the collage's) exit? The four travel
 *  modes, 'reverse', 'none', and — since the exit catalogue became the entrance
 *  catalogue — any entrance id, stored name included: a bridged `slideleft` is a
 *  legal exit for the same reason it is a legal entrance, and it stays itself so
 *  the chip can still badge it. Mirrors the render's own validation. */
export function isExitChoice (name: unknown): boolean {
  if (typeof name !== 'string' || !name) return false
  if (name === 'none' || (COLLAGE_EXIT_MODES as readonly string[]).includes(name)) return true
  return collageEntranceIds().includes(resolveAnim(name))
}

/** The ids an animation may be: ours plus the bridged names, resolved. Built once
 *  per call on purpose — `collageAnimRows()` is the same list the picker browses,
 *  so an id that can be picked is an id that can be stored, in both directions. */
export function collageEntranceIds (): string[] {
  return collageAnimRows().map(r => resolveAnim(r.id))
}
/** The modes that actually leave: everything but 'none'. One list on purpose —
 *  `exitMode` and `normalizeCollage` used to keep their own, and when 'fade'
 *  was added to the chips and to `exitMode` but not to the one inside
 *  `normalizeCollage`, a whole-collage "Fade out" was dropped on the next load:
 *  the setting vanished, and with it the seconds the exit added to the slide. */
export const COLLAGE_EXIT_MODES: readonly CollageExit[] = COLLAGE_EXITS.filter(e => e !== 'none')

/** Bounds of the exit speed multiplier (the editor slider uses the same range). */
export const EXIT_SPEED_MIN = 0.05
export const EXIT_SPEED_MAX = 2

/** Which way a photo's reveal runs: 0 is the direction its kind is named for,
 *  1 mirrors it on the axis that kind declares. Per photo, inheriting the
 *  collage's own setting — a mosaic that all opens inward is a look, and being
 *  able to say it once is why the setting exists on both levels. */
export function photoRevealDir (spec: CollageSpec, i?: number): 0 | 1 {
  // A bridged name carries its own direction: FFmpeg's `slideleft` means the new
  // frame comes in from the right, so the photo that wipes must wipe the way its
  // name says rather than the way the collage was set to.
  if (i !== undefined) {
    const forced = bridgeDir(photoAnim(spec, i))
    if (forced !== null) return forced
    const own = spec.photos?.[i]?.animDir
    if (own === 0 || own === 1) return own
  }
  return spec.animDir === 1 ? 1 : 0
}

/** The exit speed multiplier, clamped; 1 when missing or malformed. */
export function exitSpeed (spec: CollageSpec): number {
  const v = Number(spec.exitSpeed)
  return Number.isFinite(v) && v > 0 ? Math.max(EXIT_SPEED_MIN, Math.min(EXIT_SPEED_MAX, v)) : 1
}

/** One photo's fly-out length, in seconds, at the spec's exit speed. Pass i
 *  for a photo that leaves on its own; omit it for the collage's setting. A
 *  departure that names an entrance is as long as that entrance's own arrival
 *  (the same number, scaled by *exit* speed rather than entrance speed, because
 *  the slider next to it is the one that says how fast photos leave); 'reverse'
 *  keeps its own length, so nothing about an existing slide changes. */
export function exitFlyLength (spec: CollageSpec, i?: number): number {
  const raw = exitChoice(spec, i)
  // With no departure animation the stop is a cut, and an authored `leave` is where the
  // cut happens: no fly, no fade, the window simply closes.
  if (raw === 'none') return 0
  if (i !== undefined) {
    const leave = photoLeave(spec, i)
    const until = photoUntil(spec, i)
    // Both inner and outer edge authored: the span between them IS the fly, read straight
    // off the two numbers the bar shows.
    if (leave !== undefined && until !== undefined && until > leave) return Math.max(0, until - leave)
  }
  const base = (EXIT_LENGTH as Record<string, number>)[raw]
    ?? (ENTRANCE_LENGTH as Record<string, number>)[resolveAnim(raw)] ?? 0
  return base / exitSpeed(spec)
}

/** The exit as it is stored: 'none' when the photo stays, otherwise one of the
 *  five modes or the id of the entrance to play backwards. `exitMode` below is
 *  what the *behaviour* is; this is what the *picker* shows, and the only thing
 *  that knows which animation the departure mirrors. */
export function exitChoice (spec: CollageSpec, i?: number): string {
  if (i !== undefined) {
    const own = spec.photos?.[i]?.exit
    if (typeof own === 'string' && isExitChoice(own)) return own
  }
  const shared = spec.exit
  return typeof shared === 'string' && isExitChoice(shared) && shared !== 'none' ? shared : 'none'
}

/** The animation a photo's departure reads backwards, '' when the exit is 'none'
 *  or one of the four travel modes (those add their own terms instead). 'reverse'
 *  is the same mechanism pointed at the photo's own arrival — which is all it
 *  ever was, and why an exit costs no new curves per animation: the entrance
 *  chain below is evaluated a second time with the exit's window and a mirrored
 *  progress, in both engines. */
export function exitAnimation (spec: CollageSpec, i: number): string {
  const raw = exitChoice(spec, i)
  if (raw === 'none' || (COLLAGE_EXIT_MODES as readonly string[]).includes(raw)) return ''
  if (raw === 'reverse') return resolveAnim(photoAnim(spec, i))
  return resolveAnim(raw)
}

/** The exit mode: the collage's setting, or photo i's own when i is given. A
 *  missing or unknown override inherits; 'none' has to be written explicitly
 *  to keep one photo on screen while the others leave. Any entrance id reports
 *  itself as 'reverse', because that is how it behaves: no fly of its own, the
 *  arrival's curve running backwards. */
export function exitMode (spec: CollageSpec, i?: number): CollageExit {
  const raw = exitChoice(spec, i)
  if (raw === 'none') return 'none'
  return (COLLAGE_EXIT_MODES as readonly string[]).includes(raw) ? raw as CollageExit : 'reverse'
}

/** The mode that sets the ORDER of the exit: the collage's own exit when it
 *  has one, otherwise the first photo that leaves on its own. A mixed exit
 *  still needs one shared schedule, or the photos would leave in an order
 *  nobody chose. */
export function exitScheduleMode (spec: CollageSpec): CollageExit {
  const own = exitMode(spec)
  if (own !== 'none') return own
  const photos = spec.photos ?? []
  for (let i = 0; i < photos.length; i++) {
    const m = exitMode(spec, i)
    if (m !== 'none') return m
  }
  return 'none'
}

/** When photo i starts leaving, relative to the end of the hold. 'deal'
 *  clears the top of the pile first (photo n-1 leaves first); the others
 *  go in story order. `exitReverse` flips the order so the last/top photo
 *  leaves first in every mode. */
export function exitOffset (spec: CollageSpec, i: number): number {
  if (exitMode(spec, i) === 'none') return 0
  const mode = exitScheduleMode(spec)
  if (mode === 'none') return 0
  const n = spec.photos?.length ?? 0
  const speed = exitSpeed(spec)
  const rev = spec.exitReverse === true
  if (mode === 'deal') return EXIT_STAGGER.deal / speed * Math.max(0, rev ? i : n - 1 - i)
  return EXIT_STAGGER[mode] / speed * (rev ? Math.max(0, n - 1 - i) : i)
}

/** Photo i's authored arrival, or undefined when the stagger schedule owns it.
 *  `at`/`until` are the only per-photo times a person can write, and they exist
 *  because the pile's model is a *sequence*: photo i starts at the sum of the
 *  delays before it and then lingers until the end of the hold, leaving on its
 *  exit offset. Good default, bad way to say "this one only during the second
 *  line". A photo with neither is the old behaviour to the millisecond, which is
 *  what the twin tests below insist on. Mirrors `photo_at()` in collage.py. */
export function photoAt (spec: CollageSpec, i: number): number | undefined {
  const value = spec.photos?.[i]?.at
  const v = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(v) && v >= 0 ? v : undefined
}

/** Photo i's authored departure — the instant it is fully gone, not the instant
 *  it starts leaving, because that is what a lane's right edge is. */
export function photoUntil (spec: CollageSpec, i: number): number | undefined {
  const value = spec.photos?.[i]?.until
  const v = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(v) && v > 0 ? v : undefined
}

/** Photo i's authored "entrance finished" instant — mirrors `photo_land()`. */
export function photoLand (spec: CollageSpec, i: number): number | undefined {
  const value = spec.photos?.[i]?.land
  const v = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(v) && v > 0 ? v : undefined
}

export const OPACITY_MIN = 0.05
export const OPACITY_MAX = 1

function photoField (spec: CollageSpec, i: number, key: keyof CollagePhoto): unknown {
  const p = spec.photos?.[i] as unknown as Record<string, unknown> | undefined
  return p ? p[key] : undefined
}

/** How see-through photo i is, 0.05–1. Missing, junk or a boolean is 1: the photo is the
 *  picture, not a watermark. Mirrors `photo_opacity()` in backend/app/collage.py. */
export function photoOpacity (spec: CollageSpec, i: number): number {
  const raw = photoField(spec, i, 'opacity')
  if (raw === undefined || raw === null || typeof raw === 'boolean') return 1
  const v = Number(raw)
  if (!Number.isFinite(v)) return 1
  return Math.max(OPACITY_MIN, Math.min(OPACITY_MAX, v))
}

/** (horizontal, vertical) mirror of photo i — two independent flags, because a flop and a
 *  flip mean different things to the person asking and `scaleX: -1` carries only one. */
export function photoMirror (spec: CollageSpec, i: number): [boolean, boolean] {
  return [photoField(spec, i, 'flipH') === true, photoField(spec, i, 'flipV') === true]
}

/** Is photo i switched off? Its slot, order and timing stay; nothing of it is composited,
 *  and it does not hold the slide open. */
export function photoHidden (spec: CollageSpec, i: number): boolean {
  return photoField(spec, i, 'hidden') === true
}

/** Editor state: a locked photo takes no group edit. The render never reads it, but — like
 *  `animLock` — it has to survive the save or the lock silently unlocks on reopen. */
export function photoLocked (spec: CollageSpec, i: number): boolean {
  return photoField(spec, i, 'locked') === true
}

/** The one question the timing maths asks about `hidden`: does this photo count? */
export function photoVisible (spec: CollageSpec, i: number): boolean {
  return !photoHidden(spec, i)
}

/** The three effects the popup offers for the pile, now askable of one photo: its own
 *  boolean wins, the pile's flag is what a photo without an opinion inherits. Mirrors
 *  `photo_switch()` in the backend, including the tri-state — an explicit `false` is a
 *  decision, not a default, so the normaliser keeps it. */
export type PhotoSwitchKey = 'depth' | 'kenBurns' | 'sway'

export function photoSwitch (spec: CollageSpec, i: number, key: PhotoSwitchKey): boolean {
  const own = photoField(spec, i, key)
  if (typeof own === 'boolean') return own
  return (spec as unknown as Record<string, unknown>)[key] === true
}

/** What photo i itself says about one of the three, before the pile is consulted:
 *  `true`, `false`, or `undefined` for "inherit". An editor needs the difference — a switch
 *  drawn from `photoSwitch()` cannot tell "the pile says yes" from "this photo says yes", and
 *  the only way back to inheriting is to see that it is not saying anything at all. */
export function photoSwitchState (spec: CollageSpec, i: number, key: PhotoSwitchKey): boolean | undefined {
  const own = photoField(spec, i, key)
  return typeof own === 'boolean' ? own : undefined
}

/** Does photo i get pushed back as later photos land? (Twin of `photo_depth()`.) */
export function photoDepth (spec: CollageSpec, i: number): boolean {
  return photoSwitch(spec, i, 'depth')
}

/** Does photo i keep growing after it lands? (Twin of `photo_ken_burns()`.) */
export function photoKenBurns (spec: CollageSpec, i: number): boolean {
  return photoSwitch(spec, i, 'kenBurns')
}

/** Does photo i idle-turn after landing? (Twin of `photo_sway()`.) */
export function photoSway (spec: CollageSpec, i: number): boolean {
  return photoSwitch(spec, i, 'sway')
}

// ---------------------------------------------------------------------------
// Per-photo captions. The pile's own `spec.caption` is the style every photo without one
// inherits, so "apply to all" stays one number instead of twelve copies. Twin of
// `clean_caption()` / `photo_caption()` / `caption_filter()` in backend/app/collage.py —
// the same five numbers decide where the line sits in both engines.
// ---------------------------------------------------------------------------

export interface CollageCaption {
  text: string
  /** Font size as a fraction of the mat's width, 0.02–0.16. */
  size?: number
  color?: string
  style?: 'plain' | 'outline' | 'band'
  align?: 'left' | 'center' | 'right'
  /** Where the line sits: in the band under the picture (`bottom`, which is what every caption
   *  written before this option had), or inside the picture at its top or its middle. */
  place?: 'top' | 'center' | 'bottom'
  /** Caption family; absent means the slide's own font. */
  font?: string
}

export const CAPTION_SIZE_MIN = 0.02
export const CAPTION_SIZE_MAX = 0.16
export const CAPTION_TEXT_MAX = 120
export const CAPTION_DEFAULTS = { size: 0.055, color: '#2f322c', style: 'plain', align: 'center', place: 'bottom' } as const

/** The three vertical places a caption line can take. `bottom` is the polaroid band the mat was
 *  designed around; `top` and `center` put the line *on* the picture, inset by the same pad the
 *  left and right alignments measure from. Same tuple as `CAPTION_PLACES` in backend/app/collage.py,
 *  and `captionLayout()` here is the preview's copy of the `place` branch in `caption_filter()`. */
export const CAPTION_PLACES = ['bottom', 'top', 'center'] as const

/** The family a caption falls back to when neither it nor the slide names one — the same
 *  string as `CAPTION_FONT_FALLBACK` in backend/app/collage.py. */
export const CAPTION_FALLBACK_FONT = 'Montserrat'

/** Which family a caption is drawn in: its own, the slide's, then the app's default. The
 *  preview feeds this to `fontStack()` and the render to `caption_fontfile()` in the same
 *  order, so the name the font picker shows is the name the MP4 opens a file for. */
export function captionFontFamily (capFont?: string | null, itemFont?: string, defaultsFont?: string): string {
  for (const candidate of [capFont, itemFont, defaultsFont, CAPTION_FALLBACK_FONT]) {
    const name = typeof candidate === 'string' ? candidate.trim() : ''
    if (name) return name
  }
  return CAPTION_FALLBACK_FONT
}

const HEX_COLOR = /^#([0-9a-fA-F]{6})$/

/** A usable caption from whatever the editor sent, or null for "no caption". Mirrors
 *  `clean_caption()`: a bare string is a note typed straight onto the photo, and an empty
 *  text is no caption at all — clearing the field clears the mat. */
/** The look half of a caption, every default left unwritten. The pile's `caption` is this and
 *  nothing else: a style the captioned photos share, never a sentence printed on all of them. */
export function cleanCaptionStyle (raw: unknown): Partial<CollageCaption> {
  const src = (raw && typeof raw === 'object') ? raw as Record<string, unknown> : null
  const out: Partial<CollageCaption> = {}
  if (!src) return out
  const size = typeof src.size === 'number' ? src.size : Number(src.size)
  if (typeof src.size !== 'boolean' && src.size !== undefined && src.size !== null && src.size !== '' && Number.isFinite(size)) {
    const clamped = Math.round(Math.max(CAPTION_SIZE_MIN, Math.min(CAPTION_SIZE_MAX, size)) * 10000) / 10000
    if (clamped !== CAPTION_DEFAULTS.size) out.size = clamped
  }
  const color = typeof src.color === 'string' ? src.color.trim() : ''
  if (HEX_COLOR.test(color) && color.toLowerCase() !== CAPTION_DEFAULTS.color) out.color = color.toLowerCase() as CollageCaption['color']
  if (src.style === 'outline' || src.style === 'band') out.style = src.style
  if (src.align === 'left' || src.align === 'right') out.align = src.align
  if (src.place === 'top' || src.place === 'center' || src.place === 'bottom') out.place = src.place
  const font = typeof src.font === 'string' ? src.font.trim() : ''
  if (font) out.font = font.slice(0, 64)
  return out
}

export function cleanCaption (raw: unknown): CollageCaption | null {
  const value = typeof raw === 'string' ? { text: raw } : raw
  if (!value || typeof value !== 'object') return null
  const src = value as Record<string, unknown>
  const text = String(src.text ?? '').split(/\s+/).filter(Boolean).join(' ').slice(0, CAPTION_TEXT_MAX)
  if (!text) return null
  const out: CollageCaption = { text, ...cleanCaptionStyle(src) }
  const size = typeof src.size === 'number' ? src.size : Number(src.size)
  // Whatever was chosen is kept, including a choice equal to the default: 'plain' on one
  // photo is an answer to the pile's 'band'. (Mirrors clean_caption_style().)
  if (Number.isFinite(size) && typeof src.size !== 'boolean' && src.size !== undefined && src.size !== null && src.size !== '') {
    out.size = Math.round(Math.max(CAPTION_SIZE_MIN, Math.min(CAPTION_SIZE_MAX, size)) * 10000) / 10000
  }
  const color = typeof src.color === 'string' ? src.color.trim() : ''
  if (HEX_COLOR.test(color)) out.color = color.toLowerCase() as CollageCaption['color']
  if (src.style === 'outline' || src.style === 'band') out.style = src.style
  if (src.align === 'left' || src.align === 'right') out.align = src.align
  if (src.place === 'top' || src.place === 'center' || src.place === 'bottom') out.place = src.place
  const font = typeof src.font === 'string' ? src.font.trim() : ''
  if (font) out.font = font.slice(0, 64)
  return out
}

/** A caption with every default filled in — the shape both engines place from. */
export type CollageCaptionFull = CollageCaption & {
  size: number
  color: string
  style: 'plain' | 'outline' | 'band'
  align: 'left' | 'center' | 'right'
  place: 'top' | 'center' | 'bottom'
}

/** Photo i's caption with its defaults filled in, or null when it has nothing to say. */
export function photoCaption (spec: CollageSpec, i: number): CollageCaptionFull | null {
  const own = cleanCaption(photoField(spec, i, 'caption'))
  if (own === null) return null
  // The pile's caption is a style, never a sentence: `text` is dropped so a line written for
  // the collage cannot silently print itself on every photo.
  return { ...CAPTION_DEFAULTS, ...cleanCaptionStyle(spec.caption), ...own } as CollageCaptionFull
}

/** Where the caption line goes on a mat, in the mat's own pixels: both engines call this
 *  the same function of the same four numbers (`mat_w`, `mat_h`, `photo_h`, `border`,
 *  `bottom`), which is what lets the preview's `<span>` and the render's `drawtext` agree.
 *  The band under a polaroid mat belongs to the caption; a frame with no room puts the line
 *  inside the picture's lower edge instead. */
export function captionLayout (cap: CollageCaption, matW: number, matH: number, photoH: number, border: number, bottom: number) {
  // Math.round, which is what the backend's floor(x + 0.5) does — half up, both engines
  const size = Math.max(6, Math.min(Math.max(matW, matH), Math.floor((cap.size ?? CAPTION_DEFAULTS.size) * matW + 0.5)))
  const pad = Math.max(2, Math.round(border * 0.6))
  const band = bottom - size
  const place = cap.place ?? CAPTION_DEFAULTS.place
  // `bottom` is the original rule, untouched: a caption nobody re-placed lands where it always
  // did, which is the whole promise to a project that was made before this option existed. The
  // other two ride the picture, inset by `pad` — the same distance `align: left/right` keeps from
  // the sides — so a line at any height belongs to the frame the same way.
  const y = place === 'top' ? Math.max(0, Math.round(border + pad))
    : place === 'center' ? Math.max(0, Math.round(border + (photoH - size) / 2))
      : band >= size * 0.9
        ? Math.max(0, Math.round(photoH + border + band / 2 - size / 2))
        : Math.max(0, matH - Math.round(size) - Math.max(3, Math.round(matH * 0.02)))
  return { size, pad, y, align: cap.align ?? CAPTION_DEFAULTS.align, place, left: pad, bottomOffset: matH - y }
}

/**
 * Where a caption's box sits on its mat, in CSS. Both `CollageSlideStage` (the popup preview) and
 * the V2 editor's live preview read this one function, and they must: the whole point of the preview
 * is that the line you styled is the line that renders, so a second copy of the placement maths in
 * the editor would be free to drift from the stage. The three alignments are the three drawtext
 * `x=` expressions — centred text in a full-width box, or the box pushed to one side by the same
 * pad — and a band shrinks the box to its text so the background hugs the line, which is what
 * drawtext's `box=1:boxborderw=` paints.
 */
export interface CollageCaptionBox {
  top: number; fontSize: number; lineHeight: number; color: string; maxWidth: number;
  left: number | 'auto'; right: number | 'auto'; textAlign: 'left' | 'right' | 'center';
  display: 'inline-block' | 'block'; width?: string; marginInline?: string; textShadow?: string;
}

export function captionBox (cap: CollageCaption, lay: { size: number, pad: number, y: number, align: string }, matW: number): CollageCaptionBox {
  const align: 'left' | 'right' | 'center' = lay.align === 'left' ? 'left' : lay.align === 'right' ? 'right' : 'center'
  const band = cap.style === 'band'
  const outline = cap.style === 'outline'
  const halo = Math.max(1, lay.size / 12)
  const box: CollageCaptionBox = {
    top: lay.y, fontSize: lay.size, lineHeight: 1, color: cap.color ?? CAPTION_DEFAULTS.color, maxWidth: matW - 2 * lay.pad,
    textAlign: align, display: band ? 'inline-block' : 'block',
    left: align === 'left' ? lay.pad : align === 'center' ? 0 : 'auto',
    right: align === 'right' ? lay.pad : align === 'center' ? 0 : 'auto',
    ...(band && align === 'center' ? { width: 'fit-content', marginInline: 'auto' } : {}),
    ...(outline ? { textShadow: `0 0 ${Math.max(1, lay.size / 8)}px #fff, ${halo}px 0 0 #fff, -${halo}px 0 0 #fff, 0 -${halo}px 0 0 #fff, ${halo}px ${halo}px 0 #fff` } : {}),
  }
  return box
}

/** The caption's two look classes, from the same `style` field `captionBox` reads. */
export function captionClasses (cap: CollageCaption) {
  return `collage-caption${cap.style === 'band' ? ' band' : ''}${cap.style === 'outline' ? ' outline' : ''}`
}

/** Photo i's authored "departure begins" instant — mirrors `photo_leave()`. */
export function photoLeave (spec: CollageSpec, i: number): number | undefined {
  const value = spec.photos?.[i]?.leave
  const v = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(v) && v > 0 ? v : undefined
}

/** When photo i starts leaving — the single place that answer is kept, in both
 *  engines. An authored `leave` is the first word; then an authored `until`, read
 *  back over the fly; otherwise the end of the hold moved by the photo's own exit
 *  offset. Never in front of the photo's own arrival (that would ask the curves to
 *  run backwards). */
export function exitStart (spec: CollageSpec, i: number, leadIn = 0): number {
  const floor = photoStart(spec, i, leadIn) + entranceLength(spec, i)
  const leave = photoLeave(spec, i)
  if (leave !== undefined) return Math.max(floor, leadIn + leave)
  const until = photoUntil(spec, i)
  if (until !== undefined) return Math.max(floor, leadIn + until - exitFlyLength(spec, i))
  return leadIn + baseDuration(spec) + exitOffset(spec, i)
}

/** When photo i is fully gone — one answer for the bar's right edge, the render's
 *  overlay window and the slide's own length. Mirrors `window_end()`. */
export function windowEnd (spec: CollageSpec, i: number, leadIn = 0): number {
  return exitStart(spec, i, leadIn) + exitFlyLength(spec, i)
}

/** The four boundaries of photo i's window on the slide's own clock, which is what a
 *  timing bar draws. `baseDuration`/`exitTotal` never see these as a group, so a bar
 *  built from those two disagrees with a bar built from this. Mirrors `photo_window()`.
 *
 *  `photoEdges` and not `photoWindow`, because `photoWindow` is the narrower question the timing lane
 *  asks — the two boundaries a write has to freeze — and that name is #97's, shared by both engines. */
export function photoEdges (spec: CollageSpec, i: number, leadIn = 0): { start: number, land: number, leave: number, gone: number } {
  const start = photoStart(spec, i, leadIn)
  const ent = entranceLength(spec, i)
  return { start, land: start + ent, leave: exitStart(spec, i, leadIn), gone: windowEnd(spec, i, leadIn) }
}

/** The photo's visible window as the render clips it — the pair the timing lane draws, and the
 *  pair a lane write has to freeze. `to` is `windowEnd`, so a photo that was never told to leave
 *  ends at the end of the slide: the hold is time the last photo is *still on screen*, not a
 *  background pause after it. The floor is the lane's own `MIN_WINDOW`, which this module keeps as
 *  `MIN_ENTRANCE_WINDOW` because it imports nothing (see that constant). Replaces the copy the
 *  lane used to keep, so the bar and the writer cannot disagree about what is on screen. */
export function photoWindow (spec: CollageSpec, i: number, leadIn = 0): { from: number, to: number } {
  const from = photoStart(spec, i, leadIn)
  const to = windowEnd(spec, i, leadIn)
  return { from, to: Math.max(to, from + MIN_ENTRANCE_WINDOW) }
}

/** Write one photo's lane edge without moving anybody else's.
 *
 *  The schedule is shared: `exitStart` of a photo with nothing authored reads `baseDuration`, which
 *  is the whole pile's last landing plus the hold. So writing one row's `until` re-answers every
 *  other row — a drag meant to shorten one photo slid its neighbours along with it. Freezing the
 *  windows that are actually on screen, in the same write, is what makes the lane mean "this photo
 *  only". A group drag arrives as one write per row, which is exactly why the write must not be
 *  expanded over the selection. Nothing to mirror in `backend/app/collage.py`: the render only reads
 *  what is stored, so this is a writer's decision and not a second copy of a rule. */
export function writePhotoWindow (spec: CollageSpec, index: number, lane: 'at' | 'until', value: string): CollagePhoto[] {
  return (spec.photos ?? []).map((p, i) => {
    const next = { ...p }
    if (value !== '') {
      const w = photoWindow(spec, i)
      if (next.at === undefined) next.at = w.from
      if (next.until === undefined) next.until = w.to
    }
    if (i === index) {
      const v = value === '' ? NaN : Number(value)
      if (Number.isFinite(v) && v >= 0) next[lane] = Math.round(Math.min(600, v) * 1000) / 1000
      else delete next[lane]
    }
    return next
  })
}

/** The instant the frame is empty of photos. Mirrors `last_photo_gone()`. */
export function lastPhotoGone (spec: CollageSpec, leadIn = 0): number {
  const n = spec.photos?.length ?? 0
  if (!n) return 0
  let last = 0
  for (let i = 0; i < n; i++) {
    // A switched-off photo is not on screen, so it cannot be the reason the slide is still
    // running; all photos off is 0.0 and the hold in front of it is the slide.
    if (photoHidden(spec, i)) continue
    last = Math.max(last, windowEnd(spec, i, leadIn))
  }
  return last
}

/** The nearest instant the MP4 can actually show at `fps`. A time between two frames is
 *  not a choice but a surprise: the browser changes on the number, FFmpeg on the frame.
 *  Mirrors `quantise_seconds()`. */
export function quantiseSeconds (value: number, fps: number): number {
  const rate = Number.isFinite(fps) && fps > 0 ? fps : 25
  return Math.floor(Math.max(0, value) * rate + 0.5) / rate
}

/** Total seconds the exit adds to the slide: when the last photo to leave is
 *  gone — its own offset plus its own fly. */
export function exitTotal (spec: CollageSpec): number {
  const n = spec.photos?.length ?? 0
  if (!n) return 0
  let worst = 0
  for (let i = 0; i < n; i++) {
    if (exitMode(spec, i) === 'none' || photoHidden(spec, i)) continue
    worst = Math.max(worst, exitOffset(spec, i) + exitFlyLength(spec, i))
  }
  return worst
}

const round2 = (v: number) => Math.round(v * 100) / 100

/** The slide duration before any exit: the last photo's start + its
 *  entrance + the hold after it ('none' photos are all on screen from the
 *  first frame, so just the hold). 0 for an empty collage. */
export function baseDuration (spec: CollageSpec): number {
  const photos = spec.photos ?? []
  if (!photos.length) return 0
  const h = Number(spec.hold)
  const hold = Number.isFinite(h) ? Math.max(0, Math.min(120, h)) : 2
  // With per-photo entrances the slide has to stay up until the LAST photo
  // has finished arriving — which is not necessarily the last one to start.
  // A collage whose photos all just appear is on screen from frame one, so it
  // is only the hold (the stagger delays are not waiting time then).
  let last = 0
  let animated = false
  for (let i = 0; i < photos.length; i++) {
    if (photoHidden(spec, i)) continue  // not on screen to wait for
    const anim = photoAnim(spec, i)
    if (anim !== 'none') animated = true
    last = Math.max(last, photoStart(spec, i, 0) + entranceLength(spec, i))
  }
  let base = animated ? last + hold : hold
  // …and a photo authored to *leave* later than the pile drags the slide with it,
  // or its own stop would be cut off by the end of the frame. Only authored
  // departures are consulted, so this cannot recurse: exitStart() reads
  // baseDuration() only for a photo that has no `until` of its own.
  for (let i = 0; i < photos.length; i++) {
    // …and a hidden photo's authored stop is not a stop: it is not on screen to hold.
    if (photoHidden(spec, i)) continue
    if (photoUntil(spec, i) !== undefined) {
      base = Math.max(base, exitStart(spec, i, 0) + exitFlyLength(spec, i))
    }
  }
  return round2(base)
}

/** The slide duration implied by the photo timings: the moment the last photo is gone,
 *  and nothing after it. This is what the editor writes into the slide.
 *
 *  Equal to `baseDuration + exitTotal` for every collage with no authored times — the
 *  schedule's tail is by construction the last window to close, and a photo that stays on
 *  ends exactly at `baseDuration` — and shorter than that reserve the moment an authored
 *  stop lands inside it. Reserving a tail nobody is using is the "the collage is only
 *  ending after some seconds" report. */
export function collageDuration (spec: CollageSpec): number {
  const photos = spec.photos ?? []
  if (!photos.length) return 0
  return round2(lastPhotoGone(spec))
}

/** Background blur: one CSS blur() radius in px on the 1920-wide stage (the
 *  preview draws it at stage scale, so it matches the render). */
export function bgBlurCssPx (blur: number): number {
  return 2 + 58 * clamp01(Number.isFinite(blur) ? blur : 0)
}

/** Background blur: FFmpeg boxblur luma radius for the same strength. */
export function bgBlurRadius (blur: number): number {
  return Math.max(1, Math.round(bgBlurCssPx(blur) / 2))
}

/** The entrance curve for animation `anim` sampled at `ti` — the whole arrival in
 *  one place, so a *departure* can be the same code with another id and another
 *  window (see `photoState`'s exit step). `t0` is when the curve starts, `ent` how
 *  long it runs, `fade` its alpha ramp, `spd` the clock a pendulum compresses and
 *  `push` the depth a landing photo has been shoved back by. */
function entranceState (spec: CollageSpec, i: number, anim: string, t0: number, ent: number,
                        fade: number, spd: number, ti: number, push: number): PhotoState {
  let st: PhotoState
    if (anim === 'drop') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const settle = Math.pow(1 - q, 3)          // 1 → 0, outCubic
      st = { dx: 0, dy: -26 * settle, rot: -7 * settle, scale: 1 - DEPTH.scale * push, scaleX: 1, alpha: clamp01((ti - t0) / fade), dim: DEPTH.dim * push }
    } else if (anim === 'pop') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const back = 1 + 2.70158 * Math.pow(q - 1, 3) + 1.70158 * Math.pow(q - 1, 2)
      st = { dx: 0, dy: 0, rot: 0, scale: (0.55 + 0.45 * back) * (1 - DEPTH.scale * push), scaleX: 1, alpha: clamp01((ti - t0) / fade), dim: DEPTH.dim * push }
    } else if (anim === 'flip') {
      // A card flipping open around its vertical axis: edge-on (4 % width)
      // with an outBack overshoot, straightening as it settles.
      const q = entranceProgress(spec, i, ti, t0, ent)
      const back = 1 + 2.70158 * Math.pow(q - 1, 3) + 1.70158 * Math.pow(q - 1, 2)
      st = { dx: 0, dy: 0, rot: -4 * (1 - q), scale: 1 - DEPTH.scale * push, scaleX: Math.max(0.04, 0.04 + 0.96 * back), alpha: clamp01((ti - t0) / fade), dim: DEPTH.dim * push }
    } else if (anim === 'swing') {
      // The pendulum is the one entrance measured in raw seconds — its decay and
      // period are physical, not a curve over a window — so speed compresses the
      // clock it runs on rather than a divisor.
      const tau = Math.max(0, ti - entranceClock(spec, i, t0, ent)) * spd
      // Damped pendulum around the pin: 14° amplitude, ~1.6 s period, settles
      // in a few swings (the "pinned photo gallery" motion).
      const rot = 14 * Math.exp(-1.3 * tau) * Math.cos(2 * Math.PI * tau / 1.6)
      st = { dx: 0, dy: 0, rot, scale: 1, scaleX: 1, alpha: clamp01(tau / 0.15), dim: 0 }
    } else if (anim === 'fade') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      st = { dx: 0, dy: 0, rot: 0, scale: 1, scaleX: 1, alpha: q * q * (3 - 2 * q), dim: 0 }
    } else if (anim === 'slide') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const settle = Math.pow(1 - q, 3)
      st = { dx: -28 * settle, dy: 0, rot: 0, scale: 1, scaleX: 1, alpha: clamp01((ti - t0) / fade), dim: 0 }
    } else if (anim === 'rise') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const settle = Math.pow(1 - q, 3)
      st = { dx: 0, dy: 22 * settle, rot: 0, scale: 1, scaleX: 1, alpha: clamp01((ti - t0) / fade), dim: 0 }
    } else if (anim === 'tumble') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const settle = Math.pow(1 - q, 3)
      st = { dx: 10 * settle, dy: -18 * settle, rot: 28 * settle, scale: 1 - 0.15 * settle, scaleX: 1, alpha: clamp01((ti - t0) / fade), dim: 0 }
    } else if (anim === 'zoom') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const back = 1 + 2.70158 * Math.pow(q - 1, 3) + 1.70158 * Math.pow(q - 1, 2)
      st = { dx: 0, dy: 0, rot: 0, scale: 0.2 + 0.8 * back, scaleX: 1, alpha: clamp01((ti - t0) / fade), dim: 0 }
    } else if (anim === 'fold') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const back = 1 + 2.70158 * Math.pow(q - 1, 3) + 1.70158 * Math.pow(q - 1, 2)
      st = { dx: 0, dy: 0, rot: 0, scale: 1, scaleX: Math.max(0.04, 0.04 + 0.96 * back), alpha: clamp01((ti - t0) / fade), dim: 0 }
    } else if (anim === 'glitch') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const j = (1 - q) * (1 - q)
      const seed = Math.trunc(Number(spec.seed)) || 1
      st = { dx: (hash01(seed, i, 61) - 0.5) * 10 * j, dy: (hash01(seed, i, 63) - 0.5) * 6 * j, rot: (hash01(seed, i, 65) - 0.5) * 8 * j, scale: 1, scaleX: 1 + (hash01(seed, i, 67) - 0.5) * 0.18 * j, alpha: clamp01((ti - t0) / fade), dim: 0.15 * j }
    } else if (anim === 'ink') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const blob = q * q * (3 - 2 * q)
      st = { dx: 0, dy: 0, rot: 0, scale: 0.35 + 0.65 * blob, scaleX: 1, alpha: blob, dim: 0 }
    } else if (anim === 'brush') {
      const q = entranceProgress(spec, i, ti, t0, ent)
      const settle = Math.pow(1 - q, 3)
      st = { dx: -36 * settle, dy: 0, rot: 0, scale: 1, scaleX: Math.max(0.12, 1 - 0.55 * settle), alpha: clamp01((ti - t0) / fade), dim: 0 }
    } else if (isCollageLookEntrance(anim)) {
      // The photo does not move: its colour arrives. Every transform field is at
      // rest and only the alpha ramp belongs here — sat, brightness, hue and the
      // invert are composed into one set of channels by photoLookState, which is
      // what the render's hue/eq/negate chain and the preview's CSS string both read.
      st = { dx: 0, dy: 0, rot: 0, scale: 1 - DEPTH.scale * push, scaleX: 1,
        alpha: clamp01((ti - t0) / fade), dim: 0 }
    } else if (isGeomAnim(anim)) {
      // The paper family, evaluated from one row of `COLLAGE_GEOM` rather than a
      // branch each: the render's twin turns the SAME row into FFmpeg expressions,
      // so a curve cannot mean one motion here and another one in the MP4.
      const q = entranceProgress(spec, i, ti, t0, ent)
      const row = COLLAGE_GEOM[anim]
      const v = (c: GeomCurve | undefined, base: number) => geomCurve(c, q, base)
      st = {
        dx: v(row.dx, 0), dy: v(row.dy, 0), rot: v(row.rot, 0),
        scale: v(row.scale, 1) * (1 - DEPTH.scale * push),
        scaleX: v(row.scaleX, 1),
        alpha: clamp01((ti - t0) / fade), dim: v(row.dim, 0),
      }
    } else if (isCollageReveal(anim)) {
      // A mask reveal: the photo sits exactly where it will stay and is
      // *uncovered*. Everything about the shape lives in collageReveal.ts, which
      // the render reads too — this branch only says how far the sweep has got.
      st = { dx: 0, dy: 0, rot: 0, scale: 1, scaleX: 1, alpha: 1, dim: 0, revealKind: anim, revealP: revealProgress(anim, entranceProgress(spec, i, ti, t0, ent)), revealDir: photoRevealDir(spec, i) }
    } else {
      // none: the photos are simply part of the slide from the first frame,
      // incoming transition included.
      st = { dx: 0, dy: 0, rot: 0, scale: 1, scaleX: 1, alpha: 1, dim: 0 }
    }
  return st
}

/** Animated state of photo i at segment time t. */
export function photoState (spec: CollageSpec, i: number, t: number, leadIn = 0, aspect = 16 / 9, ratios?: ArrayLike<number | undefined>): PhotoState {
  const t0 = photoStart(spec, i, leadIn)
  const push = pushDepth(spec, i, t, leadIn)
  const anim = resolveAnim(photoAnim(spec, i))
  const spd = animSpeed(spec, i)
  // Both through the helpers, so an authored `land` moves the curves, the alpha ramp and
  // the renderer together rather than only the bar that shows them.
  const ent = entranceLength(spec, i)
  const fade = entranceFade(spec, i)
  // A 'reverse' exit re-runs this photo's own entrance backwards over its exit
  // window, so leaving is arriving read in reverse — the same curves, the same
  // mask, and nothing to keep in sync for each animation. One number does it: the
  // time the entrance curves are sampled at.
  const exMode = exitMode(spec, i)
  const exStart = exitStart(spec, i, leadIn)
  const exQ = exMode === 'none' ? 0 : clamp01((t - exStart) / exitFlyLength(spec, i))
  const ti = exMode === 'reverse' && exQ > 0 ? t0 + ent * (1 - exQ) : t
  let st = entranceState(spec, i, anim, t0, ent, fade, spd, ti, push)
  // …and an exit may name any arrival at all. Then the departure is *that* entrance
  // read backwards over the exit window rather than the photo's own, which is one
  // extra call to the same chain — no exit is authored per animation, in this engine
  // or the render, so the exit catalogue can never fall behind the entrance one.
  // Replacing the arrival's contribution costs nothing: by the moment a photo leaves
  // it has long since settled, and every curve below is at rest at q = 1.
  const exAnim = exitAnimation(spec, i)
  if (exQ > 0 && exAnim && exAnim !== anim) {
    const exEnt = exitFlyLength(spec, i)
    const exSpd = exitSpeed(spec)
    st = entranceState(spec, i, exAnim, exStart, exEnt,
                       ((ENTRANCE_FADE as Record<string, number>)[exAnim] ?? 0) / exSpd, exSpd,
                       exStart + exEnt * (1 - exQ), push)
  }
  const end = photoEnd(spec, i)
  if (end) {
    // Carried to the place the person wrote on the arrival's own curve, so the curve picker
    // and the two delays move it with everything else the arrival does — and so a photo that
    // was sent somewhere still arrives the way it always did, only further.
    const qe = entranceProgress(spec, i, ti, t0, ent)
    st.dx += (end.dx ?? 0) * qe
    st.dy += (end.dy ?? 0) * qe
    if (end.zoom !== undefined) st.scale *= 1 + (end.zoom - 1) * qe
    st.rot += (end.rot ?? 0) * qe
  }
  if (photoKenBurns(spec, i)) {
    const land = t0 + ent
    const kb = clamp01((t - land) / Math.max(0.8, collageDuration(spec) * 0.7))
    const seed = Math.trunc(Number(spec.seed)) || 1
    st.scale *= 1 + 0.08 * kb
    st.dx += (hash01(seed, i, 51) - 0.5) * 5 * kb
    st.dy += (hash01(seed, i, 53) - 0.5) * 3.5 * kb
  }
  if (photoSway(spec, i) && (t - t0) > ent * 0.7) {
    st.rot += 1.5 * Math.sin(t * 2.15 + i * 0.9)
  }
  st = addMotion(spec, i, t, st, t0, ent, leadIn)
  // Exit: after the hold (and every entrance) the photos leave the frame —
  // each one its own way when it has an override.
  const mode = exMode
  // Which animation the departure mirrors: the photo's own for 'reverse', the chosen
  // one otherwise, and '' for the four travel modes. Two lines below it says whether
  // the leaving is a closing mask, which must not also be dimmed.
  const exA = exAnim || anim
  if (mode !== 'none') {
    const seed = Math.trunc(Number(spec.seed)) || 1
    const te0 = exStart
    const qe = exQ
    if (qe > 0) {
      const ease = qe * qe                       // accelerating fly
      if (mode === 'reverse') {
        // Nothing to add — the mirrored curve above IS the departure, and an arrival
        // with an alpha ramp of its own leaves on that ramp backwards. Only an
        // entrance that never touched its alpha needs help going: those fade over the
        // fly, linearly, because `fade=t=out` in the render is. Testing the animation
        // instead of the sampled opacity is the fix for a photo that used to *brighten*
        // halfway out — a drop-style arrival sits at full opacity for most of its fly
        // and only dims at the end, so the instant check switched the linear fade on and
        // off, while the MP4 (whose `fade=t=out` window is that same ramp) never
        // flickered. Preview and render now agree on exactly the curve.
        if (!isCollageReveal(exA) && ((ENTRANCE_FADE as Record<string, number>)[exA] ?? 0) <= 0) st.alpha = 1 - qe
      } else if (mode === 'fade') {
        // It leaves by fading where it stands: no travel, no turn, and the
        // whole fly is the fade — the movers fade over their last quarter.
        // Linear, because that is what the render's `fade=t=out` does.
      } else if (mode === 'sweep') {
        // Outward through the photo's own anchor direction.
        const pl = placements(spec, aspect, ratios)[i]
        const vx = (pl?.cx ?? 50) - 50
        const vy = (pl?.cy ?? 50) - 50
        const len = Math.hypot(vx, vy)
        const dirx = len < 1e-6 ? 0 : vx / len
        const diry = len < 1e-6 ? -1 : vy / len
        st.dx += 90 * dirx * ease
        st.dy += 90 * diry * ease
        st.rot += (hash01(seed, i, 71) - 0.5) * 20 * qe
      } else if (mode === 'deal') {
        // Dealt off to the right, one card at a time, with a little arc.
        st.dx += 90 * ease
        st.dy += -6 * Math.sin(Math.PI * qe)
        st.rot += 25 * qe
      } else {
        // Scattered off in seeded directions.
        const a = hash01(seed, i, 73) * 2 * Math.PI
        st.dx += 75 * Math.cos(a) * ease
        st.dy += 55 * Math.sin(a) * ease
        st.rot += (hash01(seed, i, 75) - 0.5) * 40 * qe
      }
      if (mode === 'fade') st.alpha *= 1 - qe
      else if (mode === 'reverse' && isCollageReveal(exA)) {
        // the mask IS the departure, and the render fades nothing for it, so the
        // last-quarter dim the travel modes need would grey out a frame the MP4 has
      } else st.alpha *= 1 - clamp01((qe - 0.75) / 0.25)
    }
  }
  // The visibility envelope, both ends: the photo does not exist before its
  // arrival starts, and does not exist after its departure ends. Every curve above
  // is at rest at q = 0, which hides a photo whose entrance ramps its own alpha but
  // not one that does not — 'none', a colour lane, a 12-frame snap — and those used
  // to sit on the canvas at full opacity until their delay was up. The render
  // enforces the same bounds by clipping its overlay windows (size_levels → clip),
  // so this is the preview catching up with the MP4, twin for twin.
  if (t < t0) st.alpha = 0
  else if (exMode !== 'none' && t >= exStart + exitFlyLength(spec, i)) st.alpha = 0
  else if (exMode === 'none' && photoUntil(spec, i) !== undefined && t >= exStart) st.alpha = 0
  // …and the photo's own extras, last, so they scale what is visible instead of fighting
  // the curves: opacity dims the composited result the way a layer's slider does, hidden
  // takes the picture out of the frame, and a mirror rides the transform the stage already
  // writes — a flop negates scaleX, a vertical flip is that same negation plus a half turn
  // (rotate(180)·scaleX(-1) is exactly scaleY(-1)). The render reaches the same pixels with
  // `colorchannelmixer=aa`, `hflip`/`vflip` and a refused overlay.
  // The fix point, after every scale has spoken and before the extras, so the marker, the
  // pixels and the MP4 all aim at the same point.
  {
    const [shiftX, shiftY] = focusShift(spec, i, st, aspect, ratios)
    if (shiftX || shiftY) { st.dx += shiftX; st.dy += shiftY }
  }
  if (photoHidden(spec, i)) st.alpha = 0
  else st.alpha = st.alpha * photoOpacity(spec, i)
  {
    const [flipH, flipV] = photoMirror(spec, i)
    if (flipH) st.scaleX = -st.scaleX
    if (flipV) { st.scaleX = -st.scaleX; st.rot = st.rot + 180 }
  }
  // An authored stop is a stop even when nothing was picked to leave with: the
  // photo is simply not composited after it. A cut, not a fade — 'none' plus a
  // dragged lane edge is the lane saying *gone*, and inventing a look nobody asked
  // for is how a preview ends up disagreeing with the MP4 it is the twin of.
  return st
}

/** Depth push-back: how many "pushed back" units photo i has accumulated by
 *  time t — every photo that lands after it pushes it back a little (eased
 *  over DEPTH.span seconds, starting partway through the newcomer's
 *  entrance), capped at DEPTH.max. 0 unless the spec asks for depth and the
 *  animation can show it (drop / pop). */
export function pushDepth (spec: CollageSpec, i: number, t: number, leadIn = 0): number {
  if (!photoDepth(spec, i)) return 0
  const anim = spec.animation
  if (anim !== 'drop' && anim !== 'pop' && anim !== 'flip') return 0
  const n = spec.photos?.length ?? 0
  let p = 0
  for (let j = i + 1; j < n; j++) {
    const tj = photoStart(spec, j, leadIn)
    // The push follows the ARRIVING photo's landing, so a photo with its own
    // entrance pushes back on its own clock.
    const E = entranceLength(spec, j)
    const q = clamp01((t - (tj + DEPTH.delay * E)) / DEPTH.span)
    p += q * q * (3 - 2 * q)                   // smoothstep
  }
  return Math.min(DEPTH.max, p)
}

/** Virtual camera over the composed collage at segment time t: zoom factor
 *  z (1 = whole frame) and the window centre (cx / cy in % of the frame).
 *  'pan' drifts across a slightly zoomed frame; the zoom family centres on
 *  the LAST photo's anchor (the top of the pile) and the window is clamped
 *  so it always stays inside the frame — the FFmpeg zoompan chain
 *  (camera_filter in backend/app/collage.py) and the CSS transform are two
 *  views of the same numbers. */
export interface CameraState { z: number; cx: number; cy: number }

export function cameraState (spec: CollageSpec, t: number, leadIn = 0, aspect = 16 / 9, ratios?: ArrayLike<number | undefined>): CameraState {
  const mode = (['pan', 'zoom', 'telescope', 'droste'] as readonly CollageCamera[]).includes(spec.camera as CollageCamera) ? spec.camera as CollageCamera : 'none'
  if (mode === 'none') return { z: 1, cx: 50, cy: 50 }
  const D = Math.max(0.2, collageDuration(spec))
  const raw = clamp01((t - leadIn) / D)
  // Smoothstep the progress so the virtual camera eases in and out — the
  // FFmpeg chain drives zoompan (over a supersampled scene, so it moves on
  // a sub-pixel grid) with this same curve, so preview and MP4 stay in step.
  const p = raw * raw * (3 - 2 * raw)
  if (mode === 'pan') return { z: 1.09, cx: 54 - 8 * p, cy: 50 }
  const pls = placements(spec, aspect, ratios)
  const a = pls.length ? pls[pls.length - 1] : { cx: 50, cy: 50, w: 30, rot: 0 }
  let z = 1
  if (mode === 'zoom') z = 1 + 0.35 * p
  else if (mode === 'telescope') z = 1 + 0.9 * p
  else z = 1 + 1.1 * Math.pow(p, 1.4)
  const half = 50 / z
  return {
    z,
    cx: Math.min(100 - half, Math.max(half, a.cx)),
    cy: Math.min(100 - half, Math.max(half, a.cy)),
  }
}

/** Depth push-back tuning — mirrored as DEPTH in backend/app/collage.py. */
export const DEPTH = { scale: 0.06, dim: 0.11, max: 4, delay: 0.4, span: 0.35 }

/** Map music-track beat times (file-local seconds) into a slide's own hold
 *  clock (0 = the hold starts). The track's kept region [trimStart, trimEnd)
 *  plays at trackStartTimeline on the timeline; the slide's hold starts at
 *  holdStartTimeline. Pure data mapping — the editor runs it and stores the
 *  result as the spec's `beats`, which both engines then use verbatim. */
export function slideLocalBeats (beats: number[], trackStartTimeline: number, trimStart: number, trimEnd: number, holdStartTimeline: number): number[] {
  const out: number[] = []
  for (const b of beats) {
    if (!Number.isFinite(b)) continue
    if (b < trimStart) continue
    if (trimEnd > 0 && b >= trimEnd) continue
    const local = trackStartTimeline + (b - trimStart) - holdStartTimeline
    if (local < 0 || local > 600) continue
    out.push(Math.round(local * 1000) / 1000)
  }
  return out.sort((a, b) => a - b)
}

/** Rotation pivot: swinging photos hang from a pin at the mat's top edge. */
export function pinAnchor (spec: CollageSpec, i?: number): boolean {
  return (i === undefined ? spec.animation : photoAnim(spec, i)) === 'swing'
}

/** The "while" lane: one photo's own motion, added on top of its entrance,
 *  Ken Burns and the collage-wide sway. Everything here is additive and eases
 *  in from the resting pose over MOTION_RAMP, so switching a motion on for one
 *  photo cannot disturb the others. These numbers are the spec both engines
 *  implement: the preview applies them as CSS transforms, the render turns
 *  them into FFmpeg overlay/rotate expressions (motion_terms() in
 *  backend/app/collage.py) — which is why every motion has to be a closed-form
 *  function of t. Position and rotation can be evaluated per frame; scale
 *  cannot, so the scaling motions live in COLLAGE_SCALE_MOTIONS. */
export function addMotion (spec: CollageSpec, i: number, t: number, st: PhotoState, t0?: number, ent?: number, leadIn = 0): PhotoState {
  const id = photoMotion(spec, i).id
  if (id === 'none') return st
  const M = MOTION[id]
  // A motion whose end state the user picked (move, turn) takes its strength
  // from that target, not from the slider.
  const a = COLLAGE_TARGET_MOTIONS.includes(id) ? 1 : photoMotion(spec, i).amount
  const start = t0 === undefined ? photoStart(spec, i, leadIn) : t0
  const e0 = ent === undefined ? entranceLength(spec, i) : ent
  const u = Math.max(0, t - (start + e0))
  const g = clamp01(u / MOTION_RAMP)
  const dur = photoMotionDuration(spec, i)
  const span = dur > 0 ? dur : Math.max(0.8, collageDuration(spec) * 0.7)
  // A motion with a duration of its own stops being interesting when that time
  // is up. One-shot motions hold the end state they travelled to; looping ones
  // settle back to rest over the last part of their window, because freezing
  // mid-bob (or mid-orbit, off-centre) looks broken.
  const settle = dur > 0 && !COLLAGE_ONESHOT_MOTIONS.includes(id) ? Math.min(0.4, dur * 0.3) : 0
  const w = settle > 0 ? 1 - clamp01((u - (dur - settle)) / settle) : 1
  const seed = Math.trunc(Number(spec.seed)) || 1
  const TAU = Math.PI * 2
  const r1 = hash01(seed, i, 81)
  const r2 = hash01(seed, i, 83)
  const r3 = hash01(seed, i, 85)
  const out: PhotoState = { ...st }
  if (id === 'drift') {
    // One-way pan that ramps in across the hold; the seeded direction keeps a
    // grid of photos from sliding as one block.
    const e = clamp01(u / span)
    out.dx += (r1 - 0.5) * 2 * M.dx * a * e * w
    out.dy += (r2 - 0.5) * 2 * M.dy * a * e * w
  } else if (id === 'shake') {
    // A jolt as it lands, dying away — attention without fidgeting.
    const e = Math.exp(-M.decay * u) * g
    out.dx += M.dx * a * Math.sin(u * M.speed + r1 * TAU) * e * w
    out.dy += M.dy * a * Math.sin(u * M.speed * 0.91 + r2 * TAU) * e * w
    out.rot += M.rot * a * Math.sin(u * M.speed * 0.85 + r3 * TAU) * e * w
  } else if (id === 'sway') {
    // The collage-wide pendulum, but for one photo at its own strength.
    // Absolute clock, so photos that share it stay in step (i * 0.9 = phase).
    out.rot += M.rot * a * Math.sin(t * M.speed + i * 0.9) * g * w
  } else if (id === 'orbit') {
    // A slow ellipse around the resting spot.
    const wo = u * M.speed + r3 * TAU
    out.dx += M.dx * a * Math.cos(wo) * g * w
    out.dy += M.dy * a * Math.sin(wo) * g * w
  } else if (id === 'breathe') {
    // Ken Burns' zoom for one photo: a slow ramp across the hold. A render can
    // only hold discrete sizes, so this one rides the size ladder.
    out.scale *= 1 + M.scale * a * clamp01(u / span)
  } else if (id === 'pulse') {
    // A rhythmic zoom around the resting size, eased in like the rest.
    out.scale *= 1 + M.scale * a * Math.sin(u * M.speed + r2 * TAU) * g * w
  } else if (id === 'beat') {
    // A punch on every stored beat of the soundtrack: each one swells the
    // photo and lets it fall back. Beat times live in the hold clock (0 = the
    // hold starts), so the photo's own lead-in is taken back off t.
    // Only beats that have already sounded count — a beat still ahead would
    // otherwise swell the photo from the moment it lands — and the punch eases
    // in with the rest of the motion so landing mid-beat cannot pop.
    let punch = 0
    for (const b of beatPunches(spec, start + e0 - leadIn, collageDuration(spec))) {
      const since = t - leadIn - b
      if (since >= 0) punch += Math.exp(-M.decay * since)
    }
    out.scale *= 1 + M.scale * a * punch * g * w
  } else if (id === 'move') {
    // Travels to the end position the user picked and holds it there. Eased,
    // because a linear slide across the frame looks mechanical.
    const e = smoothstep(clamp01(u / span))
    out.dx += photoMove(spec, i).x * e
    out.dy += photoMove(spec, i).y * e
  } else if (id === 'turn') {
    // Turns to the end angle the user picked, from the photo's resting tilt.
    out.rot += photoTurnTo(spec, i) * smoothstep(clamp01(u / span))
  } else if (id === 'zoom') {
    // Grows to the size the user picked and holds it: the authored half of a pan-and-zoom,
    // whose other half is the fix point. `breathe` is this lane with a machine-chosen
    // amplitude; the render rides it on the size ladder, as every scaling motion must.
    out.scale *= 1 + (photoZoomTo(spec, i) - 1) * smoothstep(clamp01(u / span))
  } else if (id === 'spin') {
    // Continuous rotation: it turns for `span` seconds and keeps the angle it
    // reached, which is what "spin for three seconds" means. M.rot is degrees
    // per second here, not an amplitude.
    out.rot += M.rot * a * Math.min(u, span) * g
  } else {
    // float: a bob with a little lean, three unrelated slow frequencies.
    out.dx += M.dx * a * Math.sin(u * M.speed * 0.64 + r1 * TAU) * g * w
    out.dy += M.dy * a * Math.sin(u * M.speed + r3 * TAU) * g * w
    out.rot += M.rot * a * Math.sin(u * M.speed * 0.73 + r2 * TAU) * g * w
  }
  return out
}

/** The beats a 'beat' motion punches on: the stored beat times inside this
 *  photo's own window (from its landing to the end of the slide), thinned to
 *  BEAT_PUNCH_MAX by taking every k-th one so a long, fast track cannot blow
 *  up the expression a render has to carry. Both engines thin identically. */
export function beatPunches (spec: CollageSpec, from: number, to: number): number[] {
  const beats = (Array.isArray(spec.beats) ? spec.beats : []).filter(b => Number.isFinite(b) && b >= from && b <= to)
  if (beats.length <= BEAT_PUNCH_MAX) return beats
  const step = Math.ceil(beats.length / BEAT_PUNCH_MAX)
  return beats.filter((_, k) => k % step === 0)
}

/** The animated look of photo i, sanitised ('none' when it has no own one). */
export function photoLookAnim (spec: CollageSpec, i: number): CollageLookAnim {
  const own = spec.photos?.[i]?.lookAnim as CollageLookAnim | undefined
  return own && COLLAGE_LOOK_ANIMS.includes(own) ? own : 'none'
}

/** How the animated look tints photo i at time t: a saturation multiplier and
 *  a brightness multiplier, 1 = untouched. The preview applies them as CSS
 *  saturate() / brightness() on the mat; the render drives saturation with a
 *  per-frame `hue=s='…'` expression (hue evaluates its expressions every
 *  frame, eq evaluates them once at init — measured on the render binary) and
 *  brightness with a sendcmd ladder into a second eq, the same machinery the
 *  depth dim uses. Each look moves only ONE of the two, so the two engines
 *  cannot disagree about how they compose. */
export function photoLookState (spec: CollageSpec, i: number, t: number, leadIn = 0): { sat: number; bright: number; inv: number; hue: number } {
  // A look *entrance* tints from its own row, and composes with whatever the
  // photo is doing in between: saturation and brightness multiply, hue adds, and
  // the invert is on while either lane wants it. Multiplying and adding is what
  // lets the render put both lanes into one `hue=s=…:H=…` expression instead of
  // a second filter that would apply in a different order than the preview's.
  const ent = entranceLength(spec, i)
  const le = resolveAnim(photoAnim(spec, i))
  const out = lookChannels(spec, i, t, leadIn)
  if (isCollageLookEntrance(le)) {
    const row = COLLAGE_LOOK_ENTRANCE[le]
    const q = clamp01((t - photoStart(spec, i, leadIn)) / (ent || 0.001))
    out.sat *= geomCurve(row.sat, q, 1)
    out.bright *= geomCurve(row.bright, q, 1)
    out.hue += geomCurve(row.hue, q, 0)
    if (row.inv) out.inv = Math.max(out.inv, q < 1 ? 1 : 0)
    return out
  }
  return out
}

function lookChannels (spec: CollageSpec, i: number, t: number, leadIn: number): { sat: number; bright: number; inv: number; hue: number } {
  const id = photoLookAnim(spec, i)
  if (id === 'none') return { sat: 1, bright: 1, inv: 0, hue: 0 }
  const L = LOOK_ANIM[id]
  const t0 = photoStart(spec, i, leadIn)
  const ent = entranceLength(spec, i)
  const land = t0 + ent
  const plain = { sat: 1, bright: 1, inv: 0, hue: 0 }
  if (id === 'toBw') {
    // colour drains away across the hold, at Ken Burns' pace
    return { ...plain, sat: 1 - L.sat * clamp01((t - land) / Math.max(0.8, collageDuration(spec) * 0.7)) }
  }
  if (id === 'toColor') {
    // it arrives in black & white and blooms into colour during the entrance
    return { ...plain, sat: clamp01((t - t0) / Math.max(0.45, ent)) }
  }
  if (id === 'invert') {
    // It arrives as a negative and flips to its real colours once it has
    // landed. The flip is a hard cut because FFmpeg's `negate` is on or off —
    // there is no per-frame amount — and a photo with no entrance of its own
    // still gets INVERT_MIN seconds of negative to develop out of.
    return { ...plain, inv: t < t0 + Math.max(ent, INVERT_MIN) ? 1 : 0 }
  }
  if (id === 'hueFlip') {
    // The colour wheel turns half way round across the slide, so the photo
    // ends in its opposite colours. `hue=H='…'` re-evaluates per frame.
    return { ...plain, hue: L.hue * clamp01((t - t0) / Math.max(0.8, collageDuration(spec) * 0.7)) }
  }
  // flicker: an old-projector brightness jitter that dies out after landing
  const u = Math.max(0, t - land)
  const seed = Math.trunc(Number(spec.seed)) || 1
  const TAU = Math.PI * 2
  const r1 = hash01(seed, i, 87)
  const r2 = hash01(seed, i, 89)
  const env = Math.exp(-L.decay * u)
  const jitter = 0.6 * Math.sin(u * L.speed + r1 * TAU) + 0.4 * Math.sin(u * L.speed * 0.578 + r2 * TAU)
  return { ...plain, bright: 1 + L.bright * env * jitter }
}

/** The CSS filter the preview puts on a mat: the depth dim first, then the
 *  photo's animated look — and in the order the render's own filters sit in the
 *  chain (eq for the dim, one hue for the colour wheel and the saturation, a
 *  second eq for the brightness, negate for the flip), so a drained, turned or
 *  flickering photo looks the same on screen and in the MP4. CSS applies filters
 *  left to right, which is the same order FFmpeg applies its chain.
 *
 *  The thresholds are the ones the render uses to decide whether a filter is
 *  worth emitting at all, so both sides stay quiet about a photo that is not
 *  being touched. */
export function matFilterCss (dim: number, look: { sat: number; bright: number; inv: number; hue: number }): string {
  const parts: string[] = []
  if (dim > 0.004) parts.push(`brightness(${(1 - dim).toFixed(3)})`)
  if (Math.abs(look.hue) > 0.2) parts.push(`hue-rotate(${look.hue.toFixed(2)}deg)`)
  if (Math.abs(look.sat - 1) > 0.002) parts.push(`saturate(${look.sat.toFixed(3)})`)
  if (Math.abs(look.bright - 1) > 0.002) parts.push(`brightness(${look.bright.toFixed(3)})`)
  if (look.inv > 0.5) parts.push('invert(1)')
  return parts.join(' ')
}

/** The entrance a photo actually performs: its own override when it has one,
 *  the collage's animation otherwise. */
/** The entrance photo i plays — the name as stored, which may be a bridged
 *  transition. `resolveAnim` turns it into the animation that runs. */
export function photoAnim (spec: CollageSpec, i: number): CollageAnimation {
  const own = spec.photos?.[i]?.anim as CollageAnimation | undefined
  return own && COLLAGE_ANIM_IDS_ALL.includes(own) ? own : (spec.animation ?? 'drop')
}

/** How long photo i's motion plays, in seconds from its landing; 0 means
 *  "the rest of the slide", which is what every existing project does. */
export function photoMotionDuration (spec: CollageSpec, i: number): number {
  const v = num(spec.photos?.[i]?.motionDuration)
  if (v === undefined || v <= 0) return 0
  return Math.max(MOTION_DURATION_MIN, Math.min(MOTION_DURATION_MAX, v))
}

/** Where photo i's `move` motion travels to, in % of the frame from its
 *  resting spot (the units photoState's dx / dy use). */
export function photoMove (spec: CollageSpec, i: number): { x: number; y: number } {
  const photo = spec.photos?.[i]
  const x = num(photo?.moveX) ?? 0
  const y = num(photo?.moveY) ?? 0
  return {
    x: Math.max(-MOVE_RANGE, Math.min(MOVE_RANGE, x)),
    y: Math.max(-MOVE_RANGE, Math.min(MOVE_RANGE, y)),
  }
}

/** The angle photo i's `turn` motion rotates to, in degrees clockwise from its
 *  resting tilt. */
export function photoTurnTo (spec: CollageSpec, i: number): number {
  const v = num(spec.photos?.[i]?.turnTo) ?? 0
  return Math.max(-TURN_RANGE, Math.min(TURN_RANGE, v))
}

/** Degrees of sprite-canvas headroom photo i's motion needs — the turn a
 *  motion reaches at full amplitude, or for `turn` the photo's own target. */
/** The photo's authored finish state, or undefined when nobody wrote one (twin of
 *  `photo_end()`). Fields the person left alone are simply absent, so a caller reads them as
 *  zeroes rather than having to know which of the four were typed in. */
export function photoEnd (spec: CollageSpec, i: number): { dx?: number; dy?: number; zoom?: number; rot?: number } | undefined {
  const photo = spec.photos?.[i] as unknown as Record<string, unknown> | undefined
  if (!photo) return undefined
  const out: Record<string, number> = {}
  for (const [key, name, lo, hi, blank] of END_FIELDS) {
    const raw = photo[key]
    const v = typeof raw === 'number' && Number.isFinite(raw) ? raw : null
    if (v === null || v === blank) continue
    out[name] = Math.max(lo, Math.min(hi, v))
  }
  return Object.keys(out).length ? out : undefined
}

/** The scale a `zoom` motion ends at (twin of `photo_zoom_to()`). */
export function photoZoomTo (spec: CollageSpec, i: number): number {
  const raw = photoField(spec, i, 'zoomTo')
  const v = typeof raw === 'number' && Number.isFinite(raw) ? raw : null
  if (v === null) return 1
  return Math.max(ZOOM_RANGE_MIN, Math.min(ZOOM_RANGE_MAX, v))
}

/** The point of the mat that does not move while the photo scales, in percent (twin of `photo_focus()`). */
export function photoFocus (spec: CollageSpec, i: number): [number, number] {
  const read = (key: 'fx' | 'fy'): number => {
    const raw = photoField(spec, i, key)
    const v = typeof raw === 'number' && Number.isFinite(raw) ? raw : null
    return v === null ? FOCUS_DEFAULT : Math.max(0, Math.min(100, v))
  }
  return [read('fx'), read('fy')]
}

/** Did anyone aim this photo? The shift is skipped at the centre, which is what keeps an
 *  untouched project emitting exactly the expressions it always did. */
export function hasFocus (spec: CollageSpec, i: number): boolean {
  const [fx, fy] = photoFocus(spec, i)
  return fx !== FOCUS_DEFAULT || fy !== FOCUS_DEFAULT
}

/** The offset that pins the fix point, in percent of the frame (twin of `focus_shift()`).
 *
 *  Scaling a box by S about its centre moves a point at local offset d to S·d, so holding
 *  that point still means bringing the box back by (1 − S)·d. It runs once, after every
 *  scale in the chain has spoken — the entrance's, the depth push, Ken Burns, the motion's —
 *  so the anchor is one point for the whole life of the photo rather than one per lane.
 *  The box is what moves, so a mirror does not enter this: on a flopped photo the anchor is
 *  read on the unmirrored mat, which is what the marker on the stage shows.
 */
export function focusShift (spec: CollageSpec, i: number, st: { dx: number; dy: number; scale: number; scaleX: number },
                           aspect: number, ratios?: ArrayLike<number | undefined>): [number, number] {
  if (!hasFocus(spec, i)) return [0, 0]
  const pl = placements(spec, aspect, ratios)[i]
  const [fx, fy] = photoFocus(spec, i)
  const h = photoMatHeight(spec, i, pl.w, aspect, ratios)
  const sw = st.scale * Math.abs(st.scaleX)
  return [(fx - FOCUS_DEFAULT) / 100 * pl.w * (1 - sw), (fy - FOCUS_DEFAULT) / 100 * h * (1 - st.scale)]
}

export function motionSpin (spec: CollageSpec, i: number): number {
  const { id, amount } = photoMotion(spec, i)
  if (id === 'none') return 0
  if (id === 'turn') return Math.min(Math.abs(photoTurnTo(spec, i)), MOTION_SPIN.turn)
  return MOTION_SPIN[id] * amount
}

/** The motion a photo keeps doing while it is on screen, and how strongly. */
export interface PhotoMotion { id: CollageMotion; amount: number }
export function photoMotion (spec: CollageSpec, i: number): PhotoMotion {
  const own = spec.photos?.[i]?.motion as CollageMotion | undefined
  const id = own && COLLAGE_MOTIONS.includes(own) ? own : 'none'
  const v = Number(spec.photos?.[i]?.motionAmount)
  const amount = Number.isFinite(v) && v > 0 ? Math.max(MOTION_AMOUNT_MIN, Math.min(MOTION_AMOUNT_MAX, v)) : 1
  return { id, amount }
}

/** Normalise a stored collage spec: unknown layouts/anims fall back, the
 *  photo list is capped and deduplicated by path, the seed defaults, the
 *  timing/background fields are sanitised. */
/** Strict number: booleans and blank strings are "not set" (the Python twin
 *  reads them the same way), anything numeric-looking is parsed. */
function num (v: unknown): number | undefined {
  if (v === undefined || v === null || typeof v === 'boolean') return undefined
  if (typeof v === 'string' && v.trim() === '') return undefined
  const n = Number(v)
  return Number.isFinite(n) ? n : undefined
}

function frameFields (raw: unknown): CollageFrame | undefined {
  if (!raw || typeof raw !== 'object') return undefined
  const f = raw as CollageFrame
  if (!f.shape && f.width === undefined && !f.color && f.radius === undefined && f.shadow === undefined) return undefined
  return photoFrame({ frame: f }, null)
}

function photoLookOf (p: Partial<CollagePhotoLook> | Record<string, unknown>): CollagePhotoLook {
  const out: CollagePhotoLook = {}
  if (typeof p.filter === 'string' && p.filter) out.filter = p.filter
  const amount = num(p.filterAmount)
  if (amount !== undefined) out.filterAmount = clamp01(amount)
  if (p.filterAdjust && typeof p.filterAdjust === 'object') out.filterAdjust = p.filterAdjust as Record<string, number>
  if (p.crop && typeof p.crop === 'object') out.crop = p.crop as CollagePhotoLook['crop']
  return out
}

/** CSS background-size / position for a collage (or text-frame) picture. */
export function bgFitStyle (fit: CollageBgFit | string | undefined): { backgroundSize: string; backgroundPosition: string; backgroundRepeat: string } {
  const f = (['fill', 'fit', 'stretch', 'tile', 'center', 'span'] as const).includes(fit as CollageBgFit) ? fit as CollageBgFit : 'fill'
  if (f === 'fit') return { backgroundSize: 'contain', backgroundPosition: 'center', backgroundRepeat: 'no-repeat' }
  if (f === 'stretch') return { backgroundSize: '100% 100%', backgroundPosition: 'center', backgroundRepeat: 'no-repeat' }
  if (f === 'tile') return { backgroundSize: 'auto', backgroundPosition: '0 0', backgroundRepeat: 'repeat' }
  if (f === 'center') return { backgroundSize: 'auto', backgroundPosition: 'center', backgroundRepeat: 'no-repeat' }
  if (f === 'span') return { backgroundSize: '100% auto', backgroundPosition: 'center', backgroundRepeat: 'no-repeat' }
  return { backgroundSize: 'cover', backgroundPosition: 'center', backgroundRepeat: 'no-repeat' }
}

/** A stored integer, read the same way in both engines: a bool is not a number
 *  here (JSON's `true` would otherwise arrive as 1), an empty string is not a
 *  number either, and anything else numeric is truncated. The Python validator
 *  applies the same three rules, so a field cannot be kept by one engine and
 *  dropped by the other — the divergence class that costs the most to find. */
function intField (value: unknown): number | undefined {
  if (value === undefined || value === null || typeof value === 'boolean') return undefined
  // a decimal, and only a decimal: JS's Number() also reads hex, and python's
  // float() does not, so "0x10" would be 16 here and nothing there
  if (typeof value === 'string' && !/^[-+]?\d*\.?\d+([eE][-+]?\d+)?$/.test(value.trim())) return undefined
  const n = Number(value)
  return Number.isFinite(n) ? Math.trunc(n) : undefined
}

export function normalizeCollage (raw: unknown): CollageSpec | undefined {
  if (!raw || typeof raw !== 'object') return undefined
  const c = raw as Partial<CollageSpec>
  const photos: CollagePhoto[] = []
  const seen = new Set<string>()
  for (const p of Array.isArray(c.photos) ? c.photos : []) {
    if (!p || typeof p.path !== 'string' || !p.path) continue
    if (seen.has(p.path)) continue
    seen.add(p.path)
    const delay = num(p.delay)
    const at = num(p.at)
    const rawUntil = num(p.until)
    // A stop that is not after its start is not a stop, and both are kept to the
    // millisecond so a saved project and the preview never round separately.
    const until = rawUntil !== undefined && !(at !== undefined && rawUntil <= at) ? rawUntil : undefined
    // The two inner boundaries, validated against the outer ones they live between: an
    // arrival that finishes before it starts, or a departure that begins after the photo is
    // already gone, is not a timing either engine can honour, so it is dropped and the
    // animation's own length speaks instead. Mirrors normalize_collage() in collage.py.
    const rawLand = num(p.land)
    const land = rawLand !== undefined && !(at !== undefined && rawLand <= at) ? rawLand : undefined
    const rawLeave = num(p.leave)
    const leave = rawLeave !== undefined && !(until !== undefined && rawLeave >= until) ? rawLeave : undefined
    const size = num(p.size)
    const cx = num(p.cx)
    const cy = num(p.cy)
    const rot = num(p.rot)
    const w = num(p.w)
    const slot = num(p.slot)
    const look = photoLookOf(p)
    photos.push({
      path: p.path,
      name: typeof p.name === 'string' ? p.name : undefined,
      delay: delay !== undefined ? Math.max(0, Math.min(30, delay)) : undefined,
      at: at !== undefined ? Math.round(Math.max(0, Math.min(600, at)) * 1000) / 1000 : undefined,
      land: land !== undefined ? Math.round(Math.max(0, Math.min(600, land)) * 1000) / 1000 : undefined,
      leave: leave !== undefined ? Math.round(Math.max(0, Math.min(600, leave)) * 1000) / 1000 : undefined,
      until: until !== undefined ? Math.round(Math.max(0, Math.min(600, until)) * 1000) / 1000 : undefined,
      size: size !== undefined ? Math.max(0.5, Math.min(3, size)) : undefined,
      cx: cx !== undefined ? Math.max(0, Math.min(100, cx)) : undefined,
      cy: cy !== undefined ? Math.max(0, Math.min(100, cy)) : undefined,
      rot: rot !== undefined ? Math.max(-180, Math.min(180, rot)) : undefined,
      w: w !== undefined && w > 0 ? Math.max(FREE_MIN_W, Math.min(FREE_MAX_W, w)) : undefined,
      slot: slot !== undefined && Number.isInteger(slot) && slot >= 0 ? Math.min(MAX_COLLAGE_PHOTOS - 1, slot) : undefined,
      frame: frameFields(p.frame),
      shape: COLLAGE_SHAPES_ALL.includes(p.shape as CollageShape) ? p.shape as CollageShape : undefined,
      ...(COLLAGE_ANIM_IDS_ALL.includes(p.anim as CollageAnimation) ? { anim: p.anim as CollageAnimation } : {}),
      // "keep my entrance when the shuffle rolls the others" is editor state, but
      // it has to survive the save or the lock silently unlocks on reopen — in
      // both engines, which is why python's validator keeps the same key
      ...(p.animLock === true ? { animLock: true } : {}),
      // The per-photo extras. A default is never written, so a slide that has none of them
      // keeps exactly the fields it always had — an old project renders the same bytes.
      ...(typeof p.opacity === 'number' && Number.isFinite(p.opacity) && p.opacity < OPACITY_MAX
        ? { opacity: Math.round(Math.max(OPACITY_MIN, Math.min(OPACITY_MAX, p.opacity)) * 1000) / 1000 } : {}),
      ...(p.flipH === true ? { flipH: true } : {}),
      ...(p.flipV === true ? { flipV: true } : {}),
      ...(p.hidden === true ? { hidden: true } : {}),
      ...(p.locked === true ? { locked: true } : {}),
      // The arrival's clock. A curve nobody chose and two delays nobody typed are not
      // written at all, so an untouched slide normalises to the fields it always had.
      ...(cleanCurve(p.curve) ? { curve: cleanCurve(p.curve) } : {}),
      ...(secondsOf(p.moveIn) > 0 ? { moveIn: Math.round(secondsOf(p.moveIn) * 1000) / 1000 } : {}),
      ...(num(p.endX) !== undefined && p.endX !== 0 ? { endX: Math.max(-END_RANGE, Math.min(END_RANGE, num(p.endX)!)) } : {}),
      ...(num(p.endY) !== undefined && p.endY !== 0 ? { endY: Math.max(-END_RANGE, Math.min(END_RANGE, num(p.endY)!)) } : {}),
      ...(num(p.endZoom) !== undefined && p.endZoom !== 1 && p.endZoom !== 0 ? { endZoom: Math.max(END_ZOOM_MIN, Math.min(END_ZOOM_MAX, num(p.endZoom)!)) } : {}),
      ...(num(p.endRotate) !== undefined && p.endRotate !== 0 ? { endRotate: Math.max(-END_ROT_MAX, Math.min(END_ROT_MAX, num(p.endRotate)!)) } : {}),
      ...(typeof p.zoomTo === 'number' && Number.isFinite(p.zoomTo) && p.zoomTo !== 1 && p.zoomTo !== 0
        ? { zoomTo: Math.round(Math.max(ZOOM_RANGE_MIN, Math.min(ZOOM_RANGE_MAX, p.zoomTo)) * 1000) / 1000 } : {}),
      ...(typeof p.fx === 'number' && Number.isFinite(p.fx) && p.fx !== FOCUS_DEFAULT
        ? { fx: Math.round(Math.max(0, Math.min(100, p.fx)) * 10) / 10 } : {}),
      ...(typeof p.fy === 'number' && Number.isFinite(p.fy) && p.fy !== FOCUS_DEFAULT
        ? { fy: Math.round(Math.max(0, Math.min(100, p.fy)) * 10) / 10 } : {}),
      ...(secondsOf(p.moveEnd) > 0 ? { moveEnd: Math.round(secondsOf(p.moveEnd) * 1000) / 1000 } : {}),
      // A photo's own answer to the three pile-wide effects. Explicit either way, so an
      // `undefined` here means "inherit" and must stay unwritten.
      ...(typeof p.depth === 'boolean' ? { depth: p.depth } : {}),
      ...(typeof p.kenBurns === 'boolean' ? { kenBurns: p.kenBurns } : {}),
      ...(typeof p.sway === 'boolean' ? { sway: p.sway } : {}),
      ...(cleanCaption(p.caption) ? { caption: cleanCaption(p.caption) as CollageCaption } : {}),
      ...(isExitChoice(p.exit) ? { exit: p.exit as CollageExitChoice } : {}),
      ...(p.animDir === 1 ? { animDir: 1 as const } : p.animDir === 0 ? { animDir: 0 as const } : {}),
      ...(Number.isFinite(Number(p.animSpeed)) && Number(p.animSpeed) > 0
        ? { animSpeed: Math.max(ENTRANCE_SPEED_MIN, Math.min(ENTRANCE_SPEED_MAX, Number(p.animSpeed))) } : {}),
      ...(COLLAGE_MOTIONS.includes(p.motion as CollageMotion) ? { motion: p.motion as CollageMotion } : {}),
      ...(num(p.motionAmount) !== undefined && num(p.motionAmount)! > 0 ? { motionAmount: Math.max(MOTION_AMOUNT_MIN, Math.min(MOTION_AMOUNT_MAX, num(p.motionAmount)!)) } : {}),
      ...(COLLAGE_LOOK_ANIMS.includes(p.lookAnim as CollageLookAnim) ? { lookAnim: p.lookAnim as CollageLookAnim } : {}),
      ...(num(p.motionDuration) !== undefined && num(p.motionDuration)! > 0 ? { motionDuration: Math.max(MOTION_DURATION_MIN, Math.min(MOTION_DURATION_MAX, num(p.motionDuration)!)) } : {}),
      ...(num(p.moveX) !== undefined && num(p.moveX) !== 0 ? { moveX: Math.max(-MOVE_RANGE, Math.min(MOVE_RANGE, num(p.moveX)!)) } : {}),
      ...(num(p.moveY) !== undefined && num(p.moveY) !== 0 ? { moveY: Math.max(-MOVE_RANGE, Math.min(MOVE_RANGE, num(p.moveY)!)) } : {}),
      ...(num(p.turnTo) !== undefined && num(p.turnTo) !== 0 ? { turnTo: Math.max(-TURN_RANGE, Math.min(TURN_RANGE, num(p.turnTo)!)) } : {}),
      ...look,
    })
    if (photos.length >= MAX_COLLAGE_PHOTOS) break
  }
  if (!photos.length) return undefined
  const hold = num(c.hold)
  const blur = num(c.backgroundBlur)
  // Beat list: finite numbers, clamped, rounded to ms, ascending, de-duped.
  const rawBeats = Array.isArray(c.beats) ? c.beats : []
  const beatsIn: number[] = []
  for (const b of rawBeats) {
    const v = num(b)
    if (v === undefined) continue
    beatsIn.push(Math.round(Math.max(0, Math.min(600, v)) * 1000) / 1000)
  }
  beatsIn.sort((a, b) => a - b)
  const beats = beatsIn.filter((b, i) => i === 0 || b - beatsIn[i - 1] > 0.001).slice(0, 1200)
  // …and the markers the person switched off (`beatsOff`), sanitised by the same three rules and kept
  // out of the active list by the same tolerance. `backend/app/collage.py` does this identically —
  // `test_both_normalisers_round_and_validate_the_same_way` is what keeps the two honest — and the
  // engines read only `beats`, which is what lets a hidden marker stay in the project unseen.
  const offIn: number[] = []
  for (const b of Array.isArray(c.beatsOff) ? c.beatsOff : []) {
    const v = num(b)
    if (v === undefined) continue
    offIn.push(Math.round(Math.max(0, Math.min(600, v)) * 1000) / 1000)
  }
  offIn.sort((a, b) => a - b)
  const beatsOff = offIn
    .filter((b, i) => i === 0 || b - offIn[i - 1] > 0.001)
    .filter(b => !beats.some(a => Math.abs(a - b) <= 0.001))
    .slice(0, 1200)
  const rmin = num(c.randomSizeMin)
  const rmax = num(c.randomSizeMax)
  const bgLook = c.backgroundLook && typeof c.backgroundLook === 'object' ? photoLookOf(c.backgroundLook) : undefined
  // The pile's caption is a style every captioned photo inherits — `photoCaption()` below merges
  // `cleanCaptionStyle(spec.caption)`, so a normaliser that dropped it would quietly switch the
  // preview's inherited look off while the render (`normalize_collage()`'s `pile_caption`) kept it on.
  const pile = cleanCaptionStyle(c.caption)
  return {
    photos,
    ...(Object.keys(pile).length ? { caption: pile } : {}),
    layout: COLLAGE_LAYOUTS_ALL.includes(c.layout as CollageLayout) ? c.layout as CollageLayout : 'stack',
    animation: COLLAGE_ANIM_IDS_ALL.includes(c.animation as CollageAnimation)
      ? c.animation as CollageAnimation : 'drop',
    // …and any entrance id, since a departure is an arrival read backwards. One
    // predicate (`isExitChoice`) is the whole domain, here and in the render, so a
    // name the picker can offer is a name that survives a save.
    exit: isExitChoice(c.exit) && c.exit !== 'none' ? c.exit as CollageExitChoice : undefined,
    animDir: c.animDir === 1 ? 1 : undefined,
    // the same 31-bit fold python's validator applies (`& 0x7FFFFFFF`): a seed one
    // engine clamps and the other does not is a roll that replays differently
    // after a round trip through the API, which is the one thing a seed is for
    animSeed: intField(c.animSeed) === undefined ? undefined
      : (intField(c.animSeed) as number) & 0x7fffffff,
    animFamilies: Array.isArray(c.animFamilies)
      ? (c.animFamilies.filter(f => ANIM_FAMILIES.includes(f as CollageAnimFamily)) as CollageAnimFamily[])
      : undefined,
    animOneOfEach: c.animOneOfEach === true ? true : undefined,
    animSpeed: Number.isFinite(Number(c.animSpeed)) && Number(c.animSpeed) > 0
      ? Math.max(ENTRANCE_SPEED_MIN, Math.min(ENTRANCE_SPEED_MAX, Number(c.animSpeed))) : undefined,
    exitSpeed: num(c.exitSpeed) !== undefined && num(c.exitSpeed)! > 0 && num(c.exitSpeed) !== 1 ? Math.max(EXIT_SPEED_MIN, Math.min(EXIT_SPEED_MAX, num(c.exitSpeed)!)) : undefined,
    exitReverse: c.exitReverse === true ? true : undefined,
    camera: (['pan', 'zoom', 'telescope', 'droste'] as readonly CollageCamera[]).includes(c.camera as CollageCamera) ? c.camera as CollageCamera : undefined,
    shape: COLLAGE_SHAPES_ALL.includes(c.shape as CollageShape) ? c.shape as CollageShape : '4:3',
    seed: Number.isFinite(Number(c.seed)) ? Math.trunc(Number(c.seed)) : 1,
    hold: hold !== undefined ? Math.max(0, Math.min(120, hold)) : undefined,
    beatSync: c.beatSync === true ? true : undefined,
    beats: beats.length ? beats : undefined,
    beatsOff: beatsOff.length ? beatsOff : undefined,
    // Set by the studio, and the only thing that stops the automatic detector from overwriting a
    // person's markers the next time the soundtrack changes. Cleared by "Detect from the music".
    beatsAuthored: c.beatsAuthored === true ? true : undefined,
    depth: c.depth === true ? true : undefined,
    backgroundImage: typeof c.backgroundImage === 'string' && c.backgroundImage ? c.backgroundImage : undefined,
    backgroundBlur: blur !== undefined ? clamp01(blur) : undefined,
    backgroundFit: (['fill', 'fit', 'stretch', 'tile', 'center', 'span'] as const).includes(c.backgroundFit as CollageBgFit) ? c.backgroundFit as CollageBgFit : undefined,
    backgroundLook: bgLook && (bgLook.filter || bgLook.crop) ? bgLook : undefined,
    randomSize: c.randomSize === true ? true : undefined,
    randomSizeMin: rmin !== undefined ? Math.max(0.5, Math.min(1.5, rmin)) : undefined,
    randomSizeMax: rmax !== undefined ? Math.max(0.5, Math.min(1.5, rmax)) : undefined,
    template: typeof c.template === 'string' && COLLAGE_TEMPLATES.some(t => t.id === c.template) ? c.template : undefined,
    frame: frameFields(c.frame),
    gap: num(c.gap) !== undefined ? Math.max(0, Math.min(12, num(c.gap)!)) : undefined,
    kenBurns: c.kenBurns === true ? true : undefined,
    sway: c.sway === true ? true : undefined,
    stickers: c.stickers === 'tape' || c.stickers === 'pin' || c.stickers === 'mix' ? c.stickers : undefined,
  }
}
