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
        classes the rest of the app already has."""
        self.assertIn("Original editor", self.code, "there has to be a route back, not just in")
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


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
