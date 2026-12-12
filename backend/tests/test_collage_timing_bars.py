"""The four-boundary timing bar of the second collage editor.

`CollageTimingBars.tsx` is the row the new editor draws under each photo: appears →
arrived → leaves → gone, three zones and four draggable lines. The maths it drags with is
measured in `test_collage_photo_window.py` (it is the same `CollageLaneMath` the old lane
uses); what is measured here is the bar's *contract with the spec*, because that is where a
timing feature silently becomes a decoration:

* every boundary it draws comes from the engine's own `photoEdges`, so the bar cannot show
  a moment the render does not clip to;
* the first drag on a row freezes **all four** boundaries, because a bar whose left edge is
  authored while its arrival still comes from the pile's running total moves on its own the
  moment a neighbour is dragged;
* a row nobody touches writes nothing at all, and `auto` gives the whole window back;
* every value is snapped to the output frame rate the popup passed in, and a cut (a photo
  with no exit) may put `gone` on top of `leave` because there is no fly to protect;
* the old two-edge lane is left alone, so the editor that shipped keeps working.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BAR = REPO / "src" / "CollageTimingBars.tsx"
APP = REPO / "src" / "App.tsx"
CSS = REPO / "src" / "styles.css"
CORE = REPO / "src" / "collageCore.ts"
MATH = REPO / "src" / "CollageLaneMath.ts"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class CollageTimingBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not BAR.exists():
            raise unittest.SkipTest(f"{BAR.relative_to(REPO)} is missing")
        cls.bar = _text(BAR)
        cls.core = _text(CORE)
        cls.math = _text(MATH)
        cls.css = _text(CSS)
        cls.app = _text(APP)

    def test_the_bar_asks_the_engine_for_all_four_boundaries(self) -> None:
        """Not a remembered number: the four lines are `photoEdges`'s output."""
        for name in ("photoEdges", "photoAt", "photoLand", "photoLeave", "photoUntil",
                     "entranceLength", "exitFlyLength", "exitMode"):
            self.assertTrue(name in self.bar, f"the bar stopped asking the engine about {name}")
        self.assertIn("photoEdges(spec, i, 0)", self.bar,
                      "windowOf must read the engine's window, which is what the render clips to")
        # and those helpers must actually exist on the engine side
        for name in ("photoLand", "photoLeave", "photoEdges", "lastPhotoGone", "quantiseSeconds"):
            self.assertRegex(self.core, rf"export function {name}\b", f"{name} is not in collageCore.ts")

    def test_a_drag_freezes_the_whole_window(self) -> None:
        """Four writes, every time: the cascade cannot move a photo whose bar was set, and
        the release gives all four back rather than leaving one edge authored."""
        fields = ("'at'", "'land'", "'leave'", "'until'")
        write = self._bodies(("write",))
        for lane in fields:
            self.assertIn(f"onChange(index, {lane}", write, f"a frozen window must still write {lane}")
        self.assertIn("toFixed(3)", write, "the bar writes milliseconds, not a float's whole tail")
        self.assertTrue(re.search(r"export function isFrozen \(spec: CollageSpec, i: number\): boolean \{\s*return photoAt",
                                  self.bar),
                        "the bar must ask the engine whether the schedule still owns the row")
        self.assertIn("const frozen = isFrozen(spec, i)", self.bar)
        self.assertIn("froze: isFrozen(spec, index)", self.bar)
        release = self._bodies(("release",))
        self.assertIn("for (const i of list)", release,
                      "releasing a row that is part of a group releases the group")
        for lane in fields:
            self.assertIn(lane, release, f"release left {lane} behind")
        self.assertIn("onChange(i, lane, '')", release, "release clears by writing nothing at all")

    def _bodies(self, names: tuple[str, ...]) -> str:
        """The source of the named callbacks, so a test can count calls inside them instead
        of trusting that nothing else in the file writes a spec."""
        out = []
        for name in names:
            hit = re.search(r"const " + name + r" = useCallback\(.*?\n  \}, \[[^\]]*\]\)", self.bar, re.S)
            self.assertIsNotNone(hit, f"{name} is no longer a useCallback")
            out.append(hit.group(0))
        return "\n".join(out)

    def test_untouched_rows_write_nothing_and_the_old_lane_survives(self) -> None:
        """Every spec write in the file happens inside `write` or `release`: a render pass
        that patched a spec would rewrite a slide nobody edited."""
        total = len(re.findall(r"onChange\(", self.bar))
        inside = len(re.findall(r"onChange\(", self._bodies(("write", "release"))))
        self.assertEqual(total, inside,
                         f"{total - inside} onChange call(s) outside the bar's two write paths")
        self.assertIn("export function CollageTimingLanes", _text(REPO / "src" / "CollageTimingLanes.tsx"),
                      "the two-edge lane the shipped editor uses must stay mounted")
        self.assertNotIn("CollageTimingBars", _text(REPO / "src" / "CollageTimingLanes.tsx"),
                         "the old lane must not depend on the new bar")

    def test_every_value_lands_on_a_frame_of_the_project(self) -> None:
        """The rate is a prop, and every maths call takes it; the bar never snaps to a grid
        of its own guessing."""
        self.assertRegex(self.bar, r"fps = LANE_FPS", "the bar should default to the renderer's rate")
        self.assertRegex(self.bar, r"const rate = Number\.isFinite\(fps\)")
        for call in ("slideWindow(", "dragBoundary(", "slideGroup(", "pinBoundary("):
            hits = [l for l in self.bar.splitlines() if call in l and "import" not in l]
            self.assertTrue(hits, f"{call} is not used")
            for line in hits:
                self.assertIn("rate", line, f"{call} must be given the project's rate: {line.strip()}")
        # the same rule on the render's side, so the two clocks are one rule
        self.assertRegex(self.core, r"export function quantiseSeconds \([\s\S]{0,200}Math\.floor\(Math\.max\(0, value\) \* rate \+ 0\.5\) / rate")

    def test_a_cut_may_close_on_its_own_departure_line(self) -> None:
        """`gone` is clamped to `leave + MIN_WINDOW` for a photo that animates out, and to
        the departure itself for a photo that simply stops being composited."""
        self.assertIn("exitMode(spec, held.index) === 'none' ? 0 : MIN_WINDOW", self.bar)
        self.assertIn("exitMode(spec, index) === 'none' ? 0 : MIN_WINDOW", self.bar)
        self.assertRegex(self.math, r"export const MIN_WINDOW = 0\.12")

    def _css_rules(self) -> str:
        """Only the bar's own block, so a failure names a rule instead of printing the
        stylesheet."""
        hit = re.search(r"\/\* The four-boundary bar.*?(?=\.collage-preview-controls)", self.css, re.S)
        self.assertIsNotNone(hit, "the bar's stylesheet block is missing")
        return hit.group(0)

    def test_the_three_zones_and_four_lines_are_drawn(self) -> None:
        """One list drives the handles and the number cells, so a boundary cannot exist in
        the geometry and be missing from the readout."""
        # every boundary list in the file holds all four, so a handle or a number cell can
        # not quietly be dropped from one of the two
        lists = re.findall(r"\[([^\]]*?)\] as LaneEdge\[\]", self.bar)
        self.assertGreaterEqual(len(lists), 2, "one list should drive both the handles and the cells")
        for hit in lists:
            self.assertEqual([edge.strip().strip("'") for edge in hit.split(",")],
                             ["start", "land", "leave", "gone"], f"a boundary list is short: {hit}")
        self.assertRegex(self.bar, r"className=\{`collage-bar-line \$\{edge\}`\}")
        self.assertRegex(self.bar, r"className=\{BAR_FIELD\[edge\]\}")
        self.assertRegex(self.bar, r"export const BAR_FIELD: Record<LaneEdge, BarLane> = \{ start: 'at', land: 'land', leave: 'leave', gone: 'until' \}")
        for zone in ("arrive", "visible", "depart"):
            self.assertIn(f"collage-bar-zone {zone}", self.bar)
            self.assertIn(f".collage-bar-zone.{zone}", self.css, f"no style for the {zone} zone")
        for edge in ("start", "land", "leave", "gone"):
            self.assertIn(f".collage-bar-line.{edge}", self.css[:0] + self._css_rules(), f"no style for the {edge} line")
        self.assertIn(".collage-bar-ghost", self.css)
        self.assertIn(".collage-bar-playhead", self._css_rules())

    def test_the_ghost_shows_the_schedule_the_row_replaced(self) -> None:
        """A frozen bar still says what the photo is *not* doing: the ghost is the same
        photo with its four authored times taken away."""
        self.assertIn("function scheduleWindow", self.bar)
        self.assertRegex(self.bar, r"at: undefined,\s*land: undefined,\s*leave: undefined,\s*until: undefined")
        self.assertIn("collage-bar-ghost", self.bar)
        self.assertIn("const ghost = frozen ? scheduleWindow(spec, i) : null", self.bar,
                      "an unfrozen row has nothing to ghost")

    def test_the_playhead_is_on_the_ruler_and_a_click_seeks(self) -> None:
        """The line is there, the callback is there, and a press on the ground parks a seek instead of
        firing one. The behavioural half — a drag must not scrub the preview — is in
        `HandleGeometryTest`, alongside the geometry of the four handles it was colliding with."""
        self.assertIn("playhead?: number", self.bar)
        self.assertIn("onSeek?: (seconds: number) => void", self.bar)
        self.assertIn("collage-bar-playhead", self.bar)
        self.assertIn("pendingSeek.current = onSeek && rect", self.bar)
        self.assertIn("event.type === 'pointerup'", self.bar)


if __name__ == "__main__":
    unittest.main()
