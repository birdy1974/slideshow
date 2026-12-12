# FotoMagico 6 — what it has that we don't, and what is worth taking

Research pass over the FotoMagico 6 manual (`fotomagico.com/manual/6/en/`: guides
*Layer Animation*, *Finetuning Timing*, *Using Audio*, *Maps*, *Snippets*, *Using
Effects*, *Using Masks*, *Using Chapters*, *Working in the Stage*, *Working in the
Storyboard*, plus the reference pages for *Slide Options*, *Transition Options*,
*Image/Text/Audio/Map Options*, *Effects*, *Animation Assistant*, *Audio Marker
Assistant*, *Narration Assistant*, *Missing Files Assistant*). Compared against this
branch's actual code — `registry/transitions.json` (133 GL transitions + the native
`xfade` set), `registry/picture-filters.json` (12 primitives + grouped presets),
`registry/text-effects.json` (72 entrances/motions/exits), `backend/app/collage.py`,
`backend/app/renderer.py`, `backend/app/picture_crop.py`, and the editors in `src/`.

**No code was changed for this document.** It ends with a recommended shortlist and an
explicit do-not-do list; pick from it and that becomes the work order.

---

## 1. Framing: why most of the list is *not* a feature gap

FotoMagico is a **stage compositor with authored keyframes**: a layer has a *start
state* and a *finish state* (position, zoom, rotation, mask) and the animation is the
interpolation the author drew. Our app is a **generative cascade**: an author sets
*intent* (`size`, `timing`, `reveal`, `exit`, `animation`, `look` — on / auto / off) and
`collage_graph()` synthesises the arrangement, the ladder, the entrances, the departures
and the transition handle. That difference decides which FotoMagico ideas transfer.

Three conclusions up front:

1. **Where FotoMagico is "more controls", we are already ahead.** It ships about twenty
   transitions; we ship 133 GL ports plus native `xfade`, with per-transition parameter
   editors (`src/transitionControls.tsx` → `GLParamControls`, `EasingSelect`) and easing
   *curves on the transition itself* — FotoMagico has none of that. Its text animation is
   "fade in at start, fade out at finish"; ours is 72 named effects with per-word and
   per-character splits, karaoke sweeps, typewriter and lower-thirds. Its "Continue: At
   Audio Marker" is our `arrive: 'beat'` against `/api/media/beats`. Its automatic audio
   fades ("same as the visual transitions above them") are `soundtrack_fade_window()`.
   Nothing to do.
2. **The real gaps are *affordances*, not capabilities.** The four that matter most —
   a speed curve with delays, a pan fix-point you can see and drag, a cut at the playhead,
   and named slides — all sit on top of numbers we already store. They are cheap and they
   are the reason an editor *feels* professional.
3. **The two headline features that are genuinely missing (map slides, AI background
   removal) are the two that fit this architecture worst** — one needs a tile provider
   with a licence and network egress, the other a bundled neural model on a NAS. Section 5
   proposes honest substitutes for both.

---

## 2. The full comparison

Cost: **S** ≈ one sitting including parity tests, **M** ≈ a day across both engines,
**L** ≈ multi-day. "Ours" names the code that already exists.

### Animation

| FotoMagico | Ours today | Gap | Cost | Verdict |
| --- | --- | --- | --- | --- |
| Start/finish geometry per layer (position, zoom, rotation) | Freeform photos carry `x, y, zoom, rotate, tilt, flipH, flipV` for the *settled* state; the ladder + `motion` generate the path; per-photo `focus.at` is the authored exception | No *destination* keyframe | **M** | **Take it** — as an optional "Ends at", not a rewrite (A2) |
| **Animation Speed curve**: bezier on the animation bar, draggable points, Linear/Ease presets | Eight named curves (`settle3`, `settle2`, `smooth`, `one-smooth`, `one-back`, `bow`, `hinge`, `recip`) already drive every geometry entrance in both engines — `_geom_curve()`/`_geom_expr()` in `collage.py:1241-1300` and `EASE`/`geomValue()` in `collageCore.ts:83-117`, twin-tested by `tests/test_collage_twin.py`. The **generator** picks the curve; the person cannot | No authoring UI, no delay, no bezier | **S–M** | **Take it** (A1) — the engine exists, so this is only a picker plus two numbers |
| **Initial delay / final delay** ("the photo starts moving only after …") | Partially: `focus.at` sets *when*, `hold` sets how long, the handle sets the tail. No dead time *inside* the motion | Yes | **S** | **Take it** — fold into A1 as the curve's first and last control points |
| Curve points **snap to the transition intervals**, and the bar shades the incoming/outgoing handles so animation can be confined to the clean middle | `CollageTimingBars` draws the real windows; the V2 bar prints `→ handle 0.6 s` (added this session) | No shading, no snapping | **S** | **Take it** with A1 |
| **Fix-point indicator** in pan-and-zoom: a white circle on the stage marking the spot that never moves | `focus` is computed and honoured, but the preview shows no marker | Yes | **S** | **Take it** (A3) — it turns an invisible number into a drag |
| Animation Assistant: batch auto-animate for images / video / text; speed; zoom in/out/alternating; pan L/R/U/D/alternating; Fill vs Fit; panorama + portrait rules; credits scroll | Per-aspect "Automatic" already exists (`autoArrangement`, `autoTiming`, `autoReveal`, `autoExit`, `autoAnimation`, `autoSize`, `autoLook`, `autoFocus`), plus `Kollage`-style rolls and `CollageArrangementThumb` | The *bulk* UI over selected slides, and direction pickers | **M** | **Take later** (B6) — the engine is done, this is a dialog |
| **AI point-of-interest detection** for zoom targets (6.6) | Nothing; `focus` comes from centre-of-interest heuristics | Yes | **M–L** | **Substitute** (C2) — saliency from luminance/edge energy, no model |
| Masks: rectangle/oval, **Feather**, **Opacity**, animated independently of the layer, and **grayscale image masks** (6.4) | 15 frame shapes, `radius`, `feather` on mask reveals (`collageCore.ts:844`), mask *reveals* as entrances/exits, and `alphamerge`+`maskedmerge` machinery in `picture_crop.py` for lasso cut-outs | A mask the user can position/resize/rotate and animate, and an image as a mask | **M** | **Take later** (B4) — the FFmpeg half is already written |
| Blend modes per layer | Pile compositing is plain alpha (`blend` appears once in `collage.py`) | Yes | **S–M** | **Take it** (B3) — CSS `mix-blend-mode` makes the preview free |
| Snapping to stage edges, centres and other layers (green/yellow guides, Ctrl to disable) | Freeform drag with no guides | Yes | **M** | **Take later** (B5) |
| Copy/Paste **Geometry** and Copy/Paste **Effect** between layers | The V2 panel already *derives* "Look: picture of slide 3" from existing fields (`lookSourcePhotoId`) — the concept is in the codebase, ungeneralised | No menu, no cross-slide match for timing/transition/arrangement | **S** | **Take it** (A4) |
| Fill vs Fit stage, fill by default for panoramas; fit portrait images by height and let the viewer pan | `CollageBgFit` (`cover/contain/stretch/tile/blur`), `fit='cover'` per photo | Aspect-aware defaults | **S** | Fold into A1/B6 |

### Timing

| FotoMagico | Ours today | Gap | Cost | Verdict |
| --- | --- | --- | --- | --- |
| Lower edge = duration, upper edge = transition duration; **total show length unchanged when only a transition changes** | Exactly the cascade + the handle work just committed; `window_end`, `gone_at`, `first_arrival` | — | — | Already ours |
| **`C` cuts the slide under the playhead into two** (images, titles, video) | No split anywhere (`duplicateItems` is the nearest). `docs/karaoke-timing-editor.md` wanted it for karaoke | Yes | **S** plain slides, **M** collages (windows must be re-based, `leave` preserved) | **Take it** (A5) |
| Three audio tracks (Music / Ambience / Narration) with per-track volume, **ducking** (percentage), fade in/out defaults tied to the transition above, waveform in the timeline, trim, mute original movie sound | `soundtrack.tracks[]` with volume, kept range, fade windows, and real ducking envelopes around movies with original sound (`renderer.py:3090-3183` — the code even documents a ducking leak it fixed) | Only one music bed conceptually; no manual duck amount, no per-track ambience lane | **M** | **Take later** (B7) — worth a *user-settable* duck depth now |
| **Audio Marker Assistant**: waveform, automatic **BPM + offset** analysis, manual tap (M), marker active/inactive, ⌥-drag offset, ⌘-drag equidistant, every 2/4 bars, then all slides switch to "At Audio Marker" | `/api/media/beats` + `renderer.detect_beats` + the `beat-sync` switch group + `arrive: 'beat'` | No editor for the markers, no offset/bar-multiple, no "apply to all slides above" | **M** | **Take later** (B8) — the analysis exists, the studio does not |
| **Continue: Interactive (→)** — hold the picture until a key or click while audio plays; storyboard shows time / "→" / "♫" | No equivalent; an export is a fixed MP4 | Yes, in the **browser player** only | **S** | **Take later** (D3), low priority |
| Slide **name** + storyboard **annotation** + "Show Visual Order" to judge duration without watching | Slides are unnamed in the data model (`CollageSlideStage: slide ${slide + 1}`) | Yes | **S** | **Take with** A6 |

### Text and effects

| FotoMagico | Ours today | Gap | Cost | Verdict |
| --- | --- | --- | --- | --- |
| Effects are a **stack** per layer *and* per slide, non-destructive, parameterised, exclusive groups (Blur/Comic/Watercolour/Etching/Woodcut; Film/Video) | One **preset + adjust sliders** per item (`usePictureLook`, `resolveLook`, `picture_look()`), 12 primitives, CSS↔FFmpeg parity | Not composable: B&W **and** grain **and** vignette in a chosen order is one preset today | **M** | **Take later** (B1) |
| Colour correction, B&W, Sepia, Vignette, Blur, Pixelate | `brightness, contrast, saturation, grayscale, sepia, hueRotate, warmth, vignette, softness, sharpen, pixelate, invert` | Parity, plus we have warmth/sharpen/invert it lacks | — | Done |
| **Film** (grain, scratches, blotches, jitter, flicker — animated over time) and **Video** (interlace) | `noise` is used in the renderer; no animated grain/jitter/scanline preset | Yes | **M** | **Take it** (B2) — the family-archive money shot |
| Comic, Watercolour, Etching, Woodcut | Nothing | Yes | **M–L** | **Skip** for now (D4): FFmpeg approximations of these look bad, and bad beats absent |
| Lens distortion correction | Nothing | Yes | **S** | **Skip** (niche; `lenscorrection` is available if anyone ever asks) |
| **Background Removal AI** | Nothing | Yes | **L** | **Skip** (C3) — needs an ONNX model on the NAS |
| Text options: **background/border/shadow** per text layer; character vs word animation; per-line start/finish delays; **scrolling** credits and "stock ticker" | 72 effects incl. `lower-third`, `typewriter`, `word-by-word`, `split-*`, `karaoke-sweep`; ASS/Karaoke rendering with borders and shadows | Vertical scroll (credits) and horizontal ticker | **S–M** | **Take it** (A7) — two motion primitives, huge in practice |
| Per-photo caption with its own font | Shipped this session (`clean_caption`, `caption_fontfile()`, FontPicker) | — | — | Done |
| Masks on text layers | Shape masks live on photos, not text | Yes | **M** | Defer |

### Whole slide types

| FotoMagico | Ours today | Gap | Cost | Verdict |
| --- | --- | --- | --- | --- |
| **Map & travel-route slides**: Map Assistant (region search, click-to-place route, ⌃-click waypoints, style, line width, animated route), map options (zoom, angle, rotation animation, scale bar, attribution), "map covers whole show", 100s of animated routes | Nothing (no tile source, no route model) | Everything | **XL** | **Substitute** (C1) — route-on-the-user's-own-map from EXIF GPS |
| Chapters: flag a slide, menu navigation in exported shows | Nothing | Yes | **S–M** | **Take it** (A6) — MP4 chapter atoms + player ticks |
| Snippets: prebuilt *groups* of slides with transitions/animations, inserted after the selected slide; plus music packs | `COLLAGE_LAYOUTS`, look presets, theme/preset chips — all single-slide | Multi-slide templates | **M** | **Take later** (B9) |
| Printing, iPhoto books, AVCHD, multiple video sizes | Out of scope for a browser + FFmpeg app | — | — | **Skip** |
| Standalone Player export, Boinx Connect, iPad transfer, downloads | Web player + MP4 + `/output` download | — | — | **Skip** (D5) |
| Missing Files Assistant: locates renamed/moved media by *same name, same size* in other folders | Paths are validated at submit and raise a 422 (`main.py:101-138`); no pre-flight, no relink | Yes | **S–M** | **Take it** (A8) — on a NAS, volumes move |

---

## 3. Recommended shortlist — Tier A

Each one is small, sits on machinery that already exists, and closes a gap the manual
treats as core. In the order I would do them.

**A1 — Per-photo motion shaping: name the curve, add the delays.**
This is the cheapest high-end feature on the list, because **the curve engine already
exists and is already twin-tested**: `_geom_curve()`/`_geom_expr()` know eight shapes
(`settle3`, `settle2`, `smooth`, `one-smooth`, `one-back`, `bow`, `hinge`, `recip`) and
`src/collageCore.ts` has the same table, `tests/test_collage_twin.py` holding Python and
TypeScript to the same numbers. Today the *generator* chooses the curve per entrance kind;
nobody can ask for one. So:

- a **Curve** picker on the Timing row of the V2 panel — the eight names the engine
  knows, tri-state like every other per-photo switch (`Auto` = today's behaviour), stored
  on the photo and passed to `photo_motion()`/`add_motion()` instead of the generated pick;
- two delays, `focus.move.in` and `focus.move.out`, which are the first and last control
  points of FotoMagico's curve doing the same job with numbers instead of dragging;
- and the bar treatment: shade the incoming handle, the clean middle and the outgoing
  handle on `CollageTimingBars` (the widths are already known from `window_end` and the
  handle this session added), snapping curve edits to those boundaries.

Do **not** bolt a bezier editor on in the same change. The app has two easing grammars
already — the nine named curves, and `cubic-bezier(...)` strings that reach the patched
FFmpeg's `xfade …:easing=` (`renderer.py:370`, `src/transitionCatalog.ts:50`,
`transitionEasing` in `src/App.tsx`) — and a bezier handle editor should unify them rather
than become a third. Ship the picker first; the draggable curve is a follow-up with the
same data. Everything is a function of the normalised progress that is already computed, so
there is no new time base and no new graph edge; test as `MotionCurveTest` with the usual
exact Python↔node comparison.

**A2 — "Ends at": a destination override.**
Optional per-photo `{x, y, zoom, rotate}` that replaces only the *end* of the generated
ladder path, keeping the generated start. This is the 20 % of FotoMagico's start/finish
model that costs us nothing, and it preserves the cascade's promise: leave it empty and
the machine still animates the photo for you. Preview is a transform interpolation;
render is `zoompan`/`scale`+`rotate` expressions off the same curve. Do it after A1,
because the curve is what makes it not look like a jump.

**A3 — Fix-point marker on the stage.**
Draw the point that does not move: for a pan it is the invariant point of the
start→finish transform (A2 makes it non-trivial; with only the ladder it is the photo's
`focus`), as a white ring like FotoMagico's, clickable/draggable to set `focus`. Cheap,
obvious, and the first thing a person reaches for when a Ken Burns pan "looks off".

**A4 — Match / copy, generalising the look-steal we already have.**
A "Match" row in the V2 panel: copy this photo's *look*, *geometry*, *timing* or
*effects* from any other photo in the show (`lookSourcePhotoId` is the existing
prototype of exactly this), and a slide-level "same transition as previous". These are
derived values, so there is nothing new to serialise and nothing to keep in sync.

**A5 — Split at the playhead (`C`).**
Plain slides: halve the item, copy its transition to the join with a cut. Collages:
clip every photo's window to the half, convert the *unauthored* half-seconds to authored
`until`/`leave` values so the two halves still land where the original did (the cascade
is relative to the slide start, so a naive split shifts every photo by half a duration —
this is the part that needs tests), and keep `last_photo_gone()` honest across both.

**A6 — Named slides + chapters.**
`slide.name` (shown instead of "Collage slide 4" in `CollageSlideStage`, the timeline
chip and the storyboard) and `slide.chapter: boolean`. Export: write an ffmetadata file
and mux chapter atoms (`-i meta.txt -map_metadata 1`) — one FFmpeg input, no re-encode.
The web player gets chapter ticks on the scrub bar. Long family shows are the use case,
and this is also the missing UI for the timing work: a named slide is a slide you can
find.

**A7 — Two missing text motions: scrolling credits and the ticker.**
Both are a single `y`/`x` ramp on an ASS or drawtext layer we already build, with
Fill-vs-Fit semantics for long text. FotoMagico's own description ("a single line can
scroll right to left like a stock ticker on newscasts") is the cheapest recognisable
motion there is, and it composes with the karaoke work already shipped.

**A8 — Missing-media pre-flight and relink.**
`GET /api/media/check` walking the project for `path`/`url` fields against
`settings.media_roots`, returning `{slide, photo, path, ok, candidates[]}` — candidates
matched by *name + size + mtime*, exactly FotoMagico's rule. `backend/app/diagnostics.py`
already enumerates the roots and reports per-file probe results, so this is an extension
of an existing surface rather than a new subsystem; the missing half is that it is asked
about the *system*, never about *the open project*. A badge in the footer, and a popup with
one-click relink. Today a moved volume produces a 422 minutes after the person presses
Render.

---

## 4. Worth doing after Tier A — Tier B

**B1 — Effects as a stack.** Ordered list of effects per photo and per slide, replacing
the single preset. The honest cost is not FFmpeg (chains are already built) but the
preview: grain, jitter and scanlines cannot be expressed in CSS, so either the preview
degrades to "approximately this" or those effects need a canvas/SVG path — which breaks
the parity guarantee every previous session's tests defend. Do it with the *parity
machine* in mind: pick a set of effects CSS can represent exactly, ship the stack, and
keep the model ones out until the preview can lie less.

**B2 — Film and Video looks.** Grain + jitter + flicker + scratches on stills, scanlines
for the old-video one. Parameterised `noise`, `hue`/`curves` driven by `t`, a periodic
`overlay` of a scratch texture, `tblend`. Two presets in the existing registry, so the
editor and the CSS preview both get them for free where they can.

**B3 — Blend modes per photo.** `mix-blend-mode` in the preview, `blend=all_mode=` /
pre-multiplied `overlay` in the graph. Double exposures and duotone washes without a new
concept.

**B4 — Masks as a first-class effect, including an image as a mask.** Reuse
`lasso_mask_pgm()`/`alphamerge` from `picture_crop.py`; accept a grayscale picture from
the library; animate position/zoom/rotation only (FotoMagico's own constraint).

**B5 — Stage snapping and alignment guides** in the freeform editor: stage edges and
centres (green), other photos' edges and centres (yellow), Ctrl to suppress.

**B6 — Animation Assistant as a bulk dialog over the switches we already have**
(selection → zoom direction, pan direction, speed, fill vs fit, apply; portrait/panorama
rules; and "the same rules apply to newly inserted media"). Mostly UI.

**B7 — Three audio lanes and a user-set duck depth.** The envelope math exists; what is
missing is a Music / Ambience / Narration lane model and a percentage.

**B8 ✅ — Marker studio.** Shipped on this branch: `src/BeatStudioPanel.tsx` over the rules in
`src/beatStudio.ts` (twin: `backend/app/beats.py`, fence: `backend/tests/test_beat_studio.py`). Waveform
from `/api/media/waveform`, tap-to-add, `M` tap-tempo with a stale-run reset, active/inactive markers
(`beatsOff`, which the engines never read), ⌥-drag offset of the whole set, a fill every 1/2/4 beats
from an offset, and "Apply to the slides above" as a bulk write of the same fields. What was *not*
built, deliberately: the plan's "writing `arrive: 'beat'` and re-solving the cascade" — collage
`beatSync` already snaps arrivals to `spec.beats`, so the studio edits timing the cascade consumes and
re-solving nothing. `⌘-drag equidistant` is the fill control with an offset instead (the same result,
without a second gesture to learn).

**B9 — Snippets: multi-slide templates.** A template expands into N slides inserted
after the selection. Data model first (`snippet: slides[]` in a registry), UI second.

---

## 5. Substitutes, and what to leave alone — Tier C

**C1 — Instead of map slides: a route on *their* map.** FotoMagico's Map Assistant is
its most loved feature and the worst fit here: live tiles mean a licensed provider and
network egress from a NAS that is often offline, plus attribution rules. The 70 %
version: the user supplies a background picture (a screenshot of Google Maps, a paper-map
scan, a hand-drawn route) and we place **pins from EXIF GPS**, then animate a line between
them with the same curve machinery as A1, with a scale bar the user calibrates once.
`collage.py` already opens Exif for orientation, so the tag reader is a small addition
rather than a new dependency. Offline, no licence,
and it keeps the "my holiday" story the feature actually exists for.

**C2 — Instead of AI point-of-interest: classical saliency.** For each photo, score
candidate windows (thirds grid plus a coarse sweep) by edge energy / gradient variance /
contrast, pick the best, and offer it as `autoFocus`'s smarter sibling — "Auto-focus
looks at the subject" instead of "at the centre". Pure numpy, no model, no download,
and it fixes the complaint FotoMagico's feature was added for.

**C3 — Skip background removal.** `rembg`/U²-Net is ~170 MB of weights and a runtime
dependency in a container that is deliberately light enough to run on a DS918+.

**D1 — Skip a start/finish *rewrite*.** Do not replace the cascade with authored
keyframes; the cascade is what lets a person build a 60-photo collage show without
animating anything. A2 buys the useful part.

**D2 — Skip transition-count growth.** Every named transition in FotoMagico's table has a
 counterpart here: Aperture → `gl_circleopen`, `gl_circle`, `gl_RectangleCrop`; Flash →
 `fadewhite` (a native `xfade` name on the friendly map at `renderer.py:126-130`, and a
 collage entrance with its own row at `collage.py:2652`), or `gl_fadecolor` with a white
 *Colour* parameter; Pixelate → `pixelize` (`collage.py:2670`, `target: mosaic`); Thumb
 Through → `gl_SimplePageCurl`, `gl_InvertedPageCurl`, `gl_SimpleBookCurl`; Broken TV →
 `gl_static_wipe`, `gl_StaticFade`; Shuffle → `gl_swap`, `gl_Slides`, `gl_GridFlip`; Cube
 → `gl_cube`; Twirl → `gl_Swirl`; Flip 3D → `gl_SimpleFlip`, `gl_BookFlip`; Blinds →
 `gl_windowblinds`, `gl_Bars`; Zoom → `gl_CrossZoom`, `gl_SimpleZoom`, `gl_zoomInOut`. And
`docs/more-transitions-and-text-effects-options.md` already concluded nothing is missing
from scriptituk's catalogue. Its softness/angle/direction controls are our existing
`GLParamControls`.

**D3 — Interactive "press a key" slides only in the web player** (S, low priority; it is
meaningless in an MP4 and our primary deliverable is an MP4).

**D4 — Skip Comic / Watercolour / Etching / Woodcut.** Without a GPU shader or a real
painting model, FFmpeg's `edgedetect`/`posterize` approximations look like errors rather
than styles, and a bad preset in a picker is worse than an absent one.

**D5 — Skip Standalone Player / Boinx Connect / printing / photo books / AVCHD.** They
are macOS/iOS products and printer integrations, not slideshow grammar.

---

## 6. What they do that we should copy *as a habit*

Two things in the manual are process ideas rather than features, and they explain why the
product feels finished:

- **Every documented interaction states the audio consequence.** The transition table has
  a "What happens with the sound?" line for each of the twenty types, and changing a
  transition type can change the audio mode. Our `registry/transitions.json` has a
  *group* and a *label*; it has no audio field, and `soundtrack_fade_window()` ignores
  which transition is in the handle. A `audio: 'crossfade' | 'fade-out-in'` hint per
  transition group is a ten-line registry change and it is the difference between a
  soundtrack that follows the picture and one that merely runs under it.
- **Warnings are placed *in the storyboard*, not in a dialog** (yellow triangle on the
  transition that cannot work, grey text on a slide shorter than its transition). Our
  validation is a 422 at submit time. Surfacing the same facts as chips on the timeline
  rows — we already compute the true duration there — is a much smaller change than it
  sounds, and it pairs with A5/A8.

### A3 as built — `zoom` and the fix point

Two fields per photo, both optional and both never written at their default:

| field | means | default | range |
|---|---|---|---|
| `zoomTo` | the size a `zoom` motion ends at, as a multiple of the size the photo rests at | unwritten = 1.0 | 0.4 … 2.6 |
| `fx`, `fy` | the point of the mat that stays put while the photo scales, in % of the mat | unwritten = 50 / 50 | 0 … 100 |

`zoom` is the third **destination** motion after `move` and `turn`: its amplitude is the
number on the photo, not a share of the strength slider, and it holds the size it reaches. It
joins `breathe`/`pulse`/`beat` on the size ladder, which is why it needed no new render
machinery at all — the ladder samples the twin and emits one baked still per distinct size.

The anchor is one additive term, applied **after** every scale in the chain (the entrance's,
the depth push, Ken Burns, the motion's own):

```
shift = (focus − centre) × (1 − scale) × matSize        # in % of the frame
```

which is why it composes with the other scaling lanes without a second pass, why a photo at
its resting size is not moved at all, and why the render needs only its existing `overlay=x=`:
each ladder level knows its own literal size, so each gets its own correction, and the compact
single-sprite variant gets the same term as an expression (`cw − w_expr`). The two variants
must be patched together, and both are rendered in `test_collage_focus_zoom.py`: the point
stays inside ~1.4 px of where it was as the photo grows by 55%.

### A2 as built — "Ends at"

Four optional per-photo fields, each an **offset from the generated result** rather than a
replacement of it, so a Free drag, a seeded scatter and a re-roll of the arrangement still own
the photo's resting place and the destination rides along with it:

| field | means | blank (never written) | range |
|---|---|---|---|
| `endX` / `endY` | where it ends, % of the frame from the spot the layout gave it | 0 | ±60 |
| `endZoom` | the size it ends at, as a share of its resting size | 1.0 | 0.3 … 3 |
| `endRotate` | the angle it ends at, degrees from its resting tilt | 0 | ±180 |

They are carried there by `entrance_progress()` (A1) — the same six clocks, the same two
delays — which is what stops the destination reading as a jump: the photo arrives *towards* it.
The render needs three things and no new filter: the offset as a term on the arrival's progress
expression in `overlay=x=`/`y=`, the end size on the **size ladder** (`scale` freezes its
output dimensions at init, so an unsampled end size renders as no size change at all — there is
a test whose only job is that), and the authored turn added to the **sprite canvas headroom**,
or a photo that ends on its side loses its corners.

Known limit, stated rather than hidden: the destination is a share of the *offset*, so an
arrangement that later moves the photo moves the destination with it. That is the trade for
keeping the cascade — FotoMagico's absolute stage coordinates would have meant materialising
the generated start on first edit, which is the defect this app already carries for absolute
times.

### A4 as built (this work)

Match / Copy — the pile-wide edits FotoMagico does with four stage commands, built on the
`curve`/destination fields rather than beside them.

| Decision | What it means |
| --- | --- |
| Paste, never link | `applyMatch` returns photos with fields copied and no bookkeeping. No `matchedTo`, no sync — a re-roll of the source cannot reach back into a photo someone has finished, which is the failure mode a "live" copy would give you. |
| Five groups, plus everything | `look` (colour, filter, crop) · `geometry` (size, shape, spot, tilt, frame) · `timing` (delay, window, entrance, exit, curve, in/out ramps) · `motion` (motion, its amount and length, both destinations, the fix point, the end state, the animated look) · `effects` (depth, Ken Burns, sway, opacity, caption). "Same look, different timing" is an ordinary note; "everything identical" is not. |
| A blank clears | The source's unauthored fields are *removed* from the targets — `if (source[key] === undefined) delete copy[key]` — so matching to a photo with no `endZoom` does not leave a zoom destination behind on the copy. |
| Never copied | `path`, `name`, `slot`, `hidden`, `locked`, `flipH`, `flipV`: identity, order, and the flags the editor owns. A locked target is refused, and stays in the picker's scope so the button does not read "nothing to copy". |
| The scope is separate from the copy | `matchScope(total, lead, selected, picked)` answers "from which photo, onto which photos": the photo the panel is about by default, the current multi-selection when there are two or more of them, never the source itself. It is a pure function because getting it wrong is the one mistake the feature can make that destroys work. |
| No-op writes are avoided | The button counts come from `matchDifferences`, so a press always changes something, and untouched photos keep their object identity (the popup uses that to skip rebuilds mid-burst). |
| Slide-wide half | `transitionOf(previous)` returns the five transition fields of the slide before this one — including the unauthored ones as `undefined`, so the patch clears them — and deliberately excludes `duration` and `name`. |
| One card, two popups | `CollageMatchPanel.tsx` is mounted by the shipped popup and the V2 panel. The palette is carried by the host (`.collage-match` dark, `.collage-match.cv2` light), so "copy geometry" cannot come to mean two things. |

Verification: 15 tests (`backend/tests/test_collage_match.py`), which run the real normalisers on
both sides and compare the written photo field by field — a group that names a field
`normalize_collage` drops copies nothing, and the test would say so. 17 mutants killed, covering
every group's membership, the clear semantics, the lock, the scope (single selection vs group
edit, out-of-range pick, source in its own targets) and the transition field list. The transition
cases assert against the keys of the returned patch, not against the constant that produced it.

### A5 as built (this work)

Split at the playhead — FotoMagico's `C`, halving a slide without changing the show.

| Decision | What it means |
| --- | --- |
| The halves are written, not re-derived | Every photo keeps the window it already had: `planSplit` reads `photoWindow()` for each photo and writes those boundaries back as the authored `at` / `leave` / `until` the timing bars already store. Letting each half re-derive its schedule would move every photo, because photo *i* lands after the sum of the delays before it. |
| Nothing new is stored | No new field, no render change: a split slide is an ordinary slide with its times spelled out. Both engines agree because they already had to read these three fields. |
| The cut does not fall inside an animation | A photo arriving or departing at the requested moment takes the whole animation with it, and the cut moves to the nearest still boundary (`cleanCut`). Ties go to the earlier cut, so a photo on screen at the playhead stays in the first half. The app reports how far it moved. |
| A carried photo is already landed | A photo that straddles the cut re-enters the second half with `anim: "none"`: its arrival belongs to the first half. Repeating it is a second pop; cutting it is a jump. Its departure, authored or derived, stays its own. |
| A switched-off photo holds its slot | A hidden photo has no window and is copied to both halves untouched — dropping it would move its neighbours' cascade, which is the failure this whole feature is built to avoid. |
| Deletions are deletions | A boundary that no longer describes a half is removed from the photo, not stored as `null`, so the project file keeps saying only what is true. |
| The join is a cut | This app has no "cut" in its transition list, and the renderer floors every join at `MIN_TRANSITION_SECONDS`, so the second half gets that floor with the name unchanged — the shortest thing the pipeline can express. |
| What refuses | A movie (its trims are the movie editor's business) and a word-timed caption (a cut would strand words between two slides) are not offered the command. |

Reach: **Split here** on the scrub bar of both collage popups, where the playhead is the moment a
person is looking at, and **Split in half** in the storyline's context menu.

Verification: 19 tests (`backend/tests/test_collage_split.py`) — the pure rule on bare window
numbers, the halves re-normalised and read back through `app.collage` (`photo_window`,
`last_photo_gone`), both engines compared on the same pile, and a **rendered** check: the pile's
redness per frame in the original against the two halves run back to end, which is the only
assertion that would notice a split that is arithmetically tidy and visibly wrong. 18 mutants
were tried; 17 were killed (membership at the boundary in both directions, the tie-break, the
clamp, the shifted `leave`, the neutralised entrance, the hidden photo, null-vs-delete, the
empty-half report). The survivor is equivalent: a photo whose `gone` is exactly the cut is kept by
`gone >= cut`, and its authored window `until > at` then rejects it anyway.

### A7 as built (this work)

The two motions FotoMagico has that this registry did not: **Credits roll** and **Stock ticker**
(`registry/text-motion.json`, `credits-roll` / `ticker`, category *Motion*, both hold layers on the
whole text). Neither is a new channel — both are one straight travel of the `y` / `x` channel. What
is new is that the travel is **measured** rather than typed.

| Decision | What it means |
| --- | --- |
| The distance is `rollSpan`, not a number in the registry | A credits column has to move one frame extent *plus the block's own extent*, or the last line never appears. That distance depends on the font, the text, the line height and the frame, none of which are known when the JSON is written — so the registry says *what* drives the roll and the engine measures it (`block_extent` → `roll_span` in `backend/app/text_motion.py`, `blockExtent` → `rollSpan` in `src/textMotionCore.ts`). `credits-rise` (5 em) and `marquee` (40 % of the frame) were left exactly as shipped: they are in projects, and correcting their numbers would restyle somebody's show unasked. |
| A generator track, not keyframes | `tracks: {"y": {"roll": {"axis": "y", "speed": "$speed"}}}` joins the `sine` / `noise` / `flicker` / `bounce` / `physics` family in `_generator`. The measured distance is why a roll cannot be a keyframe list: `[0,0],[1,-5]` is a fraction of an em, and the right fraction is different for every caption. |
| Fill and Fit are the `speed` parameter | **Fit** (`speed: 0`, the default for credits) spreads the measured travel over the text window: it always finishes, whatever the text is. **Fill** (a speed in em/s) keeps the rate, so the same text scrolls at the same speed however long the slide is — which is what credits and tickers actually do, and what makes a ticker composable with a karaoke entrance. |
| A repeating roll wraps instead of stopping | `ticker` sets `repeat`, so the travel is `speed × seconds mod span`. Because the span includes the line's own width, the wrap happens while the line is entirely off screen — the one place a discontinuity cannot be seen. |
| Both halves of the cost are said out loud | The compiler warns when Fill needs more window than the layer has (*lengthen the slide, raise the speed, or set it to 0*), and when Fit had to invent a rate past `READ_EM_PER_S` (*faster than most people read*). A repeating roll is never warned about for running out of road — a loop is *meant* to still be moving when the slide ends — but it is warned about for an invented rate exactly like a single pass, because crossing the frame twice does not make 17 em/s readable. The delay is subtracted from the room, because the roll starts when the layer starts, and a roll delayed past the end of its own window gets neither warning: no rate is computed over an empty window, not even to complain about it. The editor already prints `ctx.warnings`, so this reaches the person without new GUI. |
| Nothing new is stored | No `MediaItem` field, no project change: two more effect ids in a list the editor already reads. An untouched project compiles to the same bytes, which is what `tests/test_text_motion_twin.py` — now including three long-window roll cases — holds both engines to. |

Reach: the two tiles in the *Motion* category of the effect browser, and the **Rolling credits**
preset (fade in, roll, fade out), all of it data — `src/textFx.ts` imports the registry file
directly, so there is no list to update in the frontend.

Verification: 27 tests (`backend/tests/test_text_credits.py`). The span is checked against the
layout the HarfBuzz shaper produced, and against a longer block, a bigger frame and a wider axis;
Fit is checked to start below the frame and end above it, to pass the middle at the middle of its
window, and to travel exactly the measured span; Fill is checked to be a rate (em per second, read
off the clock, not a fraction of the window) and to stop once the block has gone; the ticker is
checked to return to the same offset one period later and to teleport only while off screen. Both
warnings are pinned on both sides of their thresholds. The roll is also checked *inside* a karaoke
stack: every word rides the block's travel and keeps its own arrival. And it is burned: an ASS
overlay on a blank frame, with the ink's row centroid measured per sampled frame — the credits must
be absent at both ends, present in the middle, and travelling upward, and the ticker's column
centroid must fall with every sample. A scroll that is arithmetically tidy and never reaches the
pixels fails here and nowhere else.

### A8 as built (this work)

Missing-media pre-flight and one-click relink: the question FotoMagico asks when a library is
opened — *is everything this show needs still where you said it was* — asked here before Render
instead of as a 422 after it.

| Decision | What it means |
| --- | --- |
| The check resolves a path the way the render does | Every reference goes through `source_path`, the same function `validate_mount_references` and the renderer call, so the pre-flight cannot promise a file the job will refuse. A test asserts that agreement directly, and another asserts an empty file (a half-hydrated NAS placeholder that renders as black) counts as missing. |
| The reference walk is a twin | `project_references` in `backend/app/diagnostics.py` and `projectReferences` in `src/mediaCheck.ts` enumerate the same fields in the same order — an item's own file, a collage's photos plus its background plus a title's own `frameBackgroundImage`, and the soundtrack's tracks — including the bare `type: "collage"` shape the renderer still accepts. The popup patches a reference by slide number and photo name, so a walk that disagreed by one would relink the wrong slide; `media_check.mjs` compares the two walks on every shape. |
| Identity is name + size + mtime, and the project has to remember | That is FotoMagico's rule, and it needs what the file looked like when it was picked. New items, collage photos and soundtrack tracks now keep `bytes` / `modified` from the library listing; a project saved before that remembers only the name, and the popup says *namesake* instead of promising. Nothing at render time reads the pair, so an untouched project is untouched. |
| Ranking is evidence, not a guess | Candidates are scored size + time + how much of the folder tail they share (the usual accident is the same tree mounted one level deeper), and `same` is only set when both remembered facts match. Two seconds of slack on the timestamp; an empty file is never offered as somewhere a photo went. |
| One bounded walk, started only when needed | A healthy project costs a handful of `stat` calls and never walks a volume — `searched` is `0` then, and the popup says *nothing had to be searched*. When something *is* missing, all missing names share one breadth-first walk with an entry budget; `searched` is the number of library entries it read (the same counter that stopped it, so the popup can tell a five-folder search from a five-thousand-file one) and `truncated` says out loud that the list of places to look is not complete. Hidden library folders (`.Spotlight-V100`) are not findings. |
| Unmounted is not the same story as missing | `mounts` answers per root, and the popup leads with *"/videos is not mounted right now — plug it back in"* before offering ten relinks that would have been fine on their own. |
| Nothing is written but the project the person edits | `POST /api/media/check` (the live editor state) and `GET /api/media/check?project=id` (a stored one) are read-only — a test proves the filesystem is untouched and the caller's project object unchanged. The relink itself is a normal edit: it writes `path`, `name`, the stream `src` through the editor's own URL rule, and fresh `bytes` / `modified`, then re-checks. |
| Where the badge lives | This app has no page footer; the status strip is the top bar, so the badge sits beside *Backend ready*: amber when the missing files can be relinked, red when they cannot, absent when nothing is missing. It appears after a project is loaded — never for the starter demo, which points at photos nobody owns. |

Verification: 35 tests (`backend/tests/test_media_check.py`). The reference walk is checked on every
shape of project — plain photo, movie, nested collage, the bare `type: 'collage'` shape, a title on a
picture, a soundtrack — and then compared against the TypeScript walk file by file through a Node
driver. The verdicts: a file that is there, one that moved, one that was never there, one outside the
mounts (an entry, not a crash), a zero-byte file, and an unmounted volume named as such. The identity
rule is tested one half at a time — right size and wrong date, right date and wrong size, both halves
matching — with the two-second slack written as a literal, because a test that reads `MTIME_SLACK`
back and compares against it passes for any value the constant holds. Ranking is tested too: the
shared folder tail lifts a renamed tree above an unrelated namesake, and past two shared folder names
it stops counting, so depth cannot out-shout evidence. A relink the editor performs is re-checked by
the backend and must come back with nothing missing, must not disturb the neighbouring slide, and must
write all three fields a collage slide keeps; a stale report refuses to patch a slide that no longer
names the file. The routes are pinned in source and called, and the pre-flight proves it writes
nothing: the volume is unchanged, and so is the caller's project.

The claim that a relink leads somewhere *real* is not geometry math: FFmpeg writes a 64×48 red clip,
its folder is renamed, and the candidate the report offers is decoded frame by frame — 10 frames of the
red the show was built out of, or the test fails. A 39-mutant battery over the rule (the slack, each
half of the identity conjunction, the capped tail, the walk's budget and its honesty, the empty-file
rule, every field the walk reads, and four ways a relink could write the wrong field) came back with
39 killed.

### A6 as built (this work)

Named slides and chapters: the two things a long family show needs that this app did not have — a
slide you can call something, and a finished MP4 you can skip through in any player.

| Decision | What it means |
| --- | --- |
| `title` is a new field, not `name` | `name` holds the filename, and a lot of code resolves through it — the media check's relink rule, `source_path`, the lightbox caption. Reusing it for a display name would have made "Granma's 90th" a path the renderer tries to open. `title` overrides it in the storyline, the render log and the exported chapter, and falls back to the caption of a text frame, then the file's stem, then `Slide 4`. |
| Both fields stay *unwritten* at the default | An empty name deletes `title` instead of storing `""`, and an unflagged slide stores nothing. A project nobody renamed saves, compiles and exports byte-for-byte what it did before A6, which is what the wiring test pins in source. |
| Chapter times are the renderer's own list | `render()` already accumulated `starts` for the movie-audio delays; that loop was hoisted so the chapter marks and the audio are written from the *same* numbers, and a test asserts the timeline is accumulated exactly once in the whole module. A second derivation of the clock is a second thing that can be wrong — a chapter that lands 300 ms from its cut is worse than no chapter. |
| A chapter must contain something | Flags at the end of the show are dropped, and so is any chapter shorter than 0.25 s. This is not tidiness: FFmpeg *accepts* a document with an empty chapter, quietly drops it, and lets the chapter before it grow to fill the gap — observed in a test against the real binary, which is the evidence the rule exists. |
| Chapters tile the show | A chapter runs to the next chapter's start and the last one to the end of the film, so the lengths always add up to the duration. No gaps, because a gap is a piece of the show no chapter owns. |
| One FFmpeg input, no re-encode | `chapters.txt` rides the final muxing pass that is already writing the file (`-c:v copy` stays a copy), and its input index is *counted*, not assumed — the soundtrack and every movie with original audio are ahead of it. With nothing flagged, no input and no `-map_metadata` appear at all. |
| The repair pass keeps them | `render_job` rewrites a file through libx264 when it does not decode. That pass maps no metadata, so chapter survival is FFmpeg's default — tested rather than trusted, because when it stops being true the repair silently ships a chapterless film. |
| The ticks are the same rule, in the browser | `src/chapters.ts` mirrors `backend/app/chapters.py` and the ruler's ticks are computed from the very `timelineModel` the ruler is laid out with, compared file by file through `chapters.mjs`. Browsers cannot read MP4 chapter atoms, so the editor's ticks are a claim about the export, and the twin is what makes it an honest one. |
| Where a name shows | The storyline row (an inline field that looks like a label until you click it), the overview ruler (a bookmark on the segment that opens a chapter, with its span in the tooltip), the total line ("3 chapters · Includes media durations and transitions"), and the render log — where a named slide is announced by its name and keeps its number, because the number is still what locates a failing clip. |

Verification: 36 tests (`backend/tests/test_chapters.py`). The rule: tiling, the two drop rules, the
naming precedence as a table, `now playing` at the boundary, the ffmetadata document as exact text, a
timeline shorter than the storyline. The file: a chaptered MP4 written with the renderer's own
argument shape and read back out of FFmpeg's answer — titles, starts and ends — plus the observed
behaviour of an empty chapter, plus the pixel claim: two colour slides, a chapter on the second, and
the decoded frame at 6 s is green while the frame at 1 s is red, with the chapter start equal to the
cut. The command: captured from a real `render()` call, proving no metadata input when nothing is
flagged, one extra input plus `-map_metadata` when it is, the index correct with and without a
soundtrack, and the times in the written file matching 3+1+4+2 = 10 s rather than any neighbouring
arithmetic. Both engines: the same marks, atoms, counts and names over nine timelines. A 48-mutant battery over the rule (both drop rules, the collapse looking back at the
wrong chapter, the tiling, the atom grid and its rounding, the document's shape, seven steps of the
naming precedence, the exporter's guard and its counted index, the hoisted timeline, and thirteen
TS-side mutants) came back with 48 killed.

Also checked by hand against the running app, because a passing unit test is not a rendered film: a
three-photo project saved through `POST /api/projects` (with `title` and `chapter` surviving the
database round trip), rendered by the job queue to 7.00 s, answers `ffmpeg -i` with *Opening 0–5s* and
*The end 5–7s* — the additive timeline, named by the person rather than by the file — and the decoded
frames go red, green, blue across that boundary, so the atom sits on the cut.

---

## 7. Tier B, measured against this code

The list above was written from the comparison, not from the repository. This section is the same
nine items read against what the code already does, because three of them are much cheaper than they
look and two are more expensive. What follows is from grepping and reading this branch; the counts are
as of A6 landing.

| Item | What is already in the code | The work that is actually left | Parity risk | Verdict |
| --- | --- | --- | --- | --- |
| **B8 Marker studio** | The beat engine is **done and twinned**: `next_beat()` (`backend/app/collage.py:1122`) ↔ `nextBeat()` (`src/collageCore.ts:1900`), beat-sync stored on the collage spec and wired to a checkbox (`src/App.tsx:5959`), `detect_beats()` in the renderer, `GET /api/media/beats` with a cache (`backend/app/main.py:639`), and a waveform the karaoke editor already draws | Authoring UI only: tap-to-add, offset, every 2/4 bars, inactive markers, "apply to the slides above" (which is a bulk write of the same `beats`/`beatSync` fields) | **None** — it edits timing data the cascade already consumes | **Take first** |
| **B6 Animation Assistant** | Selection infrastructure is broad (`selectedIds` appears 31 times in `src/App.tsx` alone) and A4 shipped a real bulk patch over it (Match/Copy, `283871c`); the bulk bar's steppers exist | A dialog that writes the same switches the per-slide editor writes, plus the portrait/panorama rule and the "new media too" default | **None** — no new data, no new render path | **Take second** |
| **B4 Picture masks** | The hard half exists: the lasso writes a PGM and composites with `alphamerge`+`overlay` (`backend/app/picture_crop.py:305,321`) | Accept a library image as the mask source; restrict the animation to position/zoom/rotation (FotoMagico's own limit); a picker in the look editor | **Low** — Chromium does `mask-image` with `mask-mode: luminance`, so the preview can be honest rather than approximate | **Take third** |
| **B2 Film/video looks** | 20 look presets across 5 groups including *Retro & film*, 13 range-checked params, one registry read by both engines (`registry/picture-filters.json`, `cssFilter()` at `src/pictureFilters.ts:207`), and a seeded random **already twinned and tested** (`hash01`, `backend/tests/test_collage_twin.py`) | A time axis (today every parameter is a constant), then per-effect work | **Split**: flicker, jitter and a vignette pulse are brightness/geometry over frames and CSS can match them exactly; grain, scratches and scanlines are pixel-level and CSS cannot | **Take B2-lite** (flicker + jitter + pulse), defer grain |
| **B1 Effects as a stack** | The text side is already a stack (`TextFxLayer[]`, `layersOf`, a 72-entry registry with categories) so the *pattern* exists to copy; `.effect` is read 57 times but in only 4 files (App.tsx 19, textFx.ts 17, TextEffectBrowser.tsx 12, TextMotionEditor.tsx 8) | An identity-preserving migration: `effect` + look params → an ordered list whose default is exactly today's single value | Low while the stack holds only CSS-expressible operations (filter chain + transform compose in both worlds); high the moment B2's grain joins it | **Do it after B2-lite**, not before |
| **B9 Snippets** | A5 inserts slides at the playhead (`7e87cc7`), A6 gives each one a name, and three registries already load JSON at import | `snippet: slides[]` in a registry + expand-after-selection | None for rendering; a snippet must be *defined* in project terms, which is where A6's names pay off | **Take when B6 exists** — a template is a bulk insert |
| **B5 Snapping and guides** | Nothing *spatial*: the `snap` that exists is temporal — `snapSeconds()` (`src/CollageLaneMath.ts:36`) quantises the timing lanes to the frame grid, and the same idea snaps a word to a beat | Drag math against stage edges, centres and neighbour bounds, Ctrl to suppress | Drag math against stage edges, centres and neighbour bounds, Ctrl to suppress | **None** — it never reaches the exported film | Small win, anytime |
| **B3 Blend modes** | Nothing: no `blend=`, no `premultiply` anywhere in `backend/app` | A per-photo blend, chained 12 times at output resolution | **The trap in the table**: FFmpeg blends premultiplied, CSS blends straight, and the difference shows up exactly where a duotone wash is most wanted. A `duotone` preset already covers the common ask | Prototype one photo over the bed before committing |
| **B7 Three audio lanes** | Per-track trim/fade/loudness/truePeak on `AudioTrack`, the envelope math, and three mentions of ducking already | A lane *kind* (music/ambience/narration) and a percentage | Audio has no twin test at all — the browser preview and `amix` are not held to each other today | **Fix the audio parity harness first** |

### Recommendation

**B8, then B6, then B4 — with B2-lite allowed to overlap.** The reason is not ambition, it is risk
accounting: those three add nothing the exported film has to agree about, so the parity machine that
every previous item had to be built for is simply not in the way. B8 in particular is the rare case
where the hard half is already shipped and tested, and the remaining work is the part the person
actually touches.

1. **B8 — Marker studio.** Ship it as an editor over `spec.beats`, not a new timing model. Tap-to-add
   writes a beat; `⌥`-drag offsets the set; "every 2/4 bars" fills from the offset and the detected BPM;
   "apply to the slides above" is a bulk write of the same field (so B6 is a dependency only in the
   loosest sense). Reuse the karaoke waveform strip that already exists rather than drawing a second
   time axis. Test in the currency the engine already speaks: `next_beat` given the authored markers,
   the cascade landing on the snapped time, and a rendered frame where the photo has arrived.
2. **B6 — Animation Assistant.** One dialog, one bulk patch, the switches the inspector already
   writes. The rules worth encoding are FotoMagico's own (portrait shots get a different zoom
   direction than panoramas; fill vs fit per orientation), because they are the part a person cannot
   remember for 60 photos.
3. **B4 — Picture masks.** Start from `lasso_mask_pgm()`: convert a chosen library image to a
   grayscale PGM on the same path the lasso already uses, feed `alphamerge`, and animate *only* the
   mask's position, zoom and rotation. The constraint is the feature: it keeps the graph shape the
   lasso proved and the preview expressible as `mask-image`.
4. **B2-lite — the moving parts of film.** Flicker (a brightness ramp driven by the frame counter,
   the same `on` trick `zoompan` already uses at `backend/app/renderer.py:92`), jitter (a seeded
   per-frame offset from the existing `hash01`), and a vignette pulse. Grain, scratches and scanlines
   wait for a canvas preview, and saying so is better than shipping a preview that lies.

### What would change this ranking

- If `hash01` had not already been twinned and tested, B2 would have dropped below B4: a per-frame
  pseudo-random in two languages is the whole feature, and it is already paid for.
- If someone wants real double exposures (B3), the answer is a measurement, not an opinion: composite
  one photo over the colour bed with `blend=all_mode=screen` and with CSS `mix-blend-mode: screen`,
  diff the pixels, and only then decide whether the gap can be closed with `premultiply`.
- B7 stays last while the browser preview and the render's `amix` have no twin test; a lane model
  built on an unverified audio path is a second problem waiting to happen.
- The two habits from section 6 are still open and still cheap: has 133 GL entries and **no** `audio` field, and `soundtrack_fade_window(soundtrack, total_duration)` takes no
  transition at all — so a crossfade and a wipe fade the music identically. One field per transition
  group and one parameter to that function is the whole change.
