"""The second collage interface has to be *mounted* like a popup, not just rendered like one.

Reported from the app: switching to the new editor "shows the main screen and plays the preview on top
of it, no way to go back or change anything". The cause was not React and not the layout — `CollageEditorV2`
wrapped its panel in `<div className="modal-overlay">`, a class name that appears nowhere in the
stylesheet. So the popup was an ordinary block at the end of the document: nothing took it out of the
flow, nothing covered the story screen behind it, nothing gave it a stacking order (which is why the
always-playing preview painted over it), and the header holding the way out scrolled away with the page.

Every other popup in the app goes through `PopupBackdrop` (`src/layers.tsx`), which is the one place that
knows what a dialog sits on: `.modal-backdrop` (`position:fixed;inset:0`, the blurred scrim,
`display:grid;place-items:center`), a z-index allocated by `useLayer()`, and Escape bound to dismiss.

These tests are structural because the failure is structural: a class that CSS does not define compiles,
type-checks and builds perfectly. `tsc -b` and `npm run build` were both green while the editor was
unusable, so the only thing that could have caught it is a test that reads the stylesheet.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (REPO / rel).read_text()


def code_only(source: str) -> str:
    """The file with its comments removed.

    Needed because a fix this small is best explained *in* the source, and an assertion that scans raw
    text would read that explanation as markup: the test that forbids `modal-overlay` failed on the
    comment recording that `modal-overlay` used to be there. Prose is not a usage.
    """
    source = re.sub(r"/\*[\s\S]*?\*/", " ", source)
    return "\n".join(re.sub(r"(?<!:)//[^\n]*", " ", line) for line in source.split("\n"))


def class_tokens(source: str) -> set[str]:
    """Every class name a `className` attribute sets statically.

    `${…}` blocks are dropped: those hold runtime conditions, and the literal parts around them
    (`btn ghost small${open ? ' open' : ''}`) are what CSS has to have a rule for.
    """
    found: set[str] = set()
    for raw in re.findall(r'className=(?:"([^"]*)"|\{`([^`]*)`\}|\{"([^"]*)"\})', source):
        text = next((r for r in raw if r), "")
        text = re.sub(r"\$\{[^}]*\}", " ", text)
        found.update(word for word in text.split() if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", word))
    return found


def styled_as_block(css: str, name: str) -> bool:
    """True when some rule's selector *ends* in `.name` — the class itself is styled, not merely
    mentioned as somebody's ancestor. `.cv2-cap-mat img{…}` paints a descendant, so a fence that
    counts that as a rule for the mat lets a renamed selector slip through unnoticed.
    """
    # `([^{}]+)\{` hands back the selector without its brace, so the end of the string counts too.
    head = r"(?:^|[,}\s])\." + re.escape(name) + r"\s*(?:[,{]|$)"
    return any(re.search(head, sel.strip()) for sel in re.findall(r"([^{}]+)\{", css))


def defined_classes(css: str) -> set[str]:
    return set(re.findall(r"\.([A-Za-z][A-Za-z0-9_-]*)", css))


class SecondEditorMountTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.v2 = _read("src/CollageEditorV2.tsx")
        cls.code = code_only(cls.v2)
        cls.css = _read("src/styles.css")
        cls.layers = _read("src/layers.tsx")

    def test_it_uses_the_shared_backdrop_rather_than_an_invented_wrapper(self) -> None:
        self.assertIn("import { PopupBackdrop } from './layers'", self.code)
        self.assertIn("<PopupBackdrop className={`dark-backdrop${stacked ? ' stacked' : ''}`} onDismiss={onClose}",
                      self.code, "the same scrim the shipped collage editor uses, and `stacked` still means something")
        for ghost in ("modal-overlay", "modal-head-actions", "btn primary"):
            self.assertNotIn(ghost, self.code, f"`{ghost}` is a class no stylesheet defines — it must not be *used*")

    def test_a_click_inside_does_not_dismiss_the_popup(self) -> None:
        """`PopupBackdrop` dismisses on any mousedown that reaches it — the panel has to stop the
        propagation, or dragging a timing lane past the edge would close the editor and lose the edit."""
        self.assertRegex(self.code, r'className="frame-editor collage-editor collage-v2"[\s\S]{0,200}onMouseDown=\{event => event\.stopPropagation\(\)\}')

    def test_the_backdrop_actually_positions_layers_and_escapes(self) -> None:
        """The class names are only worth asserting if the stylesheet really does the work. A popup
        whose wrapper exists but positions nothing is exactly the bug this file is about."""
        self.assertRegex(self.css, r"\.modal-backdrop\{[^}]*position:fixed[^}]*inset:0")
        self.assertRegex(self.css, r"\.modal-backdrop\{[^}]*place-items:center")
        # the *effect* of the rule, not just its name: `stacked` means a popup opened over the story
        # preview paints above one that is not. (`PopupBackdrop` also passes an inline z-index from
        # `useLayer()`, which wins for the popups that use it — so the class is belt-and-braces here,
        # and asserting the selector exists alone would pass on a rule that did nothing.)
        self.assertRegex(self.css, r"\.modal-backdrop\.stacked\{[^}]*z-index:\s*(\d+)\}")
        base = int(re.search(r"\.modal-backdrop\{[^}]*z-index:\s*(\d+)", self.css).group(1))
        stacked = int(re.search(r"\.modal-backdrop\.stacked\{[^}]*z-index:\s*(\d+)", self.css).group(1))
        self.assertGreater(stacked, base, "a stacked popup has to sit above a plain one")
        self.assertRegex(self.css, r"\.dark-backdrop\{[^}]*background:")
        self.assertIn("useEscapeToClose(layer, onDismiss)", self.layers)
        self.assertRegex(self.layers, r"zIndex: layer")

    def test_the_way_out_is_reachable_and_styled(self) -> None:
        """Three of V2's own hooks were also undefined (`modal-overlay`, `modal-head-actions`,
        `btn primary`) — the last one meant Apply rendered as a plain button. All three now use the
        classes the rest of the app already has. The way across is now a group in both headers
        (`LookAcrossTest`), so this asserts the route exists rather than its old wording."""
        self.assertIn("onSwitchEditor", self.code, "there has to be a route back, not just in")
        self.assertIn('className="frame-head-actions"', self.code)
        self.assertIn('className="btn dark small" onClick={onSave}', self.code)


class GhostClassTest(unittest.TestCase):
    """A class no stylesheet defines is not an unstyled detail — it is markup that promises something
    the page never delivers. Scoped to the second editor, which is where it bit; the older files still
    carry ~25 inert hooks of their own, and this test does not pretend otherwise."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.defined = defined_classes(_read("src/styles.css"))
        cls.used = class_tokens(code_only(_read("src/CollageEditorV2.tsx")))

    def test_every_class_the_second_editor_sets_has_a_rule(self) -> None:
        ghost = sorted(t for t in self.used if t not in self.defined)
        self.assertEqual(ghost, [], f"classes used with no CSS rule: {ghost}")

    def test_the_wrapper_classes_the_app_positions_popups_with_are_all_defined(self) -> None:
        for name in ("modal-backdrop", "dark-backdrop", "frame-editor", "transition-browser"):
            self.assertIn(name, self.defined, f"{name} must exist: pickers rely on it to be a real overlay")


class SharedLookFeelTest(unittest.TestCase):
    """The second interface was written as a *separate product*: its own header, its own section
    buttons, its own text-only layout picker, its own light palette — so every window and button in it
    read differently from the rest of the application. These tests are the anti-drift fence for that.
    They are source-level on purpose: what is being asserted is which components and classes the popup
    reuses, and no renderer or type-checker looks at that."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.v2 = code_only(_read("src/CollageEditorV2.tsx"))
        cls.app = code_only(_read("src/App.tsx"))
        cls.css = _read("src/styles.css")

    def test_the_window_is_the_apps_frame(self) -> None:
        for hook in ('className="preview-top"', 'className="frame-editor-body"', 'className="frame-left"',
                     'className="frame-canvas"', "<aside>", 'className="modal-foot"'):
            self.assertIn(hook, self.v2, f"{hook} is how every other frame editor builds its window")
        self.assertNotIn("modal-head", self.v2, ".modal-head belongs to the browser popups, not frame editors")

    def test_the_preview_is_a_pane_and_not_the_whole_window(self) -> None:
        """`aspect-ratio:16/9` + `max-height` is what makes the stage a pane *inside* the popup. The
        first version sized nothing, so the stage filled its column and looked like a second window."""
        self.assertRegex(self.css, r"\.frame-canvas\{[^}]*aspect-ratio:16/9")
        self.assertRegex(self.css, r"\.frame-canvas\{[^}]*max-height:")
        self.assertRegex(self.css, r"\.frame-editor-body\{[^}]*display:grid[^}]*grid-template-columns:")
        self.assertRegex(self.css, r"\.frame-editor aside\{[^}]*overflow-y:auto")

    def test_sections_are_the_shared_group_control(self) -> None:
        self.assertIn("CollageGroupHead", self.v2)
        self.assertIn("className={`collage-choices-group${open[id] ? '' : ' closed'}`}", self.v2)
        for invented in ("cv2-head", "cv2-group", "cv2-body"):
            self.assertNotIn(invented, self.v2, f"{invented} was this file's own section chrome")

    def test_the_arrangement_picker_shows_the_example_pictures(self) -> None:
        """The picker renders `CollageArrangementThumb` per layout *and* per template, grouped by
        family — the shipped popup's markup. Listing `COLLAGE_LAYOUTS_ALL` as text buttons labels a
        layout without ever showing one, which is the thing the person asks a picker to do."""
        self.assertIn("import { CollageArrangementThumb } from './CollageArrangementThumb'", self.v2)
        for hook in ('className="collage-arrangements"', 'className="collage-arrangement-family"',
                     'className="collage-choices collage-arrangement-thumbs"', "ARRANGEMENT_FAMILIES.map",
                     "COLLAGE_LAYOUTS.map", "COLLAGE_TEMPLATES.filter"):
            self.assertIn(hook, self.v2, hook)
        self.assertIn("<CollageArrangementThumb spec={spec} layout={l.id} photoCount={photos.length} />", self.v2)
        self.assertIn('<CollageArrangementThumb spec={spec} layout="template" template={t} photoCount={photos.length} />', self.v2)

    def test_switching_arrangement_keeps_the_engines_promises(self) -> None:
        """`free` has to be seeded from what is on screen and `template` has to carry a template id —
        both are in the shipped popup's `goLayout`, and a second editor that writes `{ layout: id }`
        plainly loses them (free shows nothing, template falls back)."""
        self.assertIn("freeFromDisplayed(from, 16 / 9, true)", self.v2)
        self.assertIn("template: templateId || spec.template || 'quad'", self.v2)

    def test_choice_rows_are_the_apps_choice_buttons(self) -> None:
        self.assertGreaterEqual(self.v2.count('className="collage-choices"'), 4, "choice rows reuse the shared row")
        self.assertNotIn("cv2-cards", self.v2)
        self.assertIn("? 'active' : ''", self.v2, "the shared `active` state, not a bespoke `on`")
        # …and not merely *present*: one bespoke state left in the file is one button that stops
        # highlighting when the app's own rule asks for `.active`. (The strip's chips keep ` on`, which
        # is a different selector — `.cv2-chip.on` — and the leading space tells them apart.)
        self.assertNotIn("? 'on' : ''", self.v2, "a choice button still using this file's own state class")

    def test_the_second_interface_does_not_bring_its_own_palette(self) -> None:
        """The old block was a light island — `#fff`, `var(--line)` (#deddd7), `#e7e8e2` — inside a
        frame that is `#1e211d`/`color:#fff`, which is exactly why its buttons looked foreign. Every
        remaining rule of its own now has to speak the popup's dark tokens."""
        # A light *surface* is the violation. `color:#fff` is not one: the app's own
        # `.frame-editor aside textarea` sets `background:#20231f;color:#fff`, so white ink on the
        # popup's dark control ground is the convention this block now follows.
        light = ("background:#fff", "#fdfdfb", "#f7f8f4", "#f7f9f3", "#f4f5f0", "#f0f1ec", "#f6f6f2",
                 "#f5f6f1", "var(--line)", "#e7e8e2", "#ebece6", "#dcddd7", "#dfe2d9", "#e9eae4",
                 "#e6efd9", "#b9bfb0")
        offenders = {}
        for m in re.finditer(r"([^{}]*cv2[^{}]*)\{([^}]*)\}", self.css):
            bad = [tok for tok in light if tok in m.group(2)]
            if bad:
                offenders[m.group(1).strip()[:52]] = bad
        self.assertEqual(offenders, {}, f"light-theme leftovers in the second interface's CSS: {offenders}")
        self.assertIn("#494e45", self.css.split(".cv2-chip{")[1][:200], "the popup's own border token")


class DeadOwnRuleTest(unittest.TestCase):
    """The other direction of the ghost-class rule: a class the stylesheet still styles but nothing
    renders is a rule that will be read as live by the next person to edit this popup."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.code = code_only(_read("src/CollageEditorV2.tsx"))
        cls.css = _read("src/styles.css")
        cls.app = code_only(_read("src/App.tsx"))

    def test_every_rule_of_its_own_styles_something_it_renders(self) -> None:
        orphans = []
        for m in re.finditer(r"([^{};]+)\{[^}]*\}", self.css):
            for tok in set(re.findall(r"cv2-[a-z-]+", m.group(1))):
                if tok not in self.code:
                    orphans.append(f"{tok} (in `{m.group(1).strip()[:48]}`)")
        self.assertEqual(sorted(set(orphans)), [], f"CSS rules for classes the editor no longer renders: {sorted(set(orphans))}")

    def test_the_shared_classes_it_relies_on_are_still_the_apps(self) -> None:
        for sel in (".collage-choices-group{", ".collage-group-head{", ".collage-arrangements{",
                    ".frame-editor-body{", ".preview-top{", ".frame-canvas{"):
            self.assertIn(sel, self.css, f"{sel} is the shared rule this popup depends on")
        for name in ("export const COLLAGE_LAYOUTS", "export const ARRANGEMENT_FAMILIES", "export function CollageGroupHead"):
            self.assertIn(name, self.app, f"{name} must stay exported for the second editor to reuse it")



class CaptionAndLegendTest(unittest.TestCase):
    """Three more reports from someone who used the second interface:

    * *"the button to switch from old to new interface is now completely gone"* — the markup was there
      and the header it lives in was eating it;
    * *"the colour legend below the bars is missing"* — fourteen rows of green, gold and hatched bars
      with nothing anywhere saying what those paints mean;
    * *"typing text one letter at a time, the text should stay and all style and colour options"* —
      the caption field dropped focus after every character and offered one third of the caption model.

    The follow-up round took two of these answers back out again — the six-swatch colour key and the
    caption's example card, both of which cost the settings column space they were not worth — and
    fixed two more things: a lock that could be closed but never opened, and a caption model whose
    vertical placement was hard-wired to the band under the picture. `place` (bottom / top / center)
    is now a field in both engines, and the tests below are fenced to keep the removed markup out.

    The focus bug is the instructive one: React identifies an element by the *function* that renders it,
    and `Section` used to be declared inside `CollageEditorV2`. A new function object each render meant a
    new component type, so typing a character unmounted and rebuilt the whole panel — input, caret and
    all. No type-checker, build or render test can see that; the shape of the file is the bug. So these
    fences are about shape, and they are proven with the same mutation batteries the rest of the file is.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.v2 = code_only(_read("src/CollageEditorV2.tsx"))
        cls.app = code_only(_read("src/App.tsx"))
        cls.app_raw = _read("src/App.tsx")
        cls.core = _read("src/collageCore.ts")
        cls.css = _read("src/styles.css")
        cls.bars = code_only(_read("src/CollageTimingBars.tsx"))

    # ------------------------------------------------------------- the way across (still)
    def test_the_switch_is_not_eaten_by_its_own_header(self) -> None:
        """`.preview-top>div` right-aligns and *stacks* its children — inherited from headers whose
        groups hold one 14px icon. The editor switch is a group with words in it, and it shares the row
        with the arrangement toggle and the close button, so the column grew past the header's fixed
        60px and `overflow:hidden` clipped it away. A rule that fixes the stacking is only a fix if it
        wins the tie, so this asserts the cascade order as well as the declaration."""
        self.assertRegex(self.css, r"\.preview-top>div\{[^}]*flex-direction:column")
        self.assertRegex(self.css, r"\.preview-top\{height:60px")          # a fixed-height header
        self.assertRegex(self.css, r"\.frame-editor\{[^}]*overflow:hidden")  # which clips what spills out of it
        self.assertRegex(self.css, r"\.frame-head-actions\{flex-direction:row")
        self.assertLess(self.css.index(".preview-top>div{"), self.css.index(".frame-head-actions{flex-direction:row"),
                        "the row rule has to come after the column rule or the tie is broken the wrong way")
        # both popup mounts hand the callback down, or the group is not rendered at all
        for want in ("onSwitchEditor={() => setCollageEditorV2(false)}", "onSwitchEditor={() => setCollageEditorV2(true)}"):
            self.assertIn(want, self.app_raw, f"one of the two editors lost its way across: {want}")

    def test_the_narrow_rule_drops_icons_not_names(self) -> None:
        """Below 760px the arrangement toggle may safely shrink to its icons — they are little pictures
        of layouts. The editor switch may not: "Original" and "Bars" are not guessable from a square and
        a line, which is how the way back to the old interface stops being found."""
        self.assertIn(".frame-layout-toggle span{display:none", self.css)
        self.assertRegex(self.css, r"\.frame-layout-toggle\.editor-switch span\{display:inline")
        self.assertLess(self.css.index(".frame-layout-toggle span{display:none"),
                        self.css.index(".frame-layout-toggle.editor-switch span{display:inline"),
                        "the exemption has to come after the rule it exempts")

    # ------------------------------------------------------------- typing into a caption
    def test_nothing_is_declared_inside_the_popup_body(self) -> None:
        body = self.v2[self.v2.index("export function CollageEditorV2("):]
        local = sorted(set(re.findall(r"\n[ \t]{2,}const ([A-Z][A-Za-z0-9]*) *= *[(<]", body)))
        self.assertEqual(local, [], f"component(s) declared inside the render body — every keystroke "
                                    f"remounts their subtree and the input loses focus: {local}")
        self.assertRegex(self.v2, r"\nfunction Section\(")
        # the group's open/closed state is passed in, not closed over: that is what lets it be hoisted
        self.assertEqual(self.v2.count("<Section open={open} onToggle={toggleSection}"), self.v2.count("<Section "))
        self.assertRegex(self.v2, r"function Section\(\{ id, title, hint, open, onToggle, children \}")

    def test_the_caption_field_keeps_every_character_typed(self) -> None:
        """`photoCaption()` applies the render's whitespace rule (collapse runs, trim). Read the field's
        value through it and typing a space is undone by React before it lands — so the text half is
        written and read raw, and only an empty line means "no caption"."""
        self.assertIn("value={captionText(lead)}", self.v2)
        self.assertIn("onChange={event => setCaptionText(lead, event.target.value)}", self.v2)
        self.assertNotIn("value={photoCaption(spec, lead)?.text ?? ''}", self.v2)
        self.assertRegex(self.v2, r"const captionText = \(index: number\) => \{\s*const raw = photos\[index\]\?\.caption")
        self.assertIn("typeof raw === 'string' ? raw : raw?.text ?? ''", self.v2)
        self.assertIn("setField(index, 'caption', text.trim() ? { ...(own ?? ({} as CollageCaptionFull)), text } : undefined)", self.v2)
        # a caption is a real object in this model — one line of text with a look of its own
        self.assertIn("<textarea rows={2}", self.v2)

    def test_every_part_of_the_caption_model_has_a_control(self) -> None:
        """`CollageCaption` is exactly these six fields. A field with no control is a field only the
        old popup can set, which is the whole complaint."""
        writes = {
            "text": "setCaptionText(lead, event.target.value)",
            "size": "setCaption(lead, { size: Number(event.target.value) })",
            "color": "setCaption(lead, { color })",
            "style": "setCaption(lead, { style })",
            "align": "setCaption(lead, { align })",
            "font": "setCaption(lead, { font: family })",
            "place": "setCaption(lead, { place: value })",
        }
        for field, needle in writes.items():
            self.assertIn(needle, self.v2, f"the caption's {field} cannot be set in the new interface")
        self.assertIn("setCaption(lead, { font: undefined })", self.v2, "an override must be undoable")
        self.assertIn("setCaption(lead, { size: CAPTION_DEFAULTS.size })", self.v2)
        for word in ("plain", "outline", "band"):
            self.assertIn(word, self.v2)
        self.assertIn("(['left', 'center', 'right'] as const).map(align", self.v2)
        self.assertIn("(['plain', 'outline', 'band'] as const).map(style", self.v2)
        # the three places come from the core's own tuple, not from a list this file invented
        self.assertIn("Array<[typeof CAPTION_PLACES[number], string, string]>", self.v2)
        for chip in ("['top', 'top'", "['center', 'center'", "['bottom', 'bottom'"):
            self.assertIn(chip, self.v2, f"the place picker lost the {chip} chip")
        # the lit chip is the photo's place, not the first row of the table
        self.assertIn("className={(cap.place ?? 'bottom') === value ? 'active' : ''}", self.v2)
        # and the pile's look is reachable from here, written through the render's own normaliser
        self.assertIn("setSpec({ caption: cleanCaptionStyle(cap) })", self.v2)
        self.assertIn("maxLength={140}", self.v2)

    def test_the_caption_colour_is_the_pickers_colour(self) -> None:
        """The app has one colour control — twelve basic swatches, a one-click pastel set that every
        row shares, and the native input for anything else. The caption had a bare `type="color"`, which
        is why "all colour options" was missing: no palette, no pastel, no memory of the last pick."""
        self.assertIn("<ColorSwatchPicker value={cap.color ?? CAPTION_DEFAULTS.color}", self.v2)
        self.assertIn("onChange={color => setCaption(lead, { color })}", self.v2)
        self.assertIn("export function ColorSwatchPicker", self.app)
        self.assertRegex(self.v2, r"import \{[^}]*ColorSwatchPicker[^}]*\} from './App'")
        # and the picker was built for the light popups, so it needs the dark editor's tokens
        self.assertRegex(self.css, r"\.frame-editor \.swatch-picker \.swatch-foot\{background:#2a2e27")
        # no native colour input is left inside the caption panel
        panel = self.v2[self.v2.index('className="cv2-caption"'):]
        self.assertNotIn('<input type="color"', panel[:panel.index("cv2-extras")])

    def test_the_caption_line_is_placed_by_one_function(self) -> None:
        """Whether or not a panel draws a sample, the answer to "where does this line sit" may live in
        exactly one place: `captionLayout` + `captionBox` in the core, which is what
        `CollageSlideStage` renders and what the MP4 paints from (`caption_filter()` reads the same
        five numbers). A hand-rolled second copy in a preview is how a caption ends up in one place on
        screen and another in the file."""
        self.assertIn("captionBox(cap, lay, g.wPx)", self.app)
        self.assertIn("captionClasses(cap)", self.app)
        self.assertIn("export function captionBox", self.core)
        self.assertIn("export function captionClasses", self.core)
        self.assertEqual(self.core.count("align === 'left' ? lay.pad"), 1)
        # neither caller may re-derive the box
        self.assertNotIn("lay.align === 'left' ? { left: lay.pad, right: 'auto'", self.app)
        self.assertNotIn("textAlign: 'left' as const", self.app)
        self.assertNotIn("textShadow: outline ?", self.app)
        self.assertNotIn("textShadow: outline ?", self.v2)

    def test_the_caption_panel_has_no_example_card(self) -> None:
        """Asked for, then taken back out: the preview above the panel already draws the line on the
        photo, and the settings column is the scarce space. Fenced so the markup cannot come back with
        its rules still in the stylesheet (or the other way round)."""
        for name in ("cv2-cap-live", "cv2-cap-mat", "cv2-fixed"):
            self.assertNotIn(name, self.v2, f"the caption panel renders {name} again")
            self.assertNotIn("." + name, self.css, f".{name} is a rule for markup nobody renders")

    # ------------------------------------------------------------- the space the bars get back
    def test_the_bars_have_no_colour_key(self) -> None:
        """The six-swatch legend went for the same reason: it cost the timing block vertical space.
        What remains is the cheap half — the four boundary names, under the ruler they label — plus the
        tooltips that explain the hatching, which is why those strings are fenced here: with the key
        gone they are the only explanation the bar has."""
        self.assertNotIn("collage-bar-legend", self.bars)
        self.assertNotIn("collage-bar-legend", self.css)
        self.assertRegex(self.bars, r"export const BAR_EDGE_WORD: Record<LaneEdge, string> = "
                                   r"\{ start: 'appears', land: 'arrived', leave: 'leaves', gone: 'gone' \}")
        self.assertIn('className="collage-bar-values collage-bar-edge-legend"', self.bars)
        self.assertIn("collage-bar-line ${edge}", self.bars)
        self.assertRegex(self.css, r"\.collage-bar-ruler \.collage-bar-edge-legend\{[^}]*gap:9px")
        self.assertNotIn(">appears · arrived · leaves · gone<", self.bars)   # the old floating sentence
        for hint in ("Drag: when it appears", "Drag: when its entrance is over",
                     "Drag: when its exit begins", "Drag: when it is fully gone"):
            self.assertIn(hint, self.bars, f"the tooltips are the only legend left and {hint!r} is gone")

    # ------------------------------------------------------------- the name beside a bar
    def test_the_photo_name_beside_the_bar_is_readable(self) -> None:
        """Reported as a styling problem, and it was one: the filename inherited 8px from the key cell,
        in the body face, in the same colour as the boundary labels — twelve rows of names read as
        ruling lines. It gets a face, a size and a colour of its own, room to shrink into an ellipsis,
        a brighter tone on the checked row, and a tooltip, because it is the one element that is always
        truncated."""
        self.assertRegex(self.css, r"\.collage-bar-name\{[^}]*font:600 9px Manrope")
        self.assertRegex(self.css, r"\.collage-bar-name\{[^}]*min-width:0")
        self.assertRegex(self.css, r"\.collage-bar-name\{[^}]*text-overflow:ellipsis")
        self.assertRegex(self.css, r"\.collage-bar-row\.active \.collage-bar-name\{color:#eef2e6\}")
        self.assertRegex(self.bars, r'<span className="collage-bar-name" title=\{photo\.name \|\| photo\.path\}')

    # ------------------------------------------------------------- the lock has to open again
    def test_a_locked_photo_can_be_unlocked(self) -> None:
        """The lock button wrote through `setField`, and `setField` refused every write for a locked
        photo — including the write that would clear the flag. So the button could lock a photo and
        never unlock it. The bug is the guard, so the fence is on the guard's shape."""
        # `group` is what decides whether the lock applies at all: inverted to `>= 1`, every write
        # becomes a group edit and a locked photo is uneditable again.
        self.assertEqual(self.v2.count("const group = targets.length > 1"), 2,
                         "both writers have to agree on what a group edit is")
        # The rule itself is `fieldEditable()` in `CollageLaneMath.ts`, which has driver cases of its
        # own; what is fenced here is that both writers ask it, that they ask it the same way, and that
        # the inline condition which trapped the button does not come back.
        self.assertEqual(self.v2.count(
            "if (!targets.includes(i) || !fieldEditable({ locked: photoLocked({ photos: list } as CollageSpec, i), group, key })) return p"), 2)
        for gone in ("(group && key !== 'locked'", "|| photoLocked({ photos: list } as CollageSpec, i)) return p"):
            self.assertNotIn(gone, self.v2, f"the guard went back inline: {gone!r}")
        self.assertRegex(self.v2, r"import \{[^}]*fieldEditable[^}]*\} from './CollageLaneMath'")
        self.assertIn("onClick={() => setField(lead, 'locked', photoLocked(spec, lead) ? undefined : true)}", self.v2)
        # and the button says what clicking it will do, so a locked photo is not a mystery
        self.assertIn("{photoLocked(spec, lead) ? ' unlock' : ' lock'}", self.v2)
        self.assertIn("Click to unlock it again.", self.v2)

    def test_every_class_the_bars_and_the_caption_panel_use_has_a_rule(self) -> None:
        defined = defined_classes(self.css)
        for source, where in ((self.bars, "the timing bars"), (self.v2, "the caption panel")):
            ghosts = sorted(t for t in class_tokens(source) if t not in defined)
            self.assertEqual(ghosts, [], f"{where} sets classes the stylesheet never defines: {ghosts}")
        # and each of them has a rule of its own, not a passing mention as somebody's ancestor
        for name in ("collage-bar-edge-legend", "cv2-colour", "cv2-cap-font", "cv2-caption"):
            self.assertTrue(styled_as_block(self.css, name), f".{name} is set by markup but never styled")
        # the caption colour picker is styled for this dark popup, not borrowed unstyled from a light one
        self.assertRegex(self.css, r"\.frame-editor \.swatch-picker \.swatch-foot\{background:#2a2e27")
        # the edge names hang off the track they label, and out-weigh the ruler's own right-align
        self.assertIn('className="collage-bar-values collage-bar-edge-legend"', self.bars)
        self.assertRegex(self.css, r"\.collage-bar-ruler \.collage-bar-edge-legend\{[^}]*gap:9px")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


def luminance(hex_triplet: str) -> float:
    """Relative luminance of a `#rrggbb`, for asking whether ink can be read on its ground.

    Asserting on a colour's *value* rather than on the string that spelled it is the difference
    between a fence and a wishlist: the bug this guards was `color:#fff` inherited onto
    `background:#f8f8f5`, which reads as an empty gap in a header, and any text at all in the rule
    would have satisfied a substring match.
    """
    r, g, b = (int(hex_triplet[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


class InterfaceSwitchTest(unittest.TestCase):
    """The way between the two collage editors, in one component and in two places.

    Three reports said the switch could not be found. The markup was in the tree both times, which
    is the worst kind of bug: it proves nothing was broken and everything was invisible. So the fix
    is not another tweak of the same pill — the label became a verb, the pill moved into the footer
    as a sentence, and both editors now render one component instead of two hand-written copies that
    had already started describing each other differently.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.v2 = (REPO / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")
        cls.app = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")
        cls.shared = (REPO / "src" / "CollageInterfaceSwitch.tsx").read_text(encoding="utf-8")
        cls.css = (REPO / "src" / "styles.css").read_text(encoding="utf-8")

    def test_there_is_one_switch_and_both_editors_use_it(self) -> None:
        for source, who in ((self.v2, "the bar editor"), (self.app, "the original editor")):
            self.assertIn("from './CollageInterfaceSwitch'", source, f"{who} stopped importing the switch")
            self.assertIn('<CollageInterfaceSwitch current="', source, f"{who} stopped rendering it")
            self.assertNotIn('className="frame-layout-toggle editor-switch"', source,
                         f"{who} went back to hand-writing the pill: two copies drift")
        self.assertIn('current="bars"', self.v2)
        self.assertIn('current="original"', self.app)

    def test_the_other_side_is_a_verb(self) -> None:
        """"Bars" is a state. "Open with bars" is a button, and that is the difference the reports were
        about — so the words are asserted, not just the element."""
        for words in ("Open original", "Open with bars",
                      "Open this collage in the original editor", "Open this collage with the timing bars"):
            self.assertIn(words, self.shared, f"the switch stopped saying {words!r}")
        # the side you are on keeps its short name; the side you can reach says what it does
        self.assertIn("live ? SIDE[key].name : ENTER_SHORT[key]", self.shared)

    def test_the_switch_is_also_in_the_footer(self) -> None:
        for source, who in ((self.v2, "bars"), (self.app, "original")):
            self.assertIn(f'<CollageInterfaceAction current="{who}" onSwitch={{onSwitchEditor}}/>', source,
                          f"the {who} editor's footer lost its way across")
        self.assertIn("if (!onSwitch) return null", self.shared)

    def test_the_pill_cannot_be_squeezed_out_of_the_header(self) -> None:
        """.preview-top is a 60px row that also carries a title, a status line, a layout toggle and two
        buttons; the switch is the least expendable and the easiest to push out of sight."""
        self.assertIn(".editor-switch{flex:0 0 auto}", self.css)
        self.assertIn(".editor-switch{flex:0 0 auto}", self.css.split(".editor-switch button.active")[0])

    def test_every_class_the_switch_paints_has_a_rule(self) -> None:
        """A component that renders a class nothing styles looks like a bug, not a button."""
        for name in ("frame-layout-toggle", "editor-switch", "editor-build"):
            self.assertIn("." + name, self.css, f".{name} is painted with no rule behind it")
        self.assertIn(".editor-build{", self.css)
        self.assertIn(".collage-editor .modal-foot,.collage-v2 .modal-foot{", self.css)

    def test_the_bundle_says_when_it_was_made(self) -> None:
        """Half of 'it is still not visible' is 'you are not looking at it'. The footer answers that
        without an argument, so the stamp has to survive both build modes."""
        cfg = (REPO / "vite.config.ts").read_text(encoding="utf-8")
        self.assertIn("__BUILD__", cfg)
        self.assertIn("name: 'build-stamp'", cfg, "the stamp moved back to `define`, which dev does not apply")
        self.assertIn("plugins: [react(), buildStamp()]", cfg, "the stamp plugin is defined but never installed")
        self.assertIn("id.endsWith('src/buildStamp.ts')", cfg, "the stamp plugin no longer guards against itself")
        self.assertIn("code.replaceAll('__BUILD__', JSON.stringify(BUILD_STAMP))", cfg,
                      "the stamp plugin is installed but substitutes nothing")
        stamp = (REPO / "src" / "buildStamp.ts").read_text(encoding="utf-8")
        self.assertIn("typeof __BUILD__ === 'string' ? __BUILD__ : 'unbuilt'", stamp)
        env = (REPO / "src" / "vite-env.d.ts").read_text(encoding="utf-8")
        self.assertIn("declare const __BUILD__: string", env)
        # one component says it, in both footers, so the two popups cannot word it apart
        for source, who in ((self.v2, "bars"), (self.app, "original")):
            self.assertIn("<CollageBuildNote/>", source, f"the {who} footer stopped saying which build it is")
        shared = (REPO / "src" / "CollageInterfaceSwitch.tsx").read_text(encoding="utf-8")
        self.assertIn("built {BUILD_STAMP}", shared)
        self.assertIn("useSyncExternalStore(subscribeBuildRevision, readBuildRevision, readBuildRevision)", shared)
        # and the commit comes from the endpoint that has always returned it
        stamp = (REPO / "src" / "buildStamp.ts").read_text(encoding="utf-8")
        self.assertIn("value.trim().slice(0, 12)", stamp)
        self.assertIn("noteBuildRevision(healthData.revision)", self.app)
        backend = (REPO / "backend" / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn('"revision": settings.revision[:12] or \"untracked\"', backend)

class LookAcrossTest(unittest.TestCase):
    """Four things were still wrong with the second interface after it wore the app's clothes: a way
    across nobody could see, animation pickers made of words, an exit list shorter than the engine's,
    and a preview whose playhead the timing bars could not see. Each is a *visible* defect, so each is
    fenced on the values that make it visible rather than on the wording that happened to fix it."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.v2 = code_only(_read("src/CollageEditorV2.tsx"))
        cls.app = code_only(_read("src/App.tsx"))
        cls.css = _read("src/styles.css")
        cls.picker = code_only(_read("src/AnimPicker.tsx"))
        cls.bars = code_only(_read("src/CollageTimingBars.tsx"))

    # ---------------------------------------------------------------- the way across
    def test_both_headers_offer_the_other_interface(self) -> None:
        """A single button is a poor affordance for a two-way choice, so the group marks where you are
        and highlights the half you can still pick — and it is asked of the component now, because the
        two popups used to hand-write their own pills and had already started wording them apart."""
        for source, who in ((self.v2, "bars"), (self.app, "original")):
            self.assertIn(f'<CollageInterfaceSwitch current="{who}" onSwitch={{onSwitchEditor}}/>', source,
                          f"the {who} popup's header no longer offers the way across")
        shared = (REPO / "src" / "CollageInterfaceSwitch.tsx").read_text(encoding="utf-8")
        self.assertEqual(shared.count("className={live ? 'active' : ''}"), 1,
                         "the group stopped marking which interface you are in")
        self.assertEqual(shared.count("onClick={live ? undefined : onSwitch}"), 1,
                         "the group offers more than one way across")
        self.assertEqual(shared.count("aria-disabled={live || undefined}"), 1)

    def test_a_ghost_chip_in_a_dark_popup_has_readable_ink(self) -> None:
        rule = re.search(r"\.frame-editor \.btn\.ghost\{([^}]*)\}", self.css)
        self.assertIsNotNone(rule, "a dark popup has no rule for its own ghost buttons")
        body = rule.group(1)
        back = re.search(r"background:(#[0-9a-fA-F]{6})", body)
        ink = re.search(r"color:(#[0-9a-fA-F]{6})", body)
        self.assertIsNotNone(back, "the popup's ghost chip sets no ground of its own")
        self.assertIsNotNone(ink, "and so its text still inherits the popup's #fff")
        # Dark ground, light ink, and a gap wide enough to read: `#2a2e27` on `#c9ccc3` clears it,
        # `#f8f8f5` ground with the popup's inherited `#fff` (contrast 0.83) does not.
        self.assertLess(luminance(back.group(1)[1:]), 0.25, "the popup's ghost chip is light again")
        self.assertGreater(luminance(ink.group(1)[1:]), 0.5, "with dark ink on a dark ground")
        self.assertGreater(luminance(ink.group(1)[1:]) - luminance(back.group(1)[1:]), 0.4,
                           "the ink is not far enough from its own ground to read")

    def test_the_header_actions_line_up_beside_each_other(self) -> None:
        """`.preview-top>div` is a column — right for the title, wrong for the actions, where three
        controls of 28px overflow a 60px bar and the way across sits half outside the header. Both rules
        have the same specificity, so the fix is only a fix because it comes later in the sheet: an
        editor that reorders the file silently puts the popup's header back in a column."""
        column = self.css.index(".preview-top>div{")
        row = self.css.index(".frame-head-actions{flex-direction:row}")
        self.assertLess(column, row, "the row rule no longer wins on document order")
        self.assertIn(".cv2-row .transition-chip{", self.css, "the browser chip is back to width:100% in a compact row")

    # ------------------------------------------------------- the animation pickers
    def test_the_animation_pickers_are_the_live_browser(self) -> None:
        """Every entrance and exit in this popup is the app's `AnimPicker`: a tile drawn by
        `photoState()` — the same function the preview and the MP4 sample — grouped, searchable,
        favouritable. A `<select>` cannot show a move, and worse, it fixes the answer to whatever
        list of ids the file happened to enumerate."""
        self.assertEqual(self.v2.count("<AnimPicker"), 4,
                         "the popup wants a browser for entrance and exit, at the collage and per photo")
        # Twice, not once: the popup asks "how does it leave" in two places (this photo, and the pile),
        # and an out-phase browser that lost its `phase` would silently offer arrivals in both.
        self.assertEqual(self.v2.count('phase="out"'), 2, "one of the two exit pickers is back to arrivals")
        self.assertIn("from './AnimPicker'", self.v2)
        # and the words-only pickers it replaced are gone, not merely joined by better controls
        self.assertNotIn("COLLAGE_ANIM_IDS_ALL.map(id => <option", self.v2, "a text entrance list is back")
        self.assertNotIn("COLLAGE_EXIT_ROWS.map(row => <option", self.v2, "a text exit list is back")
        self.assertNotIn("COLLAGE_ANIM_IDS_ALL", self.v2)

    def test_an_exit_is_any_arrival_read_backwards(self) -> None:
        """The complaint was "there are more exit animations in the old interface". The reason the new
        one caught up is not a longer list in the popup — it is that the popup now asks the same
        question the old one asks, and the browser's out-phase answers it with the whole catalogue.
        So the fence is on the browser's own list, because a second, smaller exit table anywhere is
        exactly the drift that made the two editors disagree."""
        self.assertRegex(self.picker, r"const rows = out \? \[[^\]]*collageAnimRows\(\)[^\]]*EXIT_ROWS[^\]]*\]")
        self.assertIn("COLLAGE_EXIT_ROWS.map", self.picker, "the five departures of their own are not in the browser")
        for source, where in ((self.v2, "the new popup"), (self.app, "the old popup")):
            self.assertNotIn("<option value={row.id as CollageExit}", source, f"{where} grew its own exit list")

    def test_the_shape_and_frame_pickers_carry_names_and_hints(self) -> None:
        """`COLLAGE_SHAPES` in the core is a list of ids; the popup's tables are the ones with a label
        and a hint per id. Rendering the raw ids is why this popup's controls read like a different
        product, and it quietly loses entries too (`CollageShape` order differs from the picker's)."""
        self.assertIn("from './App'", self.v2)
        for table in ("COLLAGE_SHAPES", "COLLAGE_FRAMES", "COLLAGE_STICKERS", "COLLAGE_CAMERAS",
                      "COLLAGE_MOTIONS_UI", "COLLAGE_LOOK_ANIMS_UI", "ANIM_FAMILY_LABEL"):
            self.assertIn(table, self.v2, f"the new popup no longer reads the app's {table}")
            self.assertRegex(self.app, r"export const %s" % table)
        for site in re.findall(r"COLLAGE_SHAPES\.map\(s =>[^\n]*", self.v2):
            self.assertIn("s.label", site, "a shape picker is showing the raw id again")
            self.assertIn("s.hint", site, "and no hint to say what it means")
        self.assertGreaterEqual(len(re.findall(r"COLLAGE_SHAPES\.map\(s =>", self.v2)), 2,
                                "both shape pickers (the photo's and the collage's) read the table")

    # ------------------------------------------------------------- the rest of the settings
    def test_the_settings_the_other_popup_has_are_here_too(self) -> None:
        """Every pile-wide field the shipped editor writes. `setSpec({...})` is the one door both
        popups write through, so a field absent here is a setting that cannot be reached from this
        interface at all — and the MP4 already reads all of them."""
        # `animSpeed` is deliberately absent: an authored `arrived` outranks it, so the multiplier is a
        # control the bar switches off. `EntranceSpeedRemovedTest` holds that removal; the field is still
        # written by the original editor and still honoured by both engines.
        for field in ("hold", "beatSync", "stickers", "camera", "seed", "animDir",
                      "exitSpeed", "exitReverse", "animFamilies", "animOneOfEach", "animSeed",
                      "randomSizeMin", "randomSizeMax", "backgroundFit", "gap", "slot"):
            self.assertRegex(self.v2, r"%s[?]?: " % field, f"{field} is not writable in the new interface")
        # The three pile-wide effects are written through one map, so the field names reach `setSpec`
        # as `[key]` — this asks that the list feeding the write carries all three AND that the write
        # is in the same block, which is what a "one switch was dropped" edit would break.
        # the pile-wide row, not the per-photo one above it (both list the same three names; only this
        # one writes them onto the spec)
        trio = self.v2[self.v2.index("[['depth', 'Depth push-back'"):]
        trio = trio[:trio.index("</div>")]
        for field in ("depth", "kenBurns", "sway"):
            self.assertIn("'%s'" % field, trio, f"the pile-wide {field} switch is gone")
        self.assertIn("setSpec({ [key]:", trio, "the switches are listed but never written")
        # Two occurrences each: the helper has to be *defined* and actually *used*. `onChange={setAllWaits}`
        # passes the function by reference, so a "must contain a call" test would fail on correct code —
        # and dropping the use while keeping the definition is precisely the edit this has to catch.
        for write in ("setFrame", "setAllSizes", "setAllWaits", "spreadEvenly", "resetSizes",
                      "reanalyseBeats", "BeatStudioPanel", "NumberStepper", "AnimPicker"):
            self.assertGreaterEqual(self.v2.count(write), 2, f"the new interface defines {write} and never uses it")
        # the arrangement's position tools write `slot`, the field the strip's drag writes too
        for tool in ("reversePositions", "randomPositions"):
            self.assertGreaterEqual(self.v2.count(tool), 2, f"{tool} is defined and never offered")
        self.assertIn("roll('enter', true)", self.v2, "no random entrance roll for the whole collage")
        self.assertIn("roll('exit', true)", self.v2, "no random exit roll for the whole collage")
        self.assertIn("livePatch({ text:", self.v2, "the slide's own caption line is not editable here")
        # per-photo lanes this popup did not have
        for field in ("motion", "motionAmount", "motionDuration", "turnTo", "lookAnim", "delay",
                      "animDir", "animLock"):
            self.assertRegex(self.v2, r"'%s'" % field, f"photo's own {field} is not reachable")

    def test_the_beat_studio_is_shared_and_not_reimplemented(self) -> None:
        """`useCollageBeats` exists so there is one copy of the kept-range maths and one copy of the
        guard that stops a fresh detection from overwriting hand-placed markers. A second implementation
        in the other popup loses that guard the first time either file is edited."""
        self.assertEqual(len(re.findall(r"export function useCollageBeats", self.app)), 1)
        self.assertEqual(len(re.findall(r"const \[beatStatus", self.app)), 1, "the beat state exists twice in App.tsx")
        self.assertIn("useCollageBeats({ spec, setSpec, audioTracks, holdStart, audioLoop })", self.v2)
        # `{false && <BeatStudioPanel …>}` keeps every string above and shows nothing: the panel has to
        # be mounted behind the switch that turns the feature on.
        self.assertIn("{spec.beatSync === true && <BeatStudioPanel", self.v2, "the beat studio is not mounted on the switch")
        self.assertIn("beatsAuthored: false", self.app)
        # and the mount actually supplies what a beat needs
        mount = self.app[self.app.index("<CollageEditorV2"):]
        mount = mount[:mount.index("\n    {")]
        for prop in ("audioTracks={audioTracks}", "audioLoop={", "holdStart={", "onApplyMarkers={"):
            self.assertIn(prop, mount, f"the new popup is mounted without {prop}")

    def test_every_section_of_the_old_popup_lands_somewhere_here(self) -> None:
        """The old popup's twelve groups against this popup's nine. The map is the point: a fourteenth
        group added there, or a field the new interface stops writing, breaks this test and forces the
        two lists to be reconciled. It was the absence of exactly this check that let eleven settings
        groups exist in one interface and not the other."""
        sections = {
            "arrangement": "arrangement", "photo-animation": "motion", "photo-exit": "motion",
            "photo-size-timing": "slide", "beat-sync": "beats", "photo-shape": "arrangement",
            "frame": "frame", "stickers": "slide", "variation-seed": "slide", "camera": "slide",
            "caption-optional": "captions", "background": "background",
        }
        found = sorted(set(re.findall(r'CollageGroupHead id="([a-z-]+)"', self.app)))
        self.assertEqual(len(found), 12, "the old popup's section list changed; reconcile the map above")
        here = set(re.findall(r'<Section [^>]*?id="([a-z]+)"', self.v2))
        for group, target in sections.items():
            self.assertIn(group, found, f"the old popup no longer has a {group} group")
            self.assertIn(target, here, f"the new interface has no {target} section to hold {group}")
        # and every per-photo lane the old popup can write is reachable here too — apart from the ones
        # this interface drops on purpose, which are listed with the reason so a return is a decision
        # someone has to make rather than a typo that quietly re-adds a dead control.
        dropped = {"animSpeed": "an authored `arrived` outranks the multiplier in both engines, so the "
                                "slider goes dead the first time the bar is used; the arrival is written in "
                                "seconds instead (see EntranceSpeedRemovedTest and AuthorArrivalsTest)"}
        for lane in ("anim", "animDir", "animSpeed", "animLock", "exit", "motion", "lookAnim", "at", "until"):
            if lane in dropped:
                self.assertNotIn(lane, self.v2, f"{lane} is back in the timing interface: {dropped[lane]}")
                self.assertIn(lane, self.app, f"the original editor lost {lane} too; the drop was scoped")
                continue
            self.assertTrue("'%s'" % lane in self.v2 or "%s:" % lane in self.v2,
                            f"photo's own {lane} lane is not reachable in the new interface")

    # ------------------------------------------------------------------ the moving line
    def test_the_timing_bars_ride_the_preview_clock(self) -> None:
        """A line that only moves because something re-rendered is a line that lags. The bars subscribe
        to the stage's own MotionClock and write one CSS variable, which every `.collage-bar-playhead`
        reads — so the ruler and all fourteen rows show the same frame at the same instant."""
        self.assertIn("clock={clock ?? undefined}", self.v2, "the bars are not given the preview's clock")
        self.assertIn("onSeek={at => { pauseRef.current(); clock?.seek(at) }}", self.v2,
                      "a click on a bar does not move the preview")
        self.assertIn("onClock={takeClock}", self.v2)
        # Stable on purpose: the stage hands the clock over from an effect that depends on the callback,
        # so an inline arrow is a new function every render and the handover never settles.
        self.assertIn("const takeClock = useCallback(", self.v2)
        self.assertRegex(self.app, r"useEffect\(\(\) => \{ onClock\?\.\(clock, \(\) => setEditorPlaying\(false\)\) \}")
        self.assertIn("return clock.subscribe(paint)", self.bars, "the bars do not subscribe to the clock")
        self.assertIn("'--bar-head'", self.bars, "the line is not driven by the variable the clock writes")
        self.assertIn("headTimeRef.current.textContent", self.bars, "the line's readout is not updated with it")
        self.assertRegex(self.css, r"\.collage-bar-playhead s\{[^}]*var\(--lime\)")
        self.assertRegex(self.css, r"\.collage-bar\.live-head\{[^}]*padding-top")

class EntranceSpeedRemovedTest(unittest.TestCase):
    """The timing interface has no entrance speed, on purpose.

    The report was that changing a photo's arrival did not change the animation. It does: in both
    engines an authored `land` outranks the multiplier, which `AuthorArrivalsTest` and
    `test_collage_normalize.py` pin. What made it look otherwise is that the interface also offered an
    entrance *speed* slider beside it — and a photo whose `arrived` you have touched no longer reads its
    speed at all. So the control that keeps working is the one nobody touches, and the one they drag
    looks inert. Seconds have one advantage a multiplier never had: they name the length the bar draws.

    These fences hold the removal in place, and hold it *scoped*: the Original interface, the spec
    format and both engines still speak of a speed, so a project made before this change means exactly
    what it meant.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.v2 = (REPO / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")
        cls.app = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")
        cls.core = (REPO / "src" / "collageCore.ts").read_text(encoding="utf-8")
        cls.py = (REPO / "backend" / "app" / "collage.py").read_text(encoding="utf-8")
        cls.lane = (REPO / "src" / "CollageLaneMath.ts").read_text(encoding="utf-8")

    def _entrance_row(self) -> str:
        start = self.v2.index('<span className="cv2-lab">Entrance</span>')
        return self.v2[start:self.v2.index("</div>", start)]

    def test_the_timing_interface_never_names_a_speed(self) -> None:
        for word in ("animSpeed", "entranceSpeed", "speedPct"):
            self.assertNotIn(word, self.v2,
                             f"the timing interface grew `{word}` back; the arrival owns this length now")
        row = re.sub(r"/\*.*?\*/", "", self._entrance_row(), flags=re.S)  # the rationale is allowed to use the word
        self.assertNotIn('type="range"', row, "a multiplier came back into the entrance row")
        self.assertNotIn("<input", row, "the entrance row grew a field of its own")

    def test_the_entrance_row_still_offers_everything_that_is_not_a_speed(self) -> None:
        """Removing one control must not take the row with it: the move, the mirror and the lock are
        all still here, and the row now closes by saying which authority is in charge."""
        row = self._entrance_row()
        self.assertIn("AnimPicker", row)
        self.assertIn("reversed", row)
        self.assertIn("cv2-tog", row)
        self.assertNotIn("<input", row, "the entrance row is not supposed to have a field of its own")
        self.assertIn("set by the arrived line", row, "the row stopped naming what sets its length")
        self.assertIn("the move at the collage speed", row)
        self.assertRegex(row, r"entranceLength\(spec, lead\)\.toFixed\(2\)}s of arriving",
                         "the row no longer reads its length back from the engine")

    def test_the_replacement_is_seconds_written_into_the_field_the_bar_drags(self) -> None:
        """Not a second knob for the same job: the pile-wide control writes each photo's own `land`,
        measured from the same edges the bars paint, floored by the same constant the engine uses."""
        self.assertIn("all arrive in", self.v2, "the pile no longer sets arrivals in seconds")
        self.assertIn('suffix="s"', self.v2)
        self.assertIn("authorArrivals({ starts: ", self.v2, "the arrival maths left the shared lane module")
        self.assertIn("export function authorArrivals", self.lane)
        self.assertIn("photoEdges(now, i, 0).start", self.v2, "the stepper is not using the bar's own starts")
        self.assertIn("min: MIN_ENTRANCE_WINDOW", self.v2, "a typed arrival stopped respecting the floor")
        self.assertIn("{ ...photo, land: lands[i] }", self.v2, "the stepper is not writing the arrival field")
        self.assertIn("fieldEditable({ locked: photoLocked(now, i), group: true, key: 'land' })", self.v2,
                      "and it is writing locked photos too")
        # read back from the same photo it writes, and named as such: photo 0 is not always the target
        self.assertRegex(self.v2, r"value=\{arrivalProbe >= 0 \? Math\.round\(entranceLength\(spec, arrivalProbe\)",
                         "the stepper is reading its length back from a photo it may not move")
        self.assertIn("arrivalLabel(arrivalProbe)", self.v2, "the row stopped saying which photo it measured")

    def test_the_departure_speed_says_when_the_bar_has_already_overridden_it(self) -> None:
        """The exit multiplier stays — a departure has one length the bar writes only when *both* its
        lines are set — but it may not go quiet when that happens."""
        row = self.v2[self.v2.index('<span className="cv2-lab">Departure</span>'):]
        row = row[:row.index("</div>")]
        self.assertIn('type="range"', row, "the departure row lost the multiplier that still works")
        self.assertIn("departure lines set", row, "the control does not say when the bar outranks it")
        self.assertIn("on their own lines", row, "nothing counts the photos it no longer steers")
        self.assertIn("photoLeave(spec, i) !== undefined", row)

    def test_the_original_interface_kept_its_speed(self) -> None:
        """Scoped to the new interface: the editor people have used for a hundred collages still offers
        the multiplier, per photo and for the pile."""
        self.assertIn('aria-label="Photo entrance speed"', self.app)
        self.assertIn("setSpec({ animSpeed:", self.app)
        self.assertIn("lane === 'animSpeed'", self.app)

    def test_the_format_still_means_what_it_meant(self) -> None:
        """Nothing here rewrites a project or redefines one: both engines still divide the animation's
        own length by the speed whenever no arrival is authored."""
        self.assertIn("?? 0) / animSpeed(spec, i)", self.core)
        self.assertIn("ENTRANCE_LENGTH.get(photo_anim(spec, i), 0.0) / anim_speed(spec, i)", self.py)
        self.assertIn("const raw = i === undefined ? spec.animSpeed", self.core)
        self.assertIn("if (land !== undefined && land > start) return Math.max(MIN_ENTRANCE_WINDOW, land - start)",
                      self.core, "the preview stopped letting the arrival outrank the speed")
        self.assertIn("return max(MIN_ENTRANCE_WINDOW, land - start)", self.py)

