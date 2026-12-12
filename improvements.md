2026-10-31
- add new functionality to add karaoke text to a movie. so the text  is long text where the sentences of that text need to be timed when which specific sentence is visible. if a sentence is visible the coloring of the words also needs to be timed. do a thorough internet deep search on what kind of interface/gui can be best used, so user can quickly setup the timing (most flexibility, but with the least clicking)
- do a thorough deep internet search to see if there are any more new photo animations possible in the "photo collage" for the photo to appear / disappear (also check within the existing transitions, if they can be used for individual photos). if the number of animations become too big propose a new interface/gui for the user. also provide a random option.
for both items first give options before changing code

- photo collage: **the second interface is in, and a photo can now decide four things for
  itself.** `src/CollageEditorV2.tsx` is a separate popup for the same slide — the picture on
  top, the photos in a strip under it, one four-boundary timing bar per photo in that same
  order, and the picked photo's own settings beside them — mounted behind a remembered toggle
  (`slideshow.collageEditorV2`, off by default) with a **New editor** / **Original editor**
  button in each head, and it reuses `CollageSlideStage` rather than redrawing a preview, so
  "the same preview" is literal. Both interfaces share `collageCore.ts` and
  `CollageLaneMath.ts` (`COLLAGE_BG_FITS` moved into the core so there is one table). On the
  photo itself: **opacity** (`colorchannelmixer=aa=`, before the shadow split, so a
  half-visible photo casts a half-visible shadow), **flop / flip** (`hflip`/`vflip` between the
  crop and the scale, so the mat, the frame and the mask stay upright around a turned picture;
  the preview folds it into `scaleX(±1)` plus a half turn), **hide** (every overlay of that
  sprite refused with `enable='lt(t,0)'`, and a hidden photo no longer holds the slide open),
  **lock** (editor state: the save gates keep it, the render never reads it), a **caption** —
  one line painted on the sprite right after the mat is padded, so it arrives, dims, fades and
  is masked with its picture, and in the preview it is a child of the mat and needs no
  per-frame code. Its face is chosen with the app's own **font picker** rather than a text
  box — every bundled family drawn in itself, searchable — and the chip shows the *result* of
  the chain `caption → slide → default` that `caption_fontfile()` walks in the MP4, so the name
  the person reads is the file the render opens; a **slide's** button writes the override away
  again. `CaptionFontTest` holds the wiring and the claim the picker makes (every family in
  `registry/fonts.json` resolves to a real file) — and **depth / Ken Burns / sway** as tri-state per-photo switches (an
  explicit `false` is kept, because it is an answer to the pile, not a default). The last
  change here is to the **transition handle**: the join hangs an outgoing handle off every
  slide for the xfade to dissolve with, and for a collage those frames were bare background —
  a crossfade out of a mosaic faded from an empty frame. `collage_graph` now derives that
  handle and lets *unauthored* departures drift into it; a photo with its own `leave`/`until`
  still ends to the millisecond, the slide's length is unchanged, and a slide rendered without
  a handle produces exactly the bytes it did before. New tests: `test_collage_photo_extras.py`
  (13), `test_collage_photo_captions.py` (27 — including a node twin against `captionLayout()`
  and two FFmpeg renders that count the ink: 0 dark pixels on an uncaptioned mat, 1177 on a
  captioned one, in the band under the picture). Details in `docs/photo-collage.md`
  ("What a single photo can decide for itself").

- is there any new functionality in fotomagico (https://fotomagico.com/manual/?v=6&l=en)
  app that we can integrate in our slideshow application? first investigate and advise
  before changing the code. **Advised, no code changed.** Went through the manual's guides
  and reference pages (layer animation, finetuning timing, audio, masks, effects, chapters,
  snippets, maps, the stage and storyboard, and the Animation / Audio Marker / Narration /
  Missing Files assistants) and diffed every feature against this branch —
  `docs/fotomagico-6-feature-options.md`. The headline is that most of the list is *not* a
  gap: FotoMagico is a stage compositor of authored start/finish keyframes and we are a
  generative cascade, and on the raw controls we are ahead (133 GL ports plus native
  `xfade` with per-parameter editors and `cubic-bezier` easing **on the transition
  itself**, 72 text effects with per-word and per-character splits against its "fade in at
  start, fade out at finish", beat-synced arrival against its "Continue: At Audio Marker",
  ducking envelopes and transition-tied audio fades already in `renderer.py`). What is
  worth taking is eight small **affordances** (Tier A: name the motion curve the engine
  already knows, an "Ends at" destination, a draggable fix-point on the stage, Match/Copy
  generalising the look-steal, split-at-playhead, named slides plus MP4 chapter atoms,
  scrolling credits and a ticker, and a missing-media pre-flight that extends
  `diagnostics.py`), then a Tier B (effects as a stack, Film/Video looks, blend modes,
  image masks off the existing `alphamerge` path, snapping, a bulk Animation Assistant,
  three audio lanes, a marker studio, multi-slide snippets). And three deliberate
  refusals with substitutes: **map slides** become a route drawn on the user's own map
  picture with pins from EXIF GPS — no tile licence, no network egress from the NAS;
  **AI point-of-interest** becomes classical luminance/edge saliency, no bundled model;
  **background removal** is skipped outright (170 MB of weights on a DS918+). Also flagged
  two habits rather than features: the manual states the *audio* consequence of every
  transition type (our registry has no audio field, and `soundtrack_fade_window()` ignores
  which transition sits in the handle), and it puts its warnings *in the storyboard*
  instead of a dialog, where we currently answer with a 422 after Render.


2026-10-09
- 
- do a thorough deep search on the internet to see if there are any other photo collage effects that we do not have. first give an overview before you change any code. you can check the effects in Canva, and other photo collage maker apps.
- give options to change the border of the photos (for all photos and individual): none, thickness/color of border, rounded, shapes (hart, circle, star, diamond, you advise more)







---= DONE =---
2026-10-25
- the media picker should let you select a file before all thumbnails are loaded, and offer a file-name list next to the thumbnail grid (in **Choose background picture** / **Select photos & videos**). **Cause:** every card asked for its full-size original from `/api/media/file` the moment the folder listing arrived — a few hundred phone photos are gigabytes, and a browser only keeps a handful of connections per host, so the popup's own API calls and every click queued behind the pictures. **Now:** one module holds the rules, `src/mediaThumbs.ts` — a card asks for its picture only once it is within 240 px of the viewport (one shared, one-shot IntersectionObserver) and only when one of `THUMB_SLOTS = 4` shared download slots is free (FIFO; the slot is handed back on load/error, on unmount, or after `THUMB_STALL_MS`, so one stalled transfer cannot wedge the wall); pictures decode asynchronously (`decoding="async"`) and folders, music and 0-byte files never enter the queue at all. A waiting card shows a placeholder the exact size of a thumbnail, so nothing shifts and its caption selects instantly: choosing files, the preview lightbox and **Add to storyline** never wait for a picture. **Also new:** a **Thumbnails | List** switch above the listing (in `MediaBrowser`, so all four pickers get it) — **List** is file names only, no `<img>`/`<video>` is mounted at all, so a huge folder is readable and selectable in one go, with per-row **Select**, a preview button, MP3 play/seek and the uploads delete controls; **Thumbnails** stays the default and the choice survives navigating into subfolders. Details: `docs/media-browser-view-modes.md`. Tests: `backend/tests/test_media_thumbs.py` (15 cases — a Node driver replays request/release scripts on the real queue against an independent Python model, plus source-level checks on the popup wiring).

2026-10-11
- photo collage: both target motions can now be aimed by dragging in the preview, the motion duration is a slider, and the preview↔MP4 agreement is tested end to end. `Turn to…` gets a **knob on the ghost's top edge** — the same knob that turns a resting tilt, but writing `turnTo` — so you point at the angle instead of typing it (Shift snaps to 15°, arrows step 1°); it hangs off the ghost's *resting* pivot and lifts `matH/2` above it (nothing when the photo is pinned), counter-scaled by the camera so it stays the same size at any zoom, and the ghost itself is now pin-aware so it turns about the same point the render turns about. `Move to…` keeps its centre handle. `over …s` is a **range slider** from 0 to the slide's own length, reading `all` at 0, and a value between 0 and the engine's minimum is snapped up on write so a stored spec cannot disagree with what both engines clamp it to. Then the parity check the features asked for: the twin tests now also compare the **CSS filter string the preview paints** (`matFilterCss` moved into `collageCore.ts` so the Node driver can emit it and Python re-derive it — parts, order and values), a new `CollagePreviewParityRenderTest` renders a move + turn + spin + drift and every look with a fade exit and measures each lane's centre at exact frame times against the twin, and the 3584-graph matrix is still byte-identical. What the pixels say: 1.5 px worst residual on a photo travelling 66.6 px, 0.0 px on one that only turns, and the reason it is not 0.0 everywhere is FFmpeg's own quantisation — `overlay` composites in yuv420p, so its x/y snap to the even chroma grid (measured: 81.6 lands on 80) while CSS positions a mat to sub-pixel accuracy. Documented in docs/photo-collage.md, with the other three places the MP4 is deliberately the accurate one (hue-rotate is a matrix approximation, negate is binary, eq evaluates once at init).
- photo collage: three motions now go somewhere you choose, a motion can have its own duration, one more look reverses the colours, and the exits gained a fade. `Move to…` travels to an end position you pick — the preview shows a dashed ghost of the photo where it will end up and you drag its handle (Shift snaps to 5 % of the frame, arrows step 1 %), or type `end x` / `end y` under the stage — `Turn to…` reaches an end angle from the photo's resting tilt with the ghost turned to match, and `Spin` keeps turning at a steady rate. They write dx / dy / rot like every other motion, so the render needed no new machinery, only headroom: a turn's sprite canvas is sized from the photo's own target angle rather than a table amplitude. `over …s` gives any motion a duration of its own, counted from the photo's landing: a one-shot motion (move, turn, spin, drift, breathe) finishes there and holds the end state, while a looping one (float, orbit, shake, sway, pulse, beat) settles back to rest over the last part of its window, because a loop that simply stopped would freeze mid-bob. In the look lane, `Negative → colour` arrives as a negative and flips to its real colours once it has landed — a hard flip, since FFmpeg's `negate` has no amount and CSS invert(1) is the same hard flip, so this one matches exactly — and `Reverse colours` turns the colour wheel half way round across the slide (`hue=H`, which takes RADIANS: the filter multiplies by 180/π itself, so a half turn is 3.1416, not 180). The exits gained `Fade out`: no travel, no turn, the whole fly is the fade instead of the last quarter of a move, per photo or for the whole collage. Untouched specs still render byte-identically (3584 generated filtergraphs compared), and six new FFmpeg pixel tests measure the travel, the turned bounding box, the held spin, the settled loop, the flipped colours and a fade's opacity against the twin at three moments.
- photo collage: a photo can now carry its own size and its own colour. Three new motions change *size* — breathe (a slow zoom of its own), pulse (a rhythmic swell) and beat (a punch on every beat the soundtrack stored, dying away between them, thinned to at most 24 so the graph stays small) — and they ride the size ladder, because FFmpeg's `scale` freezes its output dimensions at init even with `eval=frame`: the twin writes to `out.scale` and the ladder now treats a scale motion the way it already treated Ken Burns. A new **look** lane (`toColor`, `toBw`, `flicker`) is its own accessor returning `{sat, bright}` rather than a new `PhotoState` field, and reaches the MP4 through `hue=s='…'` for saturation (hue re-evaluates per frame) and a `sendcmd` staircase into its own `eq@fx{i}` for brightness (`eq` evaluates its expressions once at init — both measured on the render binary). Both sit exactly where the depth dim sits, so the frame border reacts the way the preview's CSS filter does, and the preview builds the same filter string in the same order. Untouched specs still render byte-identically (3584 generated filtergraphs compared), and the pixels are measured: a drained photo has to end grey while its neighbour keeps its colour, a breathing photo has to grow by the factor the twin predicts, a beat has to be widest just after it sounds, and a flicker has to jitter while it lands and be quiet by the end.
- photo collage: one photo can now carry its own entrance, its own motion and its own exit. The collage-wide settings stay the default for everyone; a photo writes `anim` / `motion` + `motionAmount` / `exit` only when it differs, so untouched projects are byte-identical (checked over 3584 generated filtergraphs). Selecting a photo — on the preview or on its chip — opens a second row under the stage with the three lanes, each one offering "the collage's setting" as its first choice so an override can be taken back, plus a strength slider and an Inherit button; a chip with lanes of its own carries a lime dot. The consequences are worked through rather than bolted on: the slide now waits for the slowest arrival instead of the last photo's, a swing pins only its own photo (in the preview's transform-origin and in a sprite canvas built symmetrically about that pin), the exit ORDER stays one shared schedule while each photo's fly and direction are its own, `exit: none` keeps a photo on screen while the others leave, and the depth push follows each arriving photo's own clock. Five motions ship in the "while" lane (drift, float, orbit, shake, sway) — all of them move and turn only, which FFmpeg can do per frame, so the render appends the twin's own amplitudes to the overlay position and the rotate angle and nothing is emitted for a photo without one. Motions that change size wait for the size ladder to carry them.
- photo collage: Ken Burns now actually zooms in the rendered MP4. FFmpeg cannot animate `scale`, so a photo that keeps growing after it lands is drawn as a ladder of held sizes — and that ladder stopped sampling at the entrance, holding the landed size for the rest of the slide (the preview zoomed 8 %, the MP4 never moved; only the drift survived). The ladder now covers the whole time the photo is on screen, quantised into 8…64 steps of the resting scale so a slow ramp costs a handful of levels instead of one per frame. 1.0 is a fixed point of that rounding, so every project without Ken Burns renders byte-identically (checked over 1792 generated filtergraphs), and two new tests pin it: one compares every held size with the twin, one measures the real pixels.
- photo collage preview: changing a parameter no longer restarts the preview — size, tilt, arrangement, waits, frame, camera, background, everything repaints at the running playhead (a paused preview stays paused where it was, a playing one keeps playing). The clock only clamps the playhead when the slide got shorter, it never rewinds on an edit; the new Replay button in the preview's transport row is how you watch an entrance from the first photo again (as are Stop and the timeline bar, which already rewound on purpose).
- photo collage: the selected photo is now marked in both places — a green dotted ring around it on the preview, always on top (photos stacked over it used to hide the marker), and the same dotted green around its chip below the preview. It works both ways: click a photo on the preview and its chip lights up and scrolls into view; click a chip, or its number badge, and the preview rings that photo. The selection also follows its photo when the strip reorders or removes one, instead of jumping to a neighbour. The ring is drawn in screen pixels (3.5 px dotted lime with a dark halo) rather than stage pixels, so it stays just as visible in a narrow popup and while the camera zooms — inside the 1920×1080 preview layer a plain 2 px outline scaled down to half a pixel and was invisible.
- photo collage: turn the pictures of a Free arrangement on the preview — a knob above the selected photo (drag it around the photo, Shift snaps to 15°, ← → nudge 1°), and the same angle as a tilt slider under the preview with ⟲90° / ⟳90° / 0°. The turn is stored on the photo (`rot`, now ±180° instead of ±45°) and the rendered MP4 comes out turned exactly the same way: the preview now draws each arrangement's resting tilt it used to ignore, the flip entrance keeps the tilt instead of straightening it, and the sprite canvas is sized for the widest moment of the turn so a turned photo never loses its corners — past ~45° the old formula made the canvas *narrower* than the mat, which is why a 90° turn was impossible. Checked with real FFmpeg renders at 0°, ±45°, ±90°, 135° and 180°. Details in docs/photo-collage.md.
2026-10-10
- text frame: blur the background picture (Blur slider, same as the photo collage background)
- photo collage: exit speed slider (0.2x to 3x) scales the fly-out and the gap between photos; the slide length follows
- photo collage preview: click a photo to get its size slider under the preview
- photo collage preview: timeline bar to jump to any moment of the slide
- photo collage: arrangement positions — each photo's 'pos' number sets where it sits in the final layout, plus Reverse positions (appear order stays the list order)
- SLIDE DEFAULT 'apply to all' no longer changes movies or photo collages, only photos and text frames
2026-10-09
- movies are shown in full (landscape and portrait, never cropped). The area around a movie is a blurred copy of the movie (default) or a solid colour chosen in the movie editor ("Area around the movie")
2026-09-27
- Photo collage popup: make following improvements
    - Photo size & timing: add option for random sizes (max and min to be set by user)
    - Photo size & timing: increase time by 0.5 seconds (now 0.1)
    - Photo size & timing: add option to change time of all photos with 1 time setting
    - Photo size & timing: add option to edit (filter, crop) individual photos
    - Photo shape: add more photo shapes, like 16:9, landscape, portrait
    - Arrangement: check arrangement setting, does not seems to do anything
    - Background: add options to fill, fit, stretch, tile, center, span
    - Background: add option to edit picture (filters, crop, etc)
    - add option to put all setting next to example or below example. default is next to example
    - Layout: add option "free" so user can determine the location of the individual pictures
    - Layout: add option for predefined fix layout (https://user-images.githubusercontent.com/122788406/214820320-8d724e83-e101-43e3-ae74-e9697278c424.jpeg)
- Photo collage popup: in case camera motion is used can we make the quality of the camera motion in the final result more smooth as now the result is quite bumpy.
- main window: enable right click; at least with the options: delete, move to, edit, duplicate, add media, add text frame, cut, past) give option what more to include in right click button and give logic order.
- if multiple photos are selected enable right click option to move the selected photos to a photo collage
- make example transition gallery with 2 simple photos instead of the A, B letters to better see the effects
- New text frame: ADD QUICK SELECT FOR FONT SIZE (50, 100, 125, 150, 175, 200, 225, 250, 275, 300, 350) OR use SLIDER
- Text effects gallery popup: if effect is clicked it should show the effect in the example. exit the popup with close and cancel button. close: selected effect will be used; cancel: old effect is used
- Text effects gallery popup: make text size for example: 200
- Text effects gallery popup: quicker replay the example and enable "Autoplay tiles" by default
- new/edit text frame popup: add option for "Rotate along path - caption turns to follow the path direction" to do it per sentence, word, letter
- new/edit text frame popup: in Text animation popup, by default enable "Autoplay tiles"
- new/edit text frame popup: enable "Centre text in frame" by default
- new/edit text frame popup: for default make "Hold steady at end" 1 Second
- new/edit text frame popup: add option to use background picture/photo instead of background color
- if you scroll outside a popup window it should not scroll the background window.
- main window: detailed list: right bottom of the photo collage should open the edit Photo collage popup and not the text frame editor popup

- check how soundtrack is being analyzed (analyze levels) as it takes a really long time before it finish

2026-09-23
- make max selectable font size bigger till 350 (instead of 200)
- make default selectable colors the more fivit colors (RED, BLUE, YELLOW, PURPLE, white, black, etc) and a quick option to change to pastel colors
- do a deep search on the internet to see if you can add other slide transitions and more text effects and text motions. only give the options, do not change any code yet.
- give rendering progress (Prepared slide 28/84: <filename> ....) also in rendering pane at the bottom during redering
- "ready to generate" in main header does not jump to generate pane
- in detailed transition list: move duration of the slide (default 5 second) to the right (under and in line with "text on picture" option) and make picture bigger (use whole height of row)

2026-09-25 — Stacked text effects implemented (P1–P4), 29 new fonts, text synced to the colour A → B background
- implement everything, add new font (especially handwritten fonts) and integrate with the color transitions background
  - **Read as:** all of docs/text-motion-references.md §8 (P1–P4) with the recommended option of every §9
    decision; "color transitions background" = the text frame's Colour A → Colour B transition.
  - **Engine:**
    - backend/app/text_motion.py compiles a stack of layers (MediaItem.textFx) to libass.
    - Channels multiply, add or take the max; colours fold; clips intersect; text-rewriting effects are
      exclusive per lane, with a badge.
    - Letters are drawn in line, so kerning, ligatures and script joins survive.
    - HarfBuzz (uharfbuzz) + fontTools; `Kerning: yes`.
    - src/textMotionCore.ts is the twin for the live preview (Python vs TypeScript compared on every effect).
  - **Registry v2** (registry/text-motion.json): 129 effects and 19 presets, stored by id.
    - All v1 effects and the former toggles, now While layers.
    - The Jitter and Prismic/copies batches, handwriting effects, background-sync effects.
    - Word-range targeting.
  - **GUI** (aligned with the transitions GUI):
    - Enter / While shown / Exit lanes.
    - A browser with search, tabs, category rail with counts, live tiles, ★ / Recent / Presets, hover = preview on
      top of the stack, and conflict badges.
    - Full gallery, mini timeline with a background lane, saved presets (per browser).
    - Storyline chips "symbol +N"; Randomize picks presets.
  - **Colour A → B:**
    - The text can follow the frame transition with its exact shape and timing (Follow / Swap / Arrive / Leave /
      Pulse); any layer can be timed to it; colours can be "readable on B".
    - The stage paints the change with the same geometry and clock.
    - Four colour presets (Sunrise card, Colour wipe, Ink swap, Reveal with colour).
  - **Fonts:** 29 new families (14 handwriting, 13 script, 2 typewriter; 49 in total), built by
    scripts/build_fonts.py into registry/fonts.json with licences.
    - The font picker draws every font in its own face.
    - There is never a faux bold or italic.
  - **Migration:** old projects convert on load (textFx only is written). The backend mirror
    legacy_to_stack() is checked against the browser code.
  - **Examples:** docs/demo/text-motion-production.mp4 + poster, rendered through Renderer.render
    (docs/demo/make_text_motion_production_demo.py).
  - **Tests:** tests/test_text_motion.py (+30, including a burnt-in pixel check of the colour-following text),
    444 OK. Docs: docs/text-motion.md.
- add / edit text frame (2026-09-23): delete "Bouncy text" as it duplicates the text motion options.
  **Done:** the toggles are gone. Bouncy (like grow/shrink, rotate, squash, colour change) is one While
  effect, and the motion path section toggles the Motion path layer.
- add / edit text frame (2026-09-23): when "Same as A" is unticked, start colour B as a copy of colour A.
  **Done.**

2026-09-25 — Text motion references: advice, stackable effects, GUI proposal (+ 5 combination fixes)
- check the below references and advise if we can integrate the text motion in the application
  (https://jitter.video/templates/text/, https://github.com/LeiQiaoZhi/Easy-Text-Effects-for-Unity,
  https://prismic.io/blog/css-text-animations, https://github.com/topics/text-animations?o=desc&s=stars)
  - **Advice:** docs/text-motion-references.md: integrate the motion, not the code (the MP4 is
    libass). Of 42 reviewed effects, 28 are exact in libass, 7 approximations, 7 not possible. Includes
    the combination audit, the proposed effect stack + channel compositor (one declarative registry,
    Python and JS engines), the GUI aligned with the transition browser (★ / Recent / Presets / full
    gallery, Enter/While/Exit lanes, hover = preview on top of the stack, mini timeline, presets),
    phasing and the decisions to take.
  - **Examples:** docs/demo/text-motion-stack-demo.mp4 (+ poster): today vs stack side by side,
    20 new effects from the references, 6 presets, all rendered by libass.
    docs/mockups/text-effects-stack.html: interactive GUI mock-up whose preview runs the JS twin engine.
  - **Preview = render, proven:** docs/demo/check_twin_engines.py compares Python and JS on
    7,777 unit-frames (max difference 1e-13).
  - **Fixed** in backend/app/text_effects.py (+12 tests, 413 OK): exit fade lost with libass While
    effects (libass keeps only the first \fad); Typewriter + caret / Decrypted scramble dim during
    the reveal; text faded out before Typewriter delete / Scramble out; loops restarting in every
    slice (motion path + Pulse, typing + loops); Split rise / Split from centre drawing every
    remaining letter in every event.

2026-09-25 — Jitter text templates: advice (can we integrate the motion?) — landed 2026-12-12
- check https://jitter.video/templates/text/ and advise if we can integrate the text motion
  - **Advice:** docs/jitter-text-motion-advice.md — Jitter cannot be plugged in (no public API,
    templates editable only in Jitter's editor, transparent exports need the Max/Ultra plan), so the
    recommendation is to rebuild the motion *styles* natively: around 15 of ~70 templates are
    combinations of what we already render. First batch proposed: Snap stretch, Mask slide-up reveal
    (+ exit), Cascade by lines/words, Blur spin in, Motion-blur slide; second: Echo trail, Bouncy
    words, Split-flap board, Marquee loop. Alternative recorded: an "overlay clip" layer that places a
    transparent WebM/MOV exported from Jitter on a slide (exact look, baked-in text).
  - **Landed from `arena/01a0d793-slideshow`.** That branch's two code changes are already in `main`
    by better routes and were deliberately *not* ported: the legacy "Bouncy text" fields now map to a
    `bouncy` layer in `src/textFx.ts` for every item (not only on reopen), and unticking "Same as A"
    already sets Colour B to a copy of Colour A. Only the doc and this record are new.


2026-09-18
- scale preview picture in pre-view popup so that complete picture is shown. also account for orientation (portrait, landscape)
- same for Edit picture text popup and New text frame popup. make sure that example reflects the final result (including text size, position, movement, and full picture)
- in Edit picture text popup and New text frame popup, the  text motion path does not require an own pre-view, you can use the existing preview
- where possible make the layout of Edit picture text popup and New text frame popup the same (including all motion text options) consider combining them (if it is possible) as only the background picture is different.
- rotate picture
- add rotate / squirrel of text
- add option text from small to large


2026-09-20 — Text animation: "None" enter/exit (instant appear/vanish) + rotation Speed
- **"None" for Enter and Exit** (edit picture text + text frame popups, and the
  per-clip chips on the storyline list): the caption appears fully visible on
  the first frame of its window / stays visible until the last frame — no fade,
  no slide, no offset. The default stays Fade in / Fade out; items without the
  field behave exactly as before. "None" is offered first in the picker under a
  "—" group (symbol ∅) and the seconds field is hidden for it in the editor,
  the chip and the timeline popover (there is no duration to set).
  - registry/text-effects.json: `none-enter` / `none-exit` entries (engine
    "none", 0 s) — single source of truth for the picker, symbols and the
    backend, so the app and the MP4 renderer agree.
  - Backend: "None" forces the enter/exit duration to 0 (the saved seconds are
    ignored), the drawtext alpha expression collapses the ramp to a constant
    (no divide-by-zero), the ASS path emits no \fad for that side, and the
    quick preview's keyframes start/end at full opacity.
  - Catalogue labels stay unique across all three slots — the GUI keys its
    symbol / seconds / param maps by bare label and the preview cache names its
    MP4s after a slug of it, so a repeated label collides (the exit slot's
    preview was silently dropped) — hence "None" (enter) and **"None (hold)"**
    (exit); chips, tiles and the quick preview display both as plain "None" and
    hide the seconds field for either (`isStaticTextEffect`). Projects saved
    with the old bare "None" on the exit side keep rendering untouched:
    `_LEGACY_LABELS` in backend/app/text_effects.py and `LEGACY_ALIAS` in
    src/textEffects.ts map it onto "None (hold)", and effect lookups are keyed
    by (slot, label) so a label can never resolve to another slot's entry. The
    instant-appear/vanish check now asks the resolved entry's engine ("none")
    instead of comparing the raw label, and the registry test asserts unique
    labels, ids *and* preview slugs.
- **Speed for the text rotation** (next to From/To in the same popups):
  seconds the tilt takes to travel from → to. Unset = the whole text window
  (the previous behaviour, shown as "…s · window"); shorter finishes early and
  holds the final angle; longer is still turning when the caption leaves.
  - Live canvas, motion-path editor caption (its 3 s loop is the window) and
    the low-res stage preview all use the same pacing.
  - MP4: the layered-text rotate expression uses clip((t−start)/speed, 0, 1)
    instead of the whole-window progress, so the rendered tilt matches the
    preview exactly (captions keep their textStart offset).
- Verified: backend unit checks (di/do forced to 0, alpha expression safe, ASS
  tags empty for None, rotate span per speed incl. caption offset, plan stays
  on the drawtext engine), 17/17 headless UI checks across 3 runs (picker
  order, chip symbol, seconds hidden, preview keyframes + runtime opacity,
  speed slider default/label, canvas tilt finishing early and holding —
  sampled in-page over whole loops), and a save→SQLite round trip of
  enter/exit "None" + rotate speed through the real API.

2026-09-19 — Text frame / picture text: rotate and squash the text while shown
- New options in the Text animation block (Text frame editor and Edit picture
  text share the same controls, next to Grow/shrink):
  - **Rotate while shown** — the caption tilts from one angle to another
    (−90°…90°, default −10° → 0°, i.e. "settle straight in") around its own
    centre over the visible text window.
  - **Squash while shown** — one factor from → to (0.2×…1.5×, default 0.5× →
    1×): <1 goes flat & wide (height shrinks, width compensates by half the
    deficit, like a stamp press), 1 is normal, >1 stretches tall.
- The live canvas preview loops both over the hold (same window and steady-tail
  handling as size/colour), the motion-path editor's moving caption tilts and
  squashes along its path too, and the low-resolution stage preview applies
  the same transform.
- The MP4 renders it for real: drawtext cannot turn or squash glyphs, so a
  caption with either transform is drawn on a transparent square layer (text
  centred on the layer = the rotation pivot), the layer is scaled with
  per-frame expressions (eval=frame) and rotated around its centre, then
  overlaid back onto the slide at the text anchor — motion paths, enter/exit
  slide offsets and the bouncy bounce all keep working and stay in frame
  space (a tilted caption still slides horizontally). The layer size covers
  the text diagonal at its largest axis factor so nothing clips.
- Graceful degradation (caption keeps everything except the turn): libass
  plans (underline, colour morph, ASS-only effects), FFmpeg builds without
  drawtext, lasso cut-out slides and colour-change title slides (their graphs
  are already filter_complex).
- Verified headless: controls + live transform matrix on the canvas (rotate
  and squash compose, values animate over the loop), slider updates, state
  persisted through Save project → SQLite, and backend unit checks of the
  generated layer graph (layer size, scale/rotate/drawtext chain, overlay
  anchor expressions with and without motion, centred/non-centred, degraded
  paths).

2026-09-19 — Photo preview popup: rotate picture, as a first-class option next to Crop & Filters
- The preview popup already turned photos (R / Shift+R and two small icons in
  the header's far corner, applied via CSS or a crop-time canvas copy), but the
  control was easy to miss and half the preview surfaces showed the un-turned
  file. It is now a labelled **Rotate** button in the same row as Filters and
  Crop: click = 90° clockwise, the little counter-clockwise button stays
  beside it, and the button reads "Rotate · 90°/180°/270°" with the active
  highlight while a turn is applied (plain "Rotate" at 0°).
- useCroppedSource now also builds a canvas copy for *turn-only* photos (no
  crop rectangle): an identity crop + quarter turn through the existing
  cropPaintPlan geometry. Every surface that shows a rotated photo now uses
  the same turned pixels instead of CSS-rotating an element box: the photo
  text editor canvas (previously showed the un-turned file, and a CSS turn
  cannot seat a portrait photo unclipped in the 16:9 canvas), the Preview
  stage, thumbnails and the lightbox itself (which keeps its CSS-rotated
  placeholder until the copy is ready, then swaps — with no double turn).
- Removed the `transition: rotate .2s` on the lightbox photo: when the turned
  copy arrived, the element animated 90°→0° and the picture visibly wobbled
  for a couple of frames (verified by pixel-sampling screenshots).
- The turn still reaches the render exactly as before (renderer.py applies
  transpose before the crop rectangle and frame fit), and the crop editor
  confirms it: for a turned photo the stage, the kept-pixel readout
  (4000 × 2250) and the "in the slideshow frame" result all work in the
  turned coordinates.
- Verified headless: button row order (Filters · Crop · Rotate · ⟲), 90→180→270→0
  cycling, R and Shift+R shortcuts, turned proxy in the lightbox and in the
  picture-text editor canvas (straight to the pixel), crop popup regression
  on a rotated photo, and picture-text editor without rotation unchanged.

2026-09-19 — Text frame popup: new "Centre text in frame" option (multi-line)
- Multi-line frame text did not look centred in the render: drawtext draws its
  lines left-aligned against each other inside one box (only the libass path,
  \an5\pos, centres the block and its lines), and the editor canvas even
  collapsed the lines (white-space:nowrap) so the preview disagreed with both.
- New "Centre text in frame" toggle in the text-frame editor (under the frame
  text). When on, the whole block centres on its position and every line
  centres on the others; at position 50 / 50 the text sits in the middle of
  the frame. Off = the previous behaviour (single-line captions unaffected at
  50/50 either way).
- Renderer (text_effects.py): TextGeometry gains `centered` (item field
  `textCentered`). In centred mode the drawtext path emits ONE drawtext per
  line — each line x = anchor − text_w/2 (its own width), y = anchor +
  (fontsize×1.3)×(i − n/2) — so ragged lines centre on the same point and the
  line spacing follows the animated fontsize (grow/shrink) and stays in step
  with the existing LINE_H estimate. The anchor is the block centre
  (w×pct / h×pct), matching the preview and libass; slide/slide-out offsets,
  motion paths, bouncy and scale all apply to the anchor, so everything else
  keeps working. The libass path already centred correctly — no change there.
  Image/video captions (and frames with the toggle off) are byte-identical to
  before.
- Previews now show the true line layout in both states: the editor canvas
  frame caption is always pre-wrap (lines visible) with text-align left
  (off) / center (on); line-height 1.3 in the editor canvas and lightbox
  matches the renderer's LINE_H. The lightbox frame caption follows the
  toggle too. Font sample shows the first line only.
- Verified: backend unit checks (per-line filter shape, offsets −1.5/−0.5/+0.5
  for 3 lines, motion/slide/bouncy/scale combinations, underline→ASS routing,
  image path unchanged); headless UI (toggle switches canvas alignment live,
  lightbox reflects the saved state, picture editor has no toggle and its
  caption stays centred as before).

2026-09-19 — Edit picture text / New text frame popups: combined into one editor
- The two popups were separate components (PictureTextEditor in a light 2-column
  modal, TextFrameEditor in a dark canvas-left/sidebar-right editor) with
  overlapping but not identical controls. They are now ONE `TextEditor`
  component in App.tsx with a `mode` prop ('picture' | 'frame'); the
  frame editor's layout is the shared base (dark chrome, 1380px,
  canvas left / controls right with the same Sidebar|Below layout toggle,
  remembered in localStorage `textFrameLayout`).
- What differs per mode, exactly as requested: the canvas background — a
  photo (`contain` over the blurred backdrop, like the render) or a video
  (`cover`, like the render) for pictures vs. the frame colour /
  Colour A→B transition for text frames — plus the mode-specific control
  groups. Picture mode: "Show text on this picture" toggle, caption outline,
  caption timing (show for / start at). Frame mode: Colour A/B + transition.
- All other controls are shared in one order: caption/Frame text, font family,
  font size, text colour, formatting, text animation (enter / while shown /
  exit), grow/shrink, colour change + swap, bouncy text, the full motion-path
  editor (path shapes, speed, direction, loop, position readout), "Hold
  steady at end" (previously picture-only), position readout and
  Reset position (now also for pictures), info line and footer.
- State semantics per mode: picture mode edits a local draft and assembles
  one explicit patch on "Save picture text" (Escape/Cancel discards the
  draft; "Caption hidden · settings kept" status as before). Frame mode
  patches the item live (required for the stacked lightbox live preview) and
  Cancel reverts from the captured original; a new frame is discarded on
  Cancel.
- The picture-mode canvas now runs the same animation loop as the frame
  canvas: the caption animates along its motion path at true frame scale
  (fontSize × boxHeight/1080, incl. grow/shrink and colour change) instead of
  the old static mini-preview.
- Fixed while combining: the old picture save() never persisted
  textBouncyEnabled/textBouncyStrength/textSteadySeconds/textMoveBounce*/textMoveLoop
  (they were in the draft but dropped from the patch) — saving now includes
  the whole text-effect set.
- Verified headless: picture mode draft→Save round-trip (timeline shows the
  saved caption, reopening the editor restores it), Esc discards, Sidebar|Below
  toggle, frame mode live caption + live Colour A/B, stacked editor live-
  updating the lightbox behind it and reverting on Cancel.

2026-09-19 — Edit picture text / New text frame popups: examples now reflect the final result
- The picture-text and text-frame editor previews used `object-fit:cover` (cropped
  picture) and fixed screen-pixel font sizes (`min(size, 120)`/`min(size, 22)`), so
  the examples did not match the rendered MP4.
- What the render actually does (renderer.py / text_effects.py): photos are never
  cropped — `fit_frame_filter` shows the whole picture (force_original_aspect_ratio
  = decrease) over a blurred, dimmed cover copy (gblur + eq=brightness=-0.12,
  saturation=1.2); videos cover-crop to fill the frame; drawtext fontsize is in
  *frame* pixels and textX/textY are percents of the 16:9 frame.
- New src/useFrameScale.ts: callback-ref hook returning boxHeight/1080 (the
  frame-px → preview-px ratio for any 16:9 stage) plus backdropBlurPx(), the CSS
  blur equal to the renderer's effective gblur at the preview size.
- Edit picture text popup (`.picture-text-preview`): photos now `contain` over a
  blurred/dimmed cover backdrop (matching the render); videos stay `cover` (the
  render cover-crops videos). The removed `.picture-text-preview-shade` gradient
  does not exist in the final render. Caption font = fontSize × boxHeight/1080.
- Text frame popup (`.frame-canvas`): caption font = fontSize × (grow/shrink scale)
  × boxHeight/1080, so the title renders at the same size relative to the frame as
  the MP4, in both sidebar and "below" layouts.
- Motion path canvases (`.text-motion-canvas` in both popups): photos `contain`
  over the blurred backdrop, and the moving caption's frame-pixel font size is
  rescaled onto the canvas (the canvas only mounts when motion is enabled, which
  is why useFrameScale is a callback ref, not a useRef effect).
- Lightbox title-frame preview: caption font now frame-scaled too (was
  min(fontSize, 120) screen px).
- Verified in headless Chrome: portrait photo in the picture-text editor shows the
  complete picture over the blurred backdrop; measured caption sizes match
  fontSize × boxHeight/1080 exactly in all four preview boxes (e.g. 48px frame
  font → 12.44px in the 280px editor preview, 16.44px in the 370px motion canvas,
  28.44px in the 640px lightbox stage); video `cover` and the photo lightbox from
  2026-09-19 unchanged.

2026-09-19 — photo preview popup (lightbox) cropped portrait/square pictures
- Bug: `.lightbox-stage` is a grid with an explicit height but no explicit row
  template, so the implicit auto row was content-sized. The photo's
  `max-height:100%` resolves against the grid area, which was indefinite, so the
  browser ignored it — a portrait photo (e.g. 2250x4000) got a 958x1703 box in a
  958x640 stage and the stage's `overflow:hidden` clipped the top and bottom.
  Landscape only looked right by luck (its constrained width already produced a
  shorter box).
- Fix: `.lightbox-stage` gets `grid-template-rows:minmax(0,1fr)` so the row fills
  the stage and the percentage max-height resolves against the real stage height.
  Photos now fit aspect-preserved (whole picture visible) in every orientation.
- Verified in headless Chrome: landscape/portrait/square at 0/90/180/270deg in a
  1440x900 viewport plus a 390x844 phone viewport — all boxes fit the stage.
  Videos, audio, and title frames don't use in-flow stage children (videos/audio
  sit directly in `.lightbox-body`, title-frame caption and colour-change layer
  are absolutely positioned), so they are unaffected.

2026-09-16 — render stops on slide 1 with "No such filter: '0)'" (title frame)

- Reproduced: a 225-slide render dies on the first title slide ("Oma's Verjaardag 2006").
  Two quoting bugs in the drawtext filter the text effects build:
  1. `fontsize=(31*(0.5+(0.6)*clip((t-0)/5,0,1)))` was emitted unquoted — an unquoted
     comma ends the filter and the rest of the expression is parsed as filter names.
  2. `text='Oma\'s Verjaardag 2006'` escaped the apostrophe *inside* the quotes, but
     FFmpeg's av_get_token() copies a quoted section verbatim until the next quote, so
     the value closed early. Every later quote shifted by one, the commas of `alpha=`
     ended up outside any quoted section and the graph split there -> '0)'.
- Fix: new backend/app/filter_values.py with `quote_filter_value()`, which escapes for
  the option splitter (\, ', :) and then wraps the value in single quotes for the graph
  parser (a literal quote is written as '\''). All drawtext options (fontfile, text,
  fontsize, alpha, x, y, enable), the ass= branch, quote_xfade_value(),
  picture_crop._quote_filter_value() and the transition-preview label use it now.
  `ff_escape_drawtext()` additionally escapes \ and % for drawtext's own expansion,
  so "%{...}" in a title can never become a metadata expansion.
- Tests: backend/tests/test_filter_values.py ports av_get_token() + both parser passes
  and round-trips nasty values; test_text_effects.py lets a real FFmpeg parse the
  generated filter (skipUnless ffmpeg is installed).
- Docs: docs/drawtext-quoting-fix.md.

2026-09-15
- text grow / shrink
- text color changes
- text movements symbol: star, diamond, triangle
- text movement: multiple stops, not only start / stop
- text movement sinus updown
- total timing of text on text frame slide should match total slide time
- add user setting to keep text on text frame steady and visible for certain amount of time at the end of the frame
- random parameters: do not randomize reverse, but set reverse unchecked (disable)
- if B colour not the same as A colour, start by making B colour the same as A colour
- when rendering show which slide is processed

{"log":"No FFmpeg output yet."}
2026-09-15 23:19:01,491 ERROR app.renderer: Render job 662e5c2e732b4cf69bcb923b03bb7c8d failed
Traceback (most recent call last):
  File "/app/app/renderer.py", line 1331, in _run
    output = self.render(project, kind, work, cancelled, lambda p,s: self.db.update_job(job_id, progress=p, stage=s))
  File "/app/app/renderer.py", line 1742, in render
    self._run_ffmpeg(command, cancelled, log_file)
    ~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/app/app/renderer.py", line 1369, in _run_ffmpeg
    raise RenderError(f"FFmpeg exited with status {process.returncode}.\n{summary}")
app.renderer.RenderError: FFmpeg exited with status 8.
[AVFilterGraph @ 0x5580d8c80480] No such filter: '0)'
Error : Filter not found
2026-09-15 23:19:01,514 INFO app.renderer: Cleaned temporary work dir for job 662e5c2e732b4cf69bcb923b03bb7c8d
INFO:     172.30.0.1:52560 - "GET /api/jobs/662e5c2e732b4cf69bcb923b03bb7c8d HTTP/1.1" 200 OK

2026-09-13 — DONE (latest batch, all 10 items from previous TODO now implemented)

- **Text on picture movement from start to end location, path drawn by user**
  - Added per-picture motion fields: `textMoveEnabled`, `textMoveFromX/Y`, `textMoveToX/Y`, `textMovePath`, `textMovePathType` (straight, freehand, circle, sinus), `textMoveEasing` (linear, ease-in, ease-out, ease-in-out, smooth), `textMoveCircleRadius`, `textMoveCircleTurns`, `textMoveSineAmplitude`, `textMoveSineFrequency`
  - New `TextMotionPathEditor` component: draws path overlay (SVG) on picture preview, handles S/E drag, freehand drawing on canvas, circle/sine parameter sliders, easing selector
  - Path types: straight line (2 points), free draw (user-drawn polyline), circle (generateCirclePoints with radius/turns), sinus (generateSinePoints with amplitude/frequency)
  - Speed = path length / visible duration (`textEnd - textStart`), easing applied via `easeProgress`, preview animates via `motionProgress` RAF loop, `getMotionPos` + `pointAlongPath` for both picture captions and title frames
  - Works for captions and title frames, stored with project, renderer uses same effective points

- **Open select transition window when pressing pre-view transition in detailed slide row**
  - Transition marker in detailed row (`transition-marker` button) now calls `setTransitionPreviewId` and `setShowTransitionGallery(true)` same as transition selection box
  - Detailed row transition preview opens gallery directly, same flow as clicking transition chip

- **Move pre-view transition to top of detailed row and make bigger, bottom aligns with easing line**
  - Moved transition cell to top of row (align with picture top), increased size to 88x34 (`thumb-duration`/`transition-duration` 88px), bottom edge aligns with easing line via grid `88px` columns
  - Larger boxes so `.x` values visible, same look and feel as slide duration

- **Upload popup delete files and directories via select then delete button**
  - MediaBrowser uploads view: added selection state `deletedSet`, toolbar `upload-delete-toolbar` with select count, Delete button, confirmation
  - Backend endpoint `DELETE /api/media` handles file and directory removal, filters `failedPaths`, updates UI via `deletedSet`
  - Fixed contradictory `failedPaths` + double filter logic

- **Detailed slide row: slide duration under picture thumb, transition duration to old position, bigger boxes**
  - Moved `thumb-column` 88px, `thumb-duration` under thumb, `transition-duration` to old slide duration position
  - Boxes 88x34, bigger to show `.x` values, same styling (`#b9c6a8`/`#eef4e5` hover)

- **Remove "on picture" indication in detailed slide row**
  - Removed `.text-mode-fixed` badge and "On picture" label from detailed row, text is always on picture now

- **"Text on picture" box above picture in storyline: remove setting button, open popup on click, keep timing handles**
  - `TimelineTextBox` rewritten: removed `frame-edit-mini` (title) and `caption-edit-mini` (picture) Settings2/Pencil buttons
  - Disabled case: `timed-text text-disabled clickable` div with `onClick->onEdit`, no button, hover styles
  - Enabled case: `timed-text clickable` with left/width %, `onClick` on container (only when `e.target===currentTarget`) calling `onEdit`, input has `stopPropagation`, `onDoubleClick` opens editor, Enter/Exit buttons and timing handles have `stopPropagation` so drag still works
  - `styles.css`: added `.timed-text.clickable{cursor:pointer}`, hover input border `#8ba05c`, disabled clickable styles

- **Edit picture text popup: underline not showing**
  - Root cause: `picture-text-preview-caption` had `textDecoration: underline` but child `TextFxPreview` rendered spans with `display:inline-block` losing underline
  - Fixed `TextFxPreview` to read `textBold/bold`, `textItalic/italic`, `textUnderline/underline` and apply `textDecoration`, `fontWeight` 700/400, `fontStyle` to outer animated span, inner while span, and per-char staggered spans
  - Also increased max font size from 54 to 120 for main previews (TextStyleModal, PictureTextEditor, TextFrameEditor, Preview caption) so larger fonts correctly show, shadow calc updated, small motion samples kept at 22px

- **Edit picture text popup: move "Text animation" details on right side of picture**
  - Introduced `.picture-text-top` grid `1fr 360px` gap 18px, left column: preview + position + motion editor, right column: `fx-section light picture-text-effects`
  - Modal width increased from 900px to 1100px to accommodate side-by-side, responsive breakpoint at 960px stacks columns
  - Right column resets margin/border so it aligns with picture top

- **Move "Default text style" button in storyline header to left, "Text frame" to old place**
  - Toolbar reordered from [Text frame, Default text style, Add media, Delete, New] to [Add media, Text frame, Delete, New]
  - Text frame now occupies old Default text style position (second)
  - Default text style moved to beginning of `.bulk-tools` row (`default-text-style-bulk` class), left-aligned with Apply effect button area

- **Bold/italic check and max font size 120**
  - Verified standalone text frames and text-on-picture both show bold/italic/underline via TextFxPreview fix
  - Max font size 120 applied to all main previews, correctly shows on picture preview



2026-09-13
- in popup window to upload local files, add possibility to make a new folder
- check the timing of the text frame, so text frames are not overwritten by transitions if text timing is changed.
- change gui text for "GL params" at "random source" to " params" and change functionality so all parameters (e.g. Easing, reverse, size, zoom, color, smoothness, etc.) of all transitions (xfade and GL transitions and  are randomized (but do not change duration)
- check code for preview (of selected slides) and give options to speed up the rendering of the preview. only the selected slides needs to be rendered. also in case there is no text on picture only the transition should be shown, not the static pictures. this to speed up the rendering of the preview. do the same for the transitions preview (rendering accurate preview)
- in the detailed slide if you click on the select transition box, directly jump to the current selected transition and highlight it
- in the detailed list add the recorded example of the selected transition between the picture filename and the duration
- in the detailed slide list remove the option to select "on picture" and "new frame" for text. the text here is always "on picture"
- add option so on picture text style can be specified per individual picture/slide (initial settings as per default text style) advise how to integrate with current gui, e.g. add "edit" button that call up popup with settings as default text style popup. also include enable/disable option and the start and end time of the individual text on picture as set above the pictures in the storyline. so timing settings can be change in multiple places (storyline and detailed list)
- in storyline add possibility to edit (call up edit popup window) individual text on picture settings.
- on "new project" remove all files in work and preview directory
- remove option "Random order" to "Random order enabled. A new order will be chosen at render time. The arrangement below remains unchanged." from code and gui.
- in gui "PHOTO SELECTION" pane just below the storyline header remove selection box for random gl / random xfade and "random" "gl params" buttons next to it
- remove settings button on the top right (main header) as it is not used
- make the "line" selection box so user can also enter a line number.
- the "fit" for the storyline zoom still gives a horizontal move bar, make it that storyline information just fit in pane (probable because of the textbox above the picture)


2026-09-07
- give options how to add dynamic text effects for the text in the text frames. for example https://reactbits.dev/
- confirm if ffmpeg hardware transcoding on synology nas ds918+ is working as gui shows "Quick Sync unavailable · CPU fallback"
- make compact detailed slide list zoom to go 500% (now 180%)
- in compact view add symbol on slide to open preview popup (in bottom right corner), and add drag and drop functionality (if you click on the middle of the slide) to change the order/location of the slide
- give options to better use the available size of the detailed slide row to show all information
- if there are 2 movies back to back (after each other) do not start the audio between the movies (during the transition)

2026-09-11
- "text on this picture" is now **off by default** for newly added photos and movies. Every new slide/film was created with `textEnabled` unset, which the UI and renderer treat as "text shown" — so the caption row was open and the overview text lane drew an "Add text" box for every item. New items now carry `textEnabled: false`: the caption controls collapse to the eye toggle (amber eye-off), no caption is drawn in the preview or final render, and the text lane shows no box until the user clicks the eye to turn text on. The "Text hidden" settings chip is now only rendered when there is actual text to restore (`item.text.trim() !== ''`), so an empty new slide doesn't advertise a hidden caption. Existing projects are untouched — an unset flag on loaded items still means "shown". Front-end only (`src/App.tsx`; backend already honours `textEnabled`); build green.
- the header **Transitions** button now jumps to where the transitions actually are, instead of the bulk defaults bar at the top of the storyline. It landed on `#section-transitions`, which was the "SLIDE DEFAULT / TRANSITION DEFAULT / RANDOM SOURCE / Browse all" bar — the controls for new slides, not the transitions between existing ones. That id is now on the **media view bar** (the `VIEW · List/Compact` toggle with the "Select frames with the check marks…" hint), i.e. the header of the per-slide list where each row carries its "transition to next" cell and the overall timeline with the transition markers sits directly above, so clicking **Transitions** scrolls you to the transition markers and the slide list together. One-line change (`src/App.tsx`: id moved from `.bulk-bar` to `.media-view-bar`, button tooltip updated; the existing `scroll-margin-top:80px` already targets the id); build green.
- transition preview popup: show the stored transition example first and render the accurate 360p clip in the background. The popup now plays the **cached example clip** for the chosen transition (`/api/transition-previews/{slug}.mp4`, the same clip the picker tiles use) the instant it opens — a real FFmpeg render between two example frames, so the motion is honest — while `POST /api/transitions/preview` builds the accurate clip from the user's actual two slides in the background and takes over the stage when ready. Badge flips `STORED PREVIEW · RENDERING 360P…` → `ACCURATE FFMPEG · 360P`, a small bottom-left note says the accurate render is running, and changing the transition/settings re-arms the stored clip immediately and restarts the render, so the stage is never blank; if the stored clip cannot be produced it falls back to the previous spinner. Front-end only (`src/App.tsx`, `src/styles.css`); build green.
- vaapi still unavailable — after the diagnostic was surfaced the real cause appeared in the user's probe output: `Driver does not support any RC mode compatible with selected options (supported modes: CQP)`. The DS918+'s low-power VDENC entrypoint only accepts **constant-QP** rate control, but the probe and renderer passed bitrate options (`-b:v/-maxrate/-bufsize` → CBR), so `h264_vaapi` never opened. **Fixed:** the probe now tries four configurations in order — low-power CQP first (`-low_power 1 -rc_mode CQP -qp 23`), then plain CBR, low-power CBR, plain CQP — and remembers the working pair (`_vaapi_rc_mode` + `_vaapi_low_power`); `encode_args_for("h264_vaapi")` emits `-rc_mode CQP -qp <n>` on CQP-only hardware (bitrate preset → quantizer: 20 Mbps→18 · 12→20 · 8→23 · 4→26), and the CPU retry also strips `-rc_mode`/`-qp`. 4 new tests; suite 349 passed. (CQP-only means the bitrate preset only steers quality there, so the size estimate is approximate on the DS918+.)
- vaapi still unavailable — the probe used to fail **silently** (it only returned a boolean), so "unavailable" carried no reason. The `_probe_vaapi` now captures FFmpeg's stderr (and the no-device case) into `_vaapi_error`, logs it, and `capabilities()` exposes it as `vaapiError` — the render checklist shows the reason inline (e.g. "No /dev/dri render node found inside the container…" or the exact FFmpeg error), hovered or written out. 3 new backend tests (reason recorded, missing-node reason, capabilities carries it); full suite 345 passed. A step-by-step **troubleshooting section** was added to `docs/hardware-transcoding-ds918plus.md` (commands to run on the NAS and inside the container: image freshness → `/dev/dri` passthrough → `VIDEO_GID` → `vainfo` → the exact probe → `/api/health`), because the usual causes are an **old image** (no `h264_vaapi`/probe code), a **missing `devices:` entry** (or `compose.cpu.yaml`), a **VIDEO_GID mismatch**, or a driver quirk — all distinguishable with those commands.
- filmstrip should also be visible in the movie cut popup window (the Cut & crop tab of the picture editor). It now is, for videos: the same real-frame strip as the trim editor sits **under the crop stage** (fixed 84 px; the stage shrinks to `min(calc(58vh - 96px), 424px)` so the left column stays level with the tool panel), with a "Frames of this movie · click to seek" label, and **clicking the strip seeks the stage video** to that point. Same hybrid source — browser canvas capture first, then the `/api/media/filmstrip` FFmpeg sprite, with `/api/media/probe` supplying the length for files the browser cannot decode. Pictures are untouched. Front-end only (`src/PictureCropEditor.tsx`, `src/styles.css`); build green.
- filmstrips still not visible in the movie editor popup — checked and fixed. **Root cause: a CSS cascade conflict, not a capture failure.** The new real-frame rules appended to `styles.css` set `.filmstrip{position:relative}`; the pre-existing strip rule set `.filmstrip{position:absolute;inset:9px 0;display:flex;…}`. Both are single-class selectors, so the later `position:relative` won, dropping the `inset` box and any height — the strip's only in-flow content is the absolutely-positioned sprite, so the container collapsed to **zero height** and neither the real frames nor the fallback colour bars were ever visible. **Fix:** the filmstrip box is now re-declared as `position:absolute;inset:0;display:flex;…` (fills the strip edge-to-edge, clipped to the rounded corners) with the sprite as an `inset:0` child — and the sprite's `z-index:1` was removed so it paints *under* the kept/cut shading, playhead and IN/OUT handles exactly as the doc describes. **Second gap fixed:** the server filmstrip fallback could never run for files the browser cannot decode (camera Motion-JPEG AVI), because the strip effect bails on `!total` and `total` only came from the browser's decoder. The stage `<video>` now reports decode errors, and on error the editor probes the length via `/api/media/probe` (the same FFmpeg fallback the picker uses) so the trim handles and the server sprite work for those files too; `captureFilmstrip` also bails fast on a media error instead of waiting out its timeout. Front-end only (`src/MovieEditor.tsx`, `src/filmstrip.ts`, `src/styles.css`); build green.
- two movies back to back: do not start audio between the movies (during the transition). Previously the second film's original audio faded in across the handoff (afade-in over the incoming transition's length starting at the film's first frame) and the first film's audio faded out early; worse, the music bed leaked into the crossfade because the outgoing duck envelope ramped up while the incoming one ramped down (product ~25% mid-transition). **Now:** when two videos are adjacent, the outgoing film's sound runs at full level until the cut (no fade-out) and the incoming film's sound starts at full level with its first held frame after the transition (no fade-in) — nothing starts or lingers inside the transition; the music-bed duck for the outgoing film stays at zero through the transition and only releases when the next film's own audio starts (release = next start instead of hold end), so the multiplied envelopes can no longer leak. Movies surrounded by pictures keep their fades unchanged. Two new compose-level tests assert the exact chains (no afade on either movie chain, envelope release at starts[next]) and the photo-neighbour contrast — suite 306/306.
- better use of the detailed slide row's size (options doc: docs/detailed-row-density-options.md; package 0+1+2+3 chosen). **Found while measuring:** the row rendered 8 cells in a 7-track grid — the up/down/remove buttons wrapped onto an implicit second line under the checkbox and the movie-audio box (min-width 125px) overflowed its 80px track; a since-the-beginning layout bug and the main space waster. **New layout (5 tracks):** select · thumbnail · info · duration+transition · actions. **Ken Burns box smaller:** the 150px EFFECT column is gone entirely — the effect is now a motion chip on the thumbnail's bottom-left corner with short labels ("Zoom in", "Pan left", "Original"; full names stay in the bulk tool), clicking it opens a compact picker popover with all options. **Duration** moved into the transition cell as its first control (76px stepper; last slide shows duration + "End of story"). **Movie audio** became an inline select + hint inside the info column, rendered for videos only. **Settings chips** (second line, only when non-default): "Text hidden" restores the caption with one click; the trim chip shows the kept length and opens the trim editor. GL params/easing/reverse stay in the transition cell's summary line; inactive look/crop chips shrink to their icon. **Honesty fix:** the hardcoded fake "6000 × 4000 · JPG" meta is replaced by a real "photo"/"video" label. Rows drop from ~2 lines to one 82px line and the name/transition columns gain ~180px at 1280px screens; ≤1100px and ≤760px breakpoints rebuilt for the new cells. Frontend build green.
- in the compact view of the detailed slide list: add a preview symbol on each slide (bottom-right corner) and make drag & drop from the middle of the slide work for reordering. Every compact card now carries a round ZoomIn button in its bottom-right corner (same geometry as the delete button in the top-right; on title frames it sits one slot left so the text-frame pencil keeps its corner) which opens the per-slide preview lightbox — clicking the thumbnail itself still opens it too. Drag & drop reorder was rewritten to be reliable: the card's dragstart now carries a dataTransfer payload with `effectAllowed: move` (Firefox silently refuses to start a drag without a payload), and `MediaThumb`'s img/video elements get `draggable=false` so the picture can never hijack the gesture with its native image drag — grabbing the middle of the slide now drags the card, with the whole card as the drag ghost. The existing drop logic is untouched: dropping on another card moves the dragged slide there, and a multi-selection moves as one group.
- make the compact detailed slide list zoom go to 500% (was capped at 160%). The Compact thumbnail grid's zoom slider and its zoom-in button now stop at 5.0 instead of 1.6 (zoom-out unchanged at 60%), so `--compactSize` can scale thumbnails from 88 px up to 440 px columns. The compact slider was also widened from 72 px to 120 px so its 0.1 steps stay draggable across the much larger 0.6-5.0 range; the +/- buttons still nudge by 0.2 and the percentage readout rounds as before.
- implement Option B: VA-API hardware encoding (follow-up to the QSV/DS918+ findings in docs/hardware-transcoding-ds918plus.md). The DS918+'s Gen9 iGPU can never run h264_qsv (the image ships only the oneVPL runtime, Gen12+), but its H.264 encode hardware is reachable through VA-API's low-power VDENC entrypoint — confirmed on-device (vainfo lists VAEntrypointEncSliceLP only). **Backend:** new `Renderer.vaapi_encodable()` probe mirrors the QSV one (find first /dev/dri/renderD*, 12-frame test encode, tries `-low_power 1` first and remembers the working mode); warmed at startup, read non-blockingly by /api/health as `capabilities.vaapi`. New `select_encoder()` decides every render: `Auto · Quick Sync` walks QSV → VA-API → CPU, new explicit `Hardware · VAAPI` walks VA-API → CPU, `Intel Quick Sync`/`CPU · x264` unchanged; stored projects with the legacy Auto label get the new chain automatically. Hold and transition FFmpeg commands gain `-vaapi_device` + a `,hwupload` hop before `[vout]`; VA-API encode args carry bitrate/bufsize and `-low_power 1` only when the probe said the host needs it (no `-pix_fmt`, frames arrive as GPU surfaces); segment preparation deliberately stays on `libx264 -crf 18` quality intermediates; concat/final mux are stream-copy. Mid-render hardware failure retries the same composition on CPU (device, hwupload, -low_power stripped; -preset medium -pix_fmt yuv420p added) — a broken driver can never fail a job. **Frontend:** checklist line shows a green `Hardware encoding available · VAAPI` when the probe succeeds (replacing the warning only if QSV is also absent), Encoder dropdown gained `Hardware · VAAPI`, render-time estimates treat it as hardware speed. **Tests:** 10 new (probe off/nodes, low-power preference + memory, fallback to normal mode, error survival, capabilities without subprocess, auto chain, explicit degradation, full-compose argv carrying `-vaapi_device`/`hwupload`/`-low_power 1`, CPU retry argv) — suite 304/304. Net effect on the DS918+ after pulling: health reports `"quickSync": false, "vaapi": true` and Auto renders use the iGPU.
- in the picture editor - cut and drop popup window I do not see the original picture on the left, also check if cut and drop functionality is working, as I cannot drag a rectangle. the filter do work. · **Root cause found: a mount deadlock in the Cut & crop tab.** The whole crop stage (picture, crop frame, handles) is only rendered once the stage box is sized; the box is sized from the picture's intrinsic dimensions; and those dimensions were only reported by the media element's load event — which lived *inside* the stage that never rendered. Nothing could ever mount, so the left side stayed empty and there was no rectangle to drag, while the Filters tab (which renders its stage picture directly) kept working — exactly the reported symptoms. **Fix:** the intrinsic size is now measured off-DOM (`new Image()` for photos, a `preload="metadata"` probe element for movies) before the box needs it, with the visible media's own load handlers kept as a redundant second measurement. **Drag chain reviewed end-to-end while fixing:** pointerdown on the frame/handles stores the start rectangle, window-level pointermove/up do the math against the stage box's live rect (aspect presets honoured on corner drags with an aspect lock, minimum crop size clamped, never past the opposite edge), pointer-up publishes to the item, clicking outside the frame recentres it, Backspace undoes lasso points — all sound once the stage mounts. Requesting verification on the NAS after pulling this build.
- is it possible also to show the detailed settings of the selected to transition in the detailed slide list? · yes — implemented as the hybrid option (advice in `docs/transition-details-detailed-list.md`). **(1) Shared inspector bar:** the filmstrip's transition-inspector JSX was extracted into a `TransitionInspector` component and is now rendered in **both** views — above the overall timeline (as before) and **above the detailed slide list's rows** whenever transitions are selected: name chip, duration stepper, GL parameter sliders (when the selected transition is GL), easing select, reverse toggle and Clear, editing all selected transitions at once. **(2) Always-visible ⚙:** the per-row settings button in the transition cell no longer hides until a value is non-default — a plain Fade row now also offers easing/reverse/GL-params editing. **(3) At-a-glance summary:** a tiny line under the cell (e.g. `cubic · reverse · 3 params`, only when something is non-default) shows the detailed settings without opening anything. No backend involvement; build clean.
- make default setting for men burns effect "none" · the last remaining Ken Burns default is gone. New photos already entered the storyline with effect "None" (the 2026-09-03 fix), but the **PHOTO SELECTION dropdown in the bulk tools still pre-selected "Ken Burns · Zoom in"** with a static "Apply Ken Burns" button — one careless click applied motion to every photo. The dropdown now opens on **"None"**, and the button is labelled **"Apply effect"** with a tooltip saying what it applies and that "None" removes the Ken Burns motion (a handy reset). Randomize actions are unchanged: they pick a random Ken Burns deliberately, and "Randomize all" keeps randomizing effects as before.
- if text on slide is disable, completely hide all the setting for the text on slide (at the moment only the text inside the text box is crossed out). hide the text box and the text transition in the storyline and in the detailed list · **Storyline:** when "text on slide" is off, the slide's whole caption bar — text input, appear transition, timing handles, disappear transition — is no longer rendered in the text lane (it was a dashed, struck-through ghost before); the lane is simply empty. **Detailed slide list:** the eye toggle stays visible in its amber "hidden" state as the switch back on, but the text input, the appear/disappear transition chips and the "On picture / New frame" select are hidden completely; an open appear/disappear popover closes too (and can no longer be opened). The dead struck-through styling was removed. Re-enabling: the eye on the clip in the filmstrip (when the slide has text) or the eye in the detailed list restores the caption with its text and timing intact — nothing was deleted, only hidden.
- add option to select/deselect all slides in 1 click. make option available in "overall time line" en in "detailed slide list" · a shared **select-all control** now sits in both requested places: in the **OVERALL TIMELINE head** (between the title and the Lines/zoom controls) and in the **detailed slide list's column head** (a new first head cell, with the grid gaining a 20 px column so MEDIA stays aligned). One click selects every storyline item (photos, videos and text frames) or, when everything is already selected, clears the selection — the checkbox shows the state, the label flips All ↔ None, and while only part of the storyline is selected it shows the count (`7/12`) with the exact numbers on hover. Disabled (dimmed) when the storyline is empty. It drives the same `selectedIds` every bulk tool uses (Ken Burns, filters, move-to-position, "Randomize selected", delete), so the count is consistent everywhere; per-item checkboxes, shift-click ranges and transition-cell selections keep working unchanged.
- next to "Randomize all" transitions also provide new option to randomized transitions between selected slides "randomized selected" · new **"Randomize selected"** button directly next to "Randomize all" in the storyline bar. It randomizes only the transitions that lead **between neighbouring selected slides**: a transition belongs to the clip it leaves, so a pair counts only when the clip and its neighbour are both in the slide selection — a selection with gaps leaves the gaps' transitions untouched, and the last slide of the storyline never gets one. It draws from the same RANDOM SOURCE select and honours the "GL params" checkbox (fresh parameters per randomized GL transition when set), and the toast reports exactly what happened: `Randomized N transitions between M selected slides · <source>` (+ "· GL parameters randomized"). Clear messages guide the edge cases: fewer than two slides selected, or a non-adjacent selection with no shared transitions. The existing selection-"Random" in the bulk tools keeps working on the transition-cell selection — the two complement each other: slides-selection (this button) vs transition-selection (that one).
- let the user decide if the parameters of the gl transitions also need to be randomized when user wants to randomized all transitions · implemented with options in `docs/randomize-gl-params.md` (O1 + O4). **The decision:** a persisted **"GL params" checkbox** in the RANDOM SOURCE group of the bulk bar (localStorage, survives reloads; greyed for the xfade-only pool) governs **both** random actions — "Randomize all" and the selection "Random" in the bulk tools — and both confirm "+ GL parameters randomized" in the toast. Before this, both actions silently reset every GL pick's parameters to registry defaults. **The draw:** `randomGLParams()` in `src/transitionControls.tsx` reuses exactly the bounds the parameter sliders show (registry min/max/step, else the same derived ranges), draws numerics uniformly on the step grid, colours as `#rrggbb`, omits text params so defaults apply; each randomized GL transition gets its own independent set; the renderer is untouched (params already pass through). **Bonus (O4):** a **"GL params" button** next to the selection "Random" re-rolls only the parameters of the GL transitions already in the storyline (selection or all) without changing the transition names — "keep the plan, surprise me with the settings" — with a clear message when there is nothing to re-roll. Verified with a 300-draw simulation against the real registry (all numerics in bounds, colours well-formed, no invented names); frontend build clean. Options considered and recorded: folding the choice into the source dropdown (rejected: conflates two decisions), split-button popover (hidden state, covers one button only).
- is it possible to show a movie strip example / movie time line in the movie editor pop-up · yes — the editor's trim strip now shows **ten real frames of the movie** laid edge-to-edge under the existing kept/cut shading, playhead and IN/OUT handles, so the strip *is* the movie timeline you drag (options in `docs/movie-editor-filmstrip.md`; chosen: hybrid source + strip-background placement, 10 cells). **Source, hybrid:** the browser first grabs the frames itself — one hidden video seeks the ten slice centres and composites a sprite on a canvas, costing only the streamed bytes around the seek points; when the browser cannot decode the file (camera Motion-JPEG AVI and friends) the editor falls back to a **backend FFmpeg filmstrip**: `GET /api/media/filmstrip` renders one small cached JPEG (one FFmpeg run, ten fast `-ss` seeks + `hstack`, declared-muxer temp + atomic replace — the transition-preview lesson applied) cached on the config volume keyed by root+path+size+mtime+count+width, so it is generated once per file and regenerates when the file changes; only if both paths fail do the original colour bars stay (dimmed). Clicking anywhere on the strip still seeks exactly as before, and trimming never reshuffles the frames mid-drag (the strip always shows the whole file). **Tests:** `backend/tests/test_filmstrips.py` — 8 cases incl. command shape (ten `-ss` seeks, `hstack=inputs=10`, `-f mjpeg` on the `.part` temp), seek timestamps spanning the whole file, cache hit, mtime invalidation, refused missing/empty/non-video files, and probe-failure-leaves-nothing-cached, against ffmpeg/ffprobe stubs that keep the muxer guard; full suite 294/294 green, frontend build clean. Hover-scrub (YouTube-style floating frame from a bigger sprite) is documented as the natural later upgrade — it only needs more cells from the same machinery.
- give option if it is possible to use local file from device that is using the gui as well. · yes — implemented as an upload flow (advice + decisions in `docs/local-device-media.md`): the render happens on the NAS, so a local file is uploaded once and then behaves exactly like a mounted file. **Storage:** a dedicated `/uploads` volume (`compose.yaml`: `${UPLOADS_PATH:-./data/uploads}:/uploads` + `UPLOADS_DIR=/uploads`; without the env, dev/bare checkouts fall back to `<config>/uploads`), per-file cap `UPLOAD_MAX_MB` (default 4096 MB). **Backend:** new `backend/app/uploads.py` + `POST /api/media/upload` — filenames sanitised with the project-file rules and de-duplicated (`beach.jpg` → `beach-2.jpg`), extension allowlist (photos & movies), streamed to disk under a size cap, then **verified with ffprobe** (a text file renamed `.mp4` is rejected with the reason; rejected files never stay on disk); the `uploads` root joined `media_roots`, so browsing, streaming/thumbnails, cropdetect, probe and rendering accept uploaded files with zero pipeline changes. **GUI:** an *uploads* location plus an **"Upload from this device"** button in the media picker (native camera-roll picker on phones/tablets; the uploads listing refreshes when a batch finishes), **drag & drop** from the desktop onto the storyline (dashed overlay hint), and a bottom-right **upload tray** with per-file progress in MB, cancel per file and clear-on-finish — completed files are added to the storyline immediately through the same code path as mounted files. **Caveats documented:** HEIC is rejected with a clear reason (browsers cannot thumbnail it and FFmpeg cannot decode it — use iPhone "Most Compatible"), projects referencing `/uploads/…` are per-installation like `/photos/…`, and the app keeps its no-auth LAN posture (uploads are the first browser-write path, mitigated by volume isolation, allowlist, size cap and sanitising). **Tests:** `backend/tests/test_uploads.py` — 10 cases incl. sanitising, dedupe, cap, empty and probe-failure-leaves-no-trace against an ffprobe stub that refuses unknown files like the real binary; suite 286/286 green, frontend build clean. **Not yet (deliberate):** audio uploads for soundtracks, chunked/resumable movies, zip import, per-file delete from the uploads root.
- browse all effects does not show the examples of the transitions message "Preview could not be rendered", "0/191 cached" · root cause found and proven with a real FFmpeg binary: the preview cache wrote every example clip to a temporary name ending in `.part` (`fade.mp4.part`), and FFmpeg picks its output muxer from the file extension — `.part` matches none, so every one of the 191 renders failed at startup ("Unable to choose an output format for 'fade.mp4.part'") before encoding a single frame; the manifest recorded `failed` for all of them and `ensure()` refuses to retry failed entries, so even the gallery's "Render all N missing" button could never heal it. The tests never caught it because the stub FFmpeg fabricated output files whatever their name. **Fix:** the render command now declares the muxer explicitly (`-f mp4` — the remedy FFmpeg's own error message recommends, atomic temp-file replace kept), and `CACHE_VERSION` bumped 1→2 so every deployment forgets the poisoned `failed` records automatically and the gallery offers "Render all 191 missing" — one click rebuilds the whole catalogue with the fixed command. **Guarded:** the test stub now refuses muxer-less output names exactly like real FFmpeg (plus a guard test proving it), the command shape is asserted (`-f mp4` on the `.part` temp), and manifest-version invalidation has its own test; full suite 276/276 green. **GUI surfacing:** failed tiles in the picker and gallery carry a red `failed` flag whose tooltip shows the exact recorded FFmpeg error, the gallery detail panel prints "Preview could not be rendered: <reason>" for the focused transition, and both footers show an "⚠ N failed" counter with the last error on hover — this diagnosis would have been readable straight from the browser. Verified end-to-end against a real FFmpeg: clips that failed before now render, `failed` 191 → 0. Full write-up incl. reproduction: `docs/transition-preview-fix.md`.
- it should be possible to edit existing text frames. give options how to implement this and access from gui (e.g. right bottom symbol to call up the text frame editor, with the correct information) · the editor already handled existing frames correctly (opens with that frame's own text, font, colours A/B + colour-change transition, caption position and duration; Cancel restores the pre-edit values — only new frames are discarded) — what was missing was discoverable access, so the editor now has four visible ways in, all prefilled with the frame's current data: **(1)** a ✎ symbol in the **bottom-right corner of every text-frame card** — round pencil button in the compact grid, a green "✎ Edit" badge on the thumb in the detailed slide list (same spot as the 🔍 on filmstrip clips, mirroring the Filter/Crop badges photos already wear) and a ✎ on title clips in the overall timeline; each tooltip reads the frame's real data (`Edit text frame · "Wedding" · 6s`); **(2)** a small ✎ **inside the caption bar** of a title's text lane on the text timing strip, next to the appear/disappear handles; **(3)** the **story preview popup** no longer skips text frames: a title renders as the frame itself (background colours with the A→B change looping, caption at its position in the real font/weight/colour), ←/→ and the left/right click halves step through frames in storyline order, the counter includes them, and the header shows `TEXT FRAME` with an **Edit frame** button beside the movies' **Cut** — the editor opens stacked on top of the preview (same z-index treatment as the movie/look editors) and the preview underneath updates live while editing; **(4)** the labelled **Edit frame** button in the detailed list stays, now with a summarising tooltip, and the hidden double-click on a filmstrip title clip still works. Card bodies (compact grid, detailed list, filmstrip) now open the **preview** on click, exactly like photos and movies, so click no longer silently means edit; drag-to-move is untouched. Options considered and skipped for now: a right-click context menu (Edit/Duplicate/Delete) — a new interaction pattern; noted in `docs/text-frame-editing.md` together with the alternatives. Front-end only (`src/App.tsx`, `src/styles.css`): every access funnels through the one existing `setEditingTextFrame(id)` entry, no data-model or backend change.
- text frame popup window: better use of the available space, use the space below the picture, and keep the save/close/cancel buttons always reachable. The editor is now a fixed-height dialog (`max-height` capped to the viewport, flex column): the **header** (title + close ✕) and the **footer** (Reset position / Cancel / Save) are pinned and the middle area scrolls, so the three buttons can never scroll out of reach — previously the tall sidebar pushed the footer off-screen. The preview canvas no longer scrolls away in the default layout either: it stays pinned (sticky) at the top of its column while the controls scroll. A new **layout toggle in the header** — **Sidebar | Below** — offers the GUI option to use the space better (advice in `docs/text-frame-editor-layout.md`): **Sidebar** (default) keeps the controls in a widened right column; **Below** stretches the preview across the full width and reflows the controls into a responsive multi-column grid **in the space beneath the picture**, with the colour transition / animation sections spanning the full width. The choice is remembered in localStorage. Front-end only (`src/App.tsx`, `src/styles.css`); build green.

2026-09-06
- "load project" and "save project" button should call up browse popup so user can select path and filename where to save/load · both buttons now open a picker built on the same browse dialog the Output pane already uses. **Save project** asks where the file goes: the volume (`/output` — the only writable mount; `/photos`, `/videos` and `/music` are listed greyed out and marked *read-only*, so it is obvious why they cannot be chosen), then the folder (the `/output` root became browsable for this — until now only the media mounts could be opened, and missing folders are created on save), then the filename, shown as `Portugal summer` + `.slideshow.json` so the name comes from the project while the type stays fixed. A destination line reads `→ /output/trip/Portugal summer.slideshow.json` while you type, and if that file is already there the row turns into **File exists — replace it?** with a *Replace file* button instead of overwriting quietly (the backend answers 409 `project_exists` with the path — the same handshake the render uses for an existing MP4). Saving writes the file **and** the SQLite row, because the database is what restores the editor after a refresh, feeds autosave, keeps revisions and drives the render queue, while the file is a portable copy you can back up or hand to somebody else: the notification says `Project saved to /output/trip/… · and to SQLite`, or says honestly when the file is there but SQLite needs another save. The last destination is remembered, so saving twice in a row is one click. **Load project** gained a second tab: *Saved in SQLite* (unchanged, with the per-row trash can and *Delete all*) and *Browse files*, which lists project files on all four mounts — folders plus `.slideshow.json` (and plain `.json`, so a file renamed by hand still opens) cards with the project name, size and date — and opens one with a click. Loading a file runs the snapshot through the same code path a database row uses and then stores it as a **fresh** row, since the file is a copy rather than the project being edited. Writes are atomic (a temporary file in the destination folder + `os.replace`), so the NAS never holds a half-written project, and the JSON is pretty-printed and keeps media paths as `/photos/…` UI paths so a project file is portable between installations. Nothing outside the mounts can be reached: a filename keeps only its last component (`../../evil` → `evil.slideshow.json` inside the chosen folder, `/etc/passwd` → `passwd.slideshow.json`), illegal characters become a dash, edge dots and dashes are trimmed, the stem is capped at 80 characters, `..` in the folder is refused with 400, saving to a read-only mount with 403, and a file that is not a project (wrong extension, empty, broken JSON, no media list, or over 32 MB) is reported as *not a project file* rather than opened. New `backend/app/project_files.py` + `GET`/`POST /api/project-files` + a `projects=true` flag on `/api/media/browse`; browser half in `src/projectFiles.ts` / `src/ProjectFileBrowser.tsx`. The filename rules exist on both sides and are mirrored statement for statement — one of the 34 new backend tests reads `src/projectFiles.ts` and fails if the two ever disagree (`docs/project-files.md`).
- in output pane the filename should be the same as the project name on the top (and visa versa) · they are one name now: typing in the project name at the top renames the file in the Output pane, and typing in the Output pane's **Filename** renames the project — the field says `same as the project name` so the link is visible. A project name is also the caption on your pictures, so it stays free text (accents, commas, an ampersand, a colon); only the twin that reaches the disk goes through `safeFilename()` in the new `src/projectName.ts`, which replaces the characters no filesystem accepts (`\ / : * ? " < > |` and control characters) with a dash, drops edge dots, spaces and dashes (Windows removes them silently, which would make the saved file impossible to find) and caps the name at 80 characters. A name that is already filename-safe comes out character for character identical, so both fields show the same text. The filename is settled on blur (sanitising on every keystroke would swallow a colon mid-word) **and** sanitised again in the saved snapshot, so a render started straight after typing can never be handed a name the filesystem would reject; the backend keeps taking `Path(filename).stem`, so a stray separator cannot leave the output folder either. Loading an older project: a filename this app invented itself (`slideshow`, `movie`, `Portugal-summer`, `Untitled`, empty) now inherits the project name — that was the real annoyance — while a filename you chose yourself is kept, with a one-line note in the Output pane saying the first edit links them again. "New project" starts as `Untitled` / `Untitled.mp4` and a fresh editor as `Portugal summer` / `Portugal summer.mp4`.
- on the picture preview popup add options to cut and crop parts of the picture · built as you chose: **all four** cutting tools, user-selectable, in a **second tab** of the *Edit picture* popup (**Filters & effects** | **Cut & crop**), for **photos and movies**, and the cropped picture shows **everywhere** — storyline, compact grid, detailed slide list, filmstrip, lightbox, slideshow Preview and the MP4 (`docs/picture-crop.md`). The tools: a **crop frame** with eight handles (drag it anywhere, click outside to recentre, aspect presets Free / Original / Frame 16:9 / 16:9 / 4:3 / 3:2 / 1:1 / 9:16 that keep the centre), **straighten** ±15° with the picture zooming so no turned corner ever shows and a rule-of-thirds grid, **cut out** — click a polygon around a person or object, drag the points, Backspace undoes, and the hole is filled with a blurred copy of the same picture with an adjustable feather — and **black bars**, one click that lets FFmpeg's `cropdetect` measure the real file and propose the rectangle. Under the tools a 16:9 "In the slideshow frame" preview shows the result exactly as the render frames it: the cropped picture over a blurred, darkened copy of itself. Nothing is written to your files: a cut is one optional `crop` value on the media item (`rect` fractions, `degrees`, `lasso` polygon, `feather`), stored with the project like `rotation` and the picture looks, so the read-only `/photos` and `/videos` mounts stay untouched and **Reset crop** really restores the original. The same numbers drive both sides — canvas and CSS in the browser (`src/pictureCrop.ts`), FFmpeg filters in `backend/app/picture_crop.py`, inserted **before** the frame fit so the letterbox backdrop, Ken Burns, the picture look and the caption all see the cropped picture. Straightening and cropping are a single resample (`rotate` keeps the canvas, one even-truncated `crop` takes the inscribed rectangle), the inscribed-rectangle formula is identical on both sides and is tested against a brute-force geometric search and against the FFmpeg expressions the module actually emits (evaluated at four source sizes, within 2 px, always even, only `iw`/`ih` — no probing). The cut-out becomes a 512 px greyscale PGM mask fed in as a bounded still stream and composited with `alphamerge` + `overlay` (not `maskedmerge`, which corrupts chroma on yuv420p), with the blurred fill made on a 640 px copy for speed. Thumbnails wear the crop through one small cached canvas copy per clip (360 / 720 / 1600 px tiers with 12 / 8 / 24 MB budgets); a **playing** movie cannot be repainted, so it wears a live CSS sprite instead — the window box gets the crop's aspect and the video inside is oversized and offset until the rectangle lines up, straightening included, at full resolution. Crop comes first and the filter second everywhere, so a cropped + filtered clip previews and renders in that order. Known limits, stated in the editor: the cut-out hole shows on a movie's thumbnail, in the result preview and in the render but not on the *playing* stage, the browser's fill is a downscaled copy rather than a real Gaussian blur (Safari has no `ctx.filter`), and `cropdetect` only finds near-black borders — its proposal is never applied until you click **Use this crop**. 69 new backend tests (parity, geometry, masks, graph, cropdetect, renderer ordering, endpoint); a full-frame crop with nothing straightened emits no filter at all, so untouched projects render byte-identically.
- on the picture preview popup add options to edit / change the pictures by adding effect and filters (https://www.photofilters.com/), for example: make picture black and white · advice first in `docs/picture-filters.md`, then built as you chose: a **Filters** button in the picture preview opens a stacked *Edit picture* popup (the movie Cut/Crop pattern) with 19 looks in five groups — Mono / Noir / Silver · Vivid / Faded / Warm / Cool · Sepia / Vintage / Polaroid / Sunset / Cinema / Duotone / Infrared · Soft focus / Vignette / Sharpen / Pixelate / Negative, plus Original. Every chip is a live thumbnail of *this* picture (one small canvas copy feeds them all, so a 24 MP photo is not decoded 19 times), each preset has an intensity slider (0-100 %) and six manual sliders sit underneath (brightness, contrast, saturation, warmth, vignette, softness); holding **Space** compares against the original. Nothing is written to your files: the look is three values (`filter`, `filterAmount`, `filterAdjust`) on the media item, so the read-only `/photos` and `/videos` mounts stay untouched and every filter can be reset. The same numbers drive both sides — CSS in the browser (`src/pictureFilters.ts`) and an FFmpeg chain in `backend/app/picture_filters.py`, inserted after the Ken Burns zoom and before the caption so the text stays crisp — which means the MP4, the low-res preview and the accurate transition preview all match (131 looks compared value-by-value between the two implementations: identical; 35 new backend tests). The look also shows on the storyline / grid / detailed-list thumbnails and in the slideshow Preview, the lightbox button reads `Mono · 80 %` when a picture is filtered, the detailed slide list has its own per-picture Filters chip, and the PHOTO SELECTION pane can apply a filter to the selection (or to every photo and movie when nothing is selected). Movies are filtered too. Known limits: a movie's stage keeps playing the real file, so Pixelate shows in its chip and in the render but not on that stage, and Sharpen previews as a small contrast bump because CSS has no sharpen — both are stated in the editor. Space compares with the original on pictures; movies get a **Show original** button because Space belongs to their player.
- on the picture preview popup move the next / previous buttons inside the picture and make the active area bigger (complete right side of picture: go to next; left side of the picture: go to previous) · the arrows now sit on the picture itself and each half of it is one big button: left half = previous, right half = next (hovering darkens that half so you can see what you are about to click). Movies keep their middle column and the bottom 56 px free, so the native video controls and click-to-pause keep working; audio previews have no picture and no overlay. The ← / → keys, the position badge, rotate / cut / delete in the header are unchanged.
- for the time ruler indicate the time in hour:minutes:seconds (h:mm:ss) instead of only seconds · new `formatTimecode()` in `src/time.ts`; the ruler below every storyline row now prints its ticks, the row-end badge and the soundtrack length as h:mm:ss (hovering a tick still shows the exact number of seconds). The zoom badge moved just below the middle tick so the longer timecodes are never covered, and the last tick only draws its mark because the badge next to it already shows that time.

2026-09-05
- add possibility to enter a default time for all slides (put it net to "transition default") · "Slide default" stepper + "Apply to all" in the bulk bar; used for every new photo/text frame, saved with the project; videos keep their native length
- add favicon
- add enable/disable function for text on picture. advise on gui options for storyline and list with photos (see docs/text-on-picture-toggle.md)
- add cut and crop function for movies (same functionality as for the soundtracks)
- show transition symbol also in the detailed slide list (same as storyline)
- in detailed slide list make box for effect smaller (fit to largest text)
- advise on better gui for the selection of the transition in the detailed slide list as the list is now too long
- make new popup window to show small examples of all possible transitions. remember / save the examples so you only need to generate them 1 time. give options for gui
- move the complete pane with "PHOTO SELECTION - All photos" and "TRANSITION DEFAULT" just above the storyline (instead of below the storyline)
- include "random text transition" button in "PHOTO SELECTION - All photos" pane
- in project header near the "load project", "clear all", "save project" buttons give also indication if generation is ongoing (including progress and estimated time to finish)
- in generation and output pane put "estimated time to generate", estimated file size, ESTIMATED TOTAL SLIDESHOW TIME
- Transition preview popup do not show the "quick preview", only the "ACCURATE FFMPEG · 360P", and only show the transition (so if transition duration is 5 sec, the example clip should be 5 seconds)
- also give different symbols for the GL transitions.

2026-09-04
- in SAVED IN SQLITE popup, provide a button per entry to delete that entry, also 1 button to delete all.
- advise if we can use gt transitions (https://github.com/scriptituk/xfade-easing#ported-glsl-transitions and https://gl-transitions.com/) to add more transitions. first give options how to implement and what are the different options. goal is to split the final transitions in 2 main groups: 1- based on xfade (these are the current transitions, no change) and 2- GL transitions (these new transitions). I like to have as many transitions as possible (for both groups), so also check if we already have all xfade transitions (give an overview, before implementing the new ones).

2026-09-03
- in photo preview popup window provide functionality to rotate the photo +90 and -90 degrees. this new orientation should also be used in final slideshow result
- in audio preview add possibility to fast forward / reverse the audio track, preferable with drag and drop on a time bar. give options before implementation
- at the end of the slideshow (last photo) make sure the audio is fade out. fade out time to be set by the user via soundtracks pane
- for the individual soundtracks add possibility that user can cut and crop the audio file and add options to fade in and fade out. soundtrack edit to be done in a new popup window.
  keep in mind that total estimate time for tha audio will only user the real audio time and not the total track time. give options for gui and to call up the new popup.
- improvement for Text frame editor: for the background colour on the text frames add possibility to define 2 different colours and to use the existing transitions to go from the first to the second colour. give options for gui.
- add more different fonts for the default text style and text frame. give options and advise which fonts to add.
- in the main header between "storyline" and "soundtrack" add "transitions" to jump to the bottom of the storyline
- add option to normalize the overall audio output in case there are multiple soundtrack but they do not have the same output level. give options for gui.
- disable ken burn effect by default 
- cancel of adding a text frame still adds a text frame, this should be only by save
- add possibility to quickly push a selected photo to a specific place in the storyline. give option for gui.
