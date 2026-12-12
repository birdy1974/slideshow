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


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
