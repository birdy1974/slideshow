"""The timing lane's two numbers: `at` and `until`, per photo.

A collage is built as a *sequence*: photo i starts after the delays of photos
0..i, everybody lingers until the end of the hold, and each photo leaves on the
exit schedule's offset. That is a good default and a bad way to say "this photo
only during the second line", so the lane writes two optional seconds fields per
photo, measured from the start of the collage's own content (after the lead-in):

    at     — when this photo's entrance begins
    until  — the instant it is *fully gone*, i.e. the end of its exit fly,
             because that is what the right edge of a lane means

The rules below are the ones the GUI depends on: an authored arrival is exact
(beat snapping must not move a number someone typed), a departure is read back
over the fly so the number in the UI and the number in the graph are the same
event seen from the same end, a window too short to hold its own fly is refused
rather than run backwards, an authored stop can push the slide longer but never
shorter than the neighbours, a photo with no fields takes today's numbers to the
millisecond, and a stop authored on a photo that has no exit still closes its
overlay window — otherwise the last baked level would sit there for the rest of
the slide.

`photo_state` (the preview) and `collage_graph` (the MP4) are both checked,
because a lane the render ignores is a lie in a text box.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LANE_TSX = REPO / "src" / "CollageTimingLanes.tsx"
LANE_MATH_TS = REPO / "src" / "CollageLaneMath.ts"
DRIVER = Path(__file__).resolve().parent / "collage_lane_math.mjs"
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO))

from app.collage import (MIN_ENTRANCE_WINDOW, base_duration, collage_duration,  # noqa: E402
                         collage_graph, entrance_length, exit_fly_length, exit_offset,
                         exit_start, normalize_collage, photo_at, photo_start, photo_state,
                         photo_until, photo_window)

LEAD_IN = 0.5


def _spec(n: int = 3, hold: float = 2.0, exit: str | None = "fade", **extra) -> dict:
    spec: dict = {
        "photos": [{"path": f"/p/{i}.jpg", "name": f"p{i}.jpg", "delay": 0.4} for i in range(n)],
        "layout": "grid",
        "animation": "drop",
        "shape": "4:3",
        "seed": 7,
        "hold": hold,
    }
    if exit is not None:
        spec["exit"] = exit
    spec.update(extra)
    return spec


def _windows(spec: dict, duration: float | None = None) -> list[tuple[float, float]]:
    """Each photo's composited window (the union of its overlay `enable` spans),
    exactly as the render will see it."""
    item = {"collage": spec}
    dur = collage_duration(spec) if duration is None else duration
    lines, _ = collage_graph(item, 1280, 720, 25.0, dur, LEAD_IN, len(spec["photos"]), "cb")
    graph = "\n".join(lines)
    out: list[tuple[float, float]] = []
    for i in range(len(spec["photos"])):
        spans: list[tuple[float, float]] = []
        # One overlay per ladder level, each with its own `enable`; the union of
        # those windows is the time the photo is composited at all.
        for enable in re.findall(rf"\[lv{i}(?:_\d+)?\]overlay=[^\[\n]*?:enable='([^']+)'", graph):
            for part in enable.split("+"):
                m = re.match(r"between\(t,([-0-9.]+),([-0-9.]+)\)", part)
                if m:
                    spans.append((float(m.group(1)), float(m.group(2))))
                    continue
                m = re.match(r"gte\(t,([-0-9.]+)\)", part)
                if m:
                    spans.append((float(m.group(1)), float("inf")))
        if not spans:
            out.append((float("nan"), float("nan")))
        else:
            out.append((min(a for a, _ in spans), max(b for _, b in spans)))
    return out


def _alpha(spec: dict, i: int, t: float) -> float:
    return float(photo_state(spec, i, t, LEAD_IN, 16 / 9)["alpha"])


class AuthoredWindowTest(unittest.TestCase):
    def test_only_real_numbers_are_authored(self) -> None:
        spec = _spec()
        self.assertIsNone(photo_at(spec, 0), "no field is no time, and 0 is a real time")
        spec["photos"][0]["at"] = 0
        self.assertEqual(photo_at(spec, 0), 0.0, "`at: 0` means frame one, not 'unset'")
        for junk in (None, "", " ", "2s", True, False, float("nan"), float("inf"), -1):
            spec["photos"][0]["at"] = junk
            self.assertIsNone(photo_at(spec, 0), f"{junk!r} is not an authored time")
        spec["photos"][0]["at"] = 2.5
        for junk in (None, "", "1s", True, 0, -2.0, float("nan"), float("inf")):
            spec["photos"][0]["until"] = junk
            self.assertIsNone(photo_until(spec, 0), f"{junk!r} is not an authored stop")
        spec["photos"][1]["at"] = 1.25
        spec["photos"][1]["until"] = 3.75
        self.assertAlmostEqual(photo_until(spec, 1), 3.75, places=6)
        self.assertIsNone(photo_at(spec, 99), "a photo that is not there has no schedule")

    def test_an_authored_arrival_is_not_moved_by_beat_sync(self) -> None:
        beats = [0.9, 1.1, 1.9, 2.3]
        spec = _spec(beatSync=True, beats=beats)
        spec["photos"][1]["at"] = 0.8      # the schedule would roll this onto 0.9
        self.assertAlmostEqual(photo_start(spec, 1, LEAD_IN), LEAD_IN + 0.8, places=9,
                               msg="a number someone typed is not a suggestion")
        del spec["photos"][1]["at"]
        self.assertAlmostEqual(photo_start(spec, 1, LEAD_IN), LEAD_IN + 0.9, places=9,
                               msg="and the same photo is still snapped when nobody typed it")

    def test_no_authored_field_changes_nothing(self) -> None:
        spec = _spec()
        legacy = base_duration(spec)
        graph_before = "".join(collage_graph({"collage": spec}, 1280, 720, 25.0,
                                            collage_duration(spec), LEAD_IN, 3, "cb")[0])
        for key in ("at", "until"):
            for junk in (None, "", True, "nope"):
                spec["photos"][1][key] = junk
        self.assertEqual(base_duration(spec), legacy, "a null field must not lengthen the slide")
        for i in range(3):
            self.assertAlmostEqual(
                exit_start(spec, i, LEAD_IN),
                LEAD_IN + base_duration(spec) + exit_offset(spec, i),
                places=9,
                msg="without `until` the departure is the legacy formula, in one place",
            )
        graph_after = "".join(collage_graph({"collage": spec}, 1280, 720, 25.0,
                                           collage_duration(spec), LEAD_IN, 3, "cb")[0])
        self.assertEqual(graph_after, graph_before, "a photo carrying only empty timing fields paints the same frames")

    def test_until_is_the_instant_the_photo_is_fully_gone(self) -> None:
        spec = _spec()
        spec["photos"][1]["until"] = 4.0
        fly = exit_fly_length(spec, 1)
        self.assertGreater(fly, 0)
        self.assertAlmostEqual(exit_start(spec, 1, LEAD_IN) + fly, LEAD_IN + 4.0, places=9)
        # fully gone at the authored end, and visible just before it
        self.assertLess(_alpha(spec, 1, LEAD_IN + 4.0 - 0.04), 0.5)
        self.assertEqual(_alpha(spec, 1, LEAD_IN + 4.0), 0.0)
        # the neighbours keep the schedule they always had
        for i in (0, 2):
            self.assertAlmostEqual(exit_start(spec, i, LEAD_IN),
                                   LEAD_IN + base_duration(spec) + exit_offset(spec, i), places=9)

    def test_a_window_too_short_never_runs_the_curves_backwards(self) -> None:
        spec = _spec()
        spec["photos"][1]["at"] = 1.0
        spec["photos"][1]["until"] = 1.0
        floor = photo_start(spec, 1, LEAD_IN) + entrance_length(spec, 1)
        self.assertAlmostEqual(exit_start(spec, 1, LEAD_IN), floor, places=9)
        self.assertGreater(_alpha(spec, 1, floor - 0.02), 0.0, "the photo still gets its entrance")
        spec["photos"][1]["until"] = 1.02
        self.assertGreaterEqual(exit_start(spec, 1, LEAD_IN), floor - 1e-9)

    def test_an_authored_stop_can_outrun_the_hold(self) -> None:
        spec = _spec(hold=1.0)
        legacy = base_duration(spec)
        spec["photos"][0]["until"] = legacy + 2.0
        self.assertGreaterEqual(base_duration(spec), legacy + 2.0 - 1e-6,
                                "the slide has to stay up while a photo is on it")
        self.assertGreater(collage_duration(spec), legacy, "and the frame follows, not just the base")
        self.assertAlmostEqual(_windows(spec)[0][1], LEAD_IN + legacy + 2.0, delta=0.05,
                               msg="its composited window ends where the lane says")
        # a stop *inside* the hold must not shorten anybody else's time on screen
        tight = _spec(hold=6.0)
        tight["photos"][0]["until"] = 1.5
        self.assertEqual(base_duration(tight), base_duration(_spec(hold=6.0)))
        self.assertGreater(_alpha(tight, 1, LEAD_IN + 3.0), 0.0)

    def test_a_stopping_photo_with_no_exit_is_cut_not_frozen(self) -> None:
        spec = _spec(exit="none")
        spec["photos"][1]["until"] = 1.8
        self.assertEqual(exit_fly_length(spec, 1), 0.0, "'none' has no fly")
        self.assertEqual(_alpha(spec, 1, LEAD_IN + 1.8), 0.0, "the preview cuts it")
        self.assertGreater(_alpha(spec, 1, LEAD_IN + 1.8 - 0.04), 0.0)
        self.assertEqual(_alpha(spec, 0, LEAD_IN + 1.8 + 0.5), 1.0, "the others keep staying to the end")
        win = _windows(spec)[1]
        self.assertAlmostEqual(win[1], LEAD_IN + 1.8, delta=0.01,
                               msg="the render closes the overlay window too, or the last level holds forever")
        self.assertEqual(_windows(spec)[0][1], float("inf"), "a photo with no exit stays to the end of the slide")

    def test_a_stopping_photo_with_an_exit_is_cut_when_its_fly_ends(self) -> None:
        spec = _spec(exit="fade")
        spec["photos"][1]["until"] = 3.2
        self.assertAlmostEqual(exit_start(spec, 1, LEAD_IN), LEAD_IN + 3.2 - exit_fly_length(spec, 1), places=9)
        win = _windows(spec)[1]
        self.assertAlmostEqual(win[1], LEAD_IN + 3.2, delta=0.01,
                               msg="one frame of grace at most, not a whole fly")
        self.assertEqual(_alpha(spec, 1, LEAD_IN + 3.2), 0.0)
        graph = "".join(collage_graph({"collage": spec}, 1280, 720, 25.0,
                                     collage_duration(spec), LEAD_IN, 3, "cb")[0])
        self.assertIn("fade=t=out", graph, "a photo with a fade exit still fades on its way out")


class LanePersistenceTest(unittest.TestCase):
    """`normalize_collage` is the gate a project passes through on its way into and
    out of storage: whatever the lane writes has to come back, rounded once."""

    def test_the_two_fields_are_kept_rounded_and_clamped(self) -> None:
        case = _spec(n=2)
        case["photos"][0]["at"] = 1.23456
        case["photos"][0]["until"] = 2.99999
        case["photos"][1]["at"] = 900
        case["photos"][1]["until"] = -5
        out = normalize_collage({"collage": case})
        self.assertEqual(out["photos"][0]["at"], 1.235)
        self.assertEqual(out["photos"][0]["until"], 3.0)
        self.assertEqual(out["photos"][1]["at"], 600.0, "clamped, not dropped — a lane can be long")
        self.assertNotIn("until", out["photos"][1], "and a nonsense stop is no stop")

    def test_a_stop_that_is_not_after_its_start_is_dropped(self) -> None:
        for until in (0.5, 1.0):
            case = _spec(n=1)
            case["photos"][0]["at"] = 1.0
            case["photos"][0]["until"] = until
            out = normalize_collage({"collage": case})
            self.assertNotIn("until", out["photos"][0], "a window with no width is not a window")
            self.assertEqual(out["photos"][0]["at"], 1.0, "the arrival the user typed stays")

    def test_nothing_is_written_for_an_untouched_photo(self) -> None:
        out = normalize_collage({"collage": _spec(n=2)})
        for photo in out["photos"]:
            self.assertNotIn("at", photo)
            self.assertNotIn("until", photo)


class PopupWiringTest(unittest.TestCase):
    """The lane is a feature only once it is in the popup the user is editing, and
    it has to read the model through the same accessors the render does."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.lane = LANE_TSX.read_text(encoding="utf-8")
        cls.math = LANE_MATH_TS.read_text(encoding="utf-8")
        cls.app = (REPO / "src" / "App.tsx").read_text()
        cls.core = (REPO / "src" / "collageCore.ts").read_text()

    def test_the_lane_asks_the_engine_instead_of_remembering(self) -> None:
        # `photoWindow` is in the list because the lane no longer keeps its own: the pair the block
        # draws is the pair the write freezes, and both are the engine's answer (`windowEnd`), so the
        # bar, the write and the render cannot come to mean three different windows.
        for helper in ("photoWindow", "photoAt", "photoUntil", "exitFlyLength", "entranceLength"):
            self.assertIn(f"{helper}(", self.lane, f"{helper}() must be the lane's source of truth")
        self.assertNotIn("function photoWindow", self.lane,
                         "the lane may read the window, not re-derive it")
        self.assertIn("from './collageCore'", self.lane,
                      "the lane reads the shared engine, so it cannot drift from the render")
        self.assertNotIn("baseDuration", self.lane, "the lane draws windows, it does not schedule them")

    def test_the_lane_moves_on_a_drag_and_measures_its_own_track(self) -> None:
        """The two ways this lane was dead: nothing was listening for the move,
        and the numbers it read came from the lane's outer box (name column, seconds
        column and all) instead of the track under the cursor."""
        self.assertIn("window.addEventListener('pointermove'", self.lane,
                      "a 22 px lane loses the pointer in one frame, so the move lives on the window")
        self.assertIn("window.removeEventListener('pointermove'", self.lane,
                      "…and is taken off again, or every lane in the popup moves with one drag")
        self.assertIn(".closest<HTMLElement>('.collage-window-track')", self.lane,
                      "the ruler the drag is measured across is the row's track")
        self.assertNotIn("lanes.current?.getBoundingClientRect()", self.lane,
                         "the outer box is not a ruler: it also holds the name and value columns")
        self.assertNotIn("setPointerCapture", self.lane,
                         "capture retargets the events the window listener is already handling")
        # …and the ruler's scale belongs in that snapshot. A body drag writes `at` before it writes
        # `until`, and that first write re-derives the slide's length, so a pointer move measured
        # against the *live* span would move the block by the difference between the two rulers
        # instead of by the distance the pointer travelled.
        # (`test_collage_hold_regression.py` covers the freeze itself; this is the component half.)
        self.assertRegex(self.lane, r"drag\.current = \{[\s\S]{0,300}span,",
                         "the span the drag began on is captured with the pointer and the two times")
        self.assertNotIn("(held.rect, span,", self.lane,
                         "the drag maths reads the snapshot, never the live span")

    def test_the_exit_end_of_a_lane_says_which_exit_it_ends(self) -> None:
        self.assertIn("exitChoice(spec, i)", self.lane, "the right edge ends an exit, so it names it")
        self.assertIn("exitMode(spec, i)", self.lane, "…by the name they gave it, flattened where that is all there is")
        self.assertIn("exitFlyLength(spec, i)", self.lane)

    def test_the_lane_snaps_to_the_frames_the_render_renders(self) -> None:
        # The lane's default grid is the renderer's default frame rate. A boundary between
        # two frames is not a choice but a surprise: the browser changes on the number and
        # FFmpeg on the frame, so the bar would show a moment the MP4 never draws. The
        # popup overrides the default with the project's own output rate, which is the
        # other half of the promise.
        self.assertIn("LANE_FPS = 30", self.math,
                      "the render assumes 30 frames a second when the project says nothing")
        self.assertRegex(self.math.replace(" ", ""), r"Math\.round\(t\*fps\)/fps")
        self.assertIn("MIN_WINDOW = 0.12", self.math)

    def test_the_popup_mounts_the_lane_in_the_timing_group(self) -> None:
        self.assertIn("import { CollageTimingLanes } from './CollageTimingLanes'", self.app)
        self.assertIn("<CollageTimingLanes", self.app)
        head = self.app.index("When each photo is on screen")
        mount = self.app.index("<CollageTimingLanes")
        self.assertLess(head, mount, "the lane sits under the head that explains it")
        self.assertLess(mount, self.app.index("collage-timing-total", mount),
                        "and inside Photo size & timing, where the per-photo waits already live")

    def test_the_popup_writes_both_fields_as_seconds(self) -> None:
        self.assertIn("'at' | 'until'", self.app, "setPhotoLane has to accept the lane's two fields")
        self.assertIn("lane === 'at' || lane === 'until'", self.app,
                     "a timing write stays on its own row instead of expanding over the selection")
        self.assertIn("writePhotoWindow(specNow(), index, lane, value)", self.app,
                      "and it goes through the engine that pins the windows on screen")
        # The rounding is the engine's now, so there is one clamp for the lane, the stepper and the
        # group drag to share. `backend/app/collage.py` normalises the same way on load.
        self.assertRegex(self.core, r"Math\.round\(Math\.min\(600[^\n]*\) \* 1000\) / 1000")
        self.assertRegex(self.app, r"<CollageTimingLanes[\s\S]{0,400}onChange=\{\(i, lane, value\) => setPhotoLane")

    def test_the_hold_control_says_which_number_is_in_charge(self) -> None:
        """The hold is a floor under the schedule, not an addition to an authored edge — a rule with
        two visible outcomes, and the person meets it as one number in the summary line. So the copy
        has to be derived from the engine and to name the case it is describing: a remembered number
        here would be a sentence that lies about somebody's film."""
        self.assertIn("const pinnedEnd = photos.length ? Math.round(baseDuration(spec) * 100) / 100 : 0", self.app,
                      "the slide's end comes from baseDuration(), the same accessor the render uses")
        self.assertIn("const heldOpen = pinnedEnd > scheduleEnd", self.app,
                      "and which of the two wins is computed, not assumed")
        self.assertIn("title={holdHint}", self.app, "the stepper's tooltip changes with the answer")
        self.assertIn("the hold is the floor under the schedule", self.app)
        self.assertIn("an authored edge is an edge", self.app)
        self.assertIn("${holdNote}", self.app, "the summary line interpolates the case, it does not hard-code one")
        self.assertIn("const cutInside = photos.some((ph, i) => (ph.until ?? Infinity) < scheduleEnd", self.app,
                      "a stop written inside the hold is the third case, and it is detected")

    def test_both_normalisers_round_and_validate_the_same_way(self) -> None:
        self.assertIn("Math.round(Math.max(0, Math.min(600, at)) * 1000) / 1000", self.core)
        self.assertIn("rawUntil <= at", self.core, "a stop that is not after its start is dropped in the editor too")
        backend = (REPO / "backend" / "app" / "collage.py").read_text()
        self.assertIn('entry["at"] = at', backend)
        self.assertIn('entry["until"] = until', backend)



class LaneSelectionSurfaceTest(unittest.TestCase):
    """The group is chosen in the lane, edits everything, and is visible on the preview.

    These are the three ways the feature could be half-built, so each is pinned against
    the source of the component that has to do it: a checkbox that only highlights a
    row, an entrance picker that writes to the lead photo alone, or a selection nobody
    can see while they are changing it.
    """

    def setUp(self) -> None:
        self.lanes = (REPO / "src" / "CollageTimingLanes.tsx").read_text(encoding="utf-8")
        self.app = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")

    def test_the_lane_offers_a_checkbox_a_number_and_a_select_all(self) -> None:
        self.assertIn('aria-label="Select every photo"', self.lanes, "the header's box is the only Select all")
        self.assertIn('type="checkbox" checked={on}', self.lanes)
        self.assertIn("<i onClick={click(i)}", self.lanes, "the number itself selects that photo alone")
        self.assertIn("el.indeterminate", self.lanes, "a partly checked column must not read as 'all'")
        self.assertIn("selected: number[]", self.lanes)
        self.assertNotIn("onSelect:", self.lanes, "the lane no longer owns a single index")

    def test_a_group_drag_and_a_group_reset_go_to_every_member(self) -> None:
        self.assertIn("if (!selected.includes(index)) onSelected([index])", self.lanes,
                      "dragging a row that is in the group must not dissolve the group")
        self.assertIn("const moved = groupShift(", self.lanes)
        self.assertIn("held.group.forEach", self.lanes)
        self.assertIn("const clearWindows = (index: number) => {", self.lanes)
        self.assertIn("const list = selected.includes(index) && selected.length > 1 ? selected : [index]", self.lanes,
                      "auto and double-click undo the group you are in, not just the row you touched")

    def test_every_panel_writer_expands_through_the_selection(self) -> None:
        for name in ("setPhotoFrame", "setPhotoShape", "setPhotoMotionField", "clearPhotoLanes",
                     "rotateFreePhoto", "setSize", "setPhotoLane"):
            self.assertIn(f"const {name} = (", self.app, name)
        wrapped = [line for line in self.app.splitlines() if "=> forSelected(" in line]
        self.assertGreaterEqual(len(wrapped), 7,
                               "each writer takes the same signature it always had and fans out inside — so no call site can forget the group")
        self.assertIn("const turnSelectedPhoto = (index: number, delta: number)", self.app,
                      "the turn buttons turn each photo from where it stands, not to one angle")
        self.assertIn("photoSelection.length > 1 ? `${photoSelection.length} photos`", self.app,
                      "the panel says how many it is editing")

    def test_the_selected_photos_are_dotted_on_the_preview(self) -> None:
        """A ring for every photo in the group — not only for the lead, and not on the mat.

        A mat rides its own entrance: it is transparent before it arrives, gone after
        its exit, and a mask reveal clips away anything drawn on it. A ring that lives
        on the mat is therefore invisible exactly when a person is deciding which
        photos to group, so the marks are siblings of the mats and loop over the whole
        selection.
        """
        self.assertIn("for (const mark of marks)", self.app, "one ring per selected photo, not one per selection")
        self.assertIn("const marks = useMemo(", self.app, "a stable list, so the clock subscription does not rebuild every frame")
        self.assertIn("ringRefs.current[mark]", self.app, "the ring is a sibling of the mats, never a border on them")
        self.assertIn("ringRefs.current[i] = el", self.app)
        self.assertIn("{marks.map(i => <div key={`ring-${i}`}", self.app)
        self.assertIn("i === selectIndex ? ' lead'", self.app,
                      "the photo the panel reads its numbers from keeps the heavier ring")
        self.assertIn("collage-selected-which", self.app, "and which ones, in words, beside the panel's title")
        self.assertNotIn("' marked' : ''", self.app, "the mat's own outline was dropped rather than doubling up with the ring")
        css = (REPO / "src" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".collage-select-ring:not(.lead){border-width:3px;border-style:dashed;border-color:#d9b35d}", css,
                      "the rest of the group in the lanes' gold, so a row and its picture match")
        self.assertIn(".collage-window-row.lead{outline:", css)

    def test_the_mixed_state_is_told_rather_than_guessed(self) -> None:
        self.assertIn("mixed={mixedOn(i => photos[i].anim)}", self.app)
        self.assertIn("mixed={mixedOn(i => photos[i].exit)}", self.app)
        picker = (REPO / "src" / "AnimPicker.tsx").read_text(encoding="utf-8")
        self.assertIn("mixed ? 'Mixed' : value === undefined ? PHASE.choose : label", picker,
                      "the chip says the photos disagree instead of naming one of them")


class GroupWriteBurstTest(unittest.TestCase):
    """Several writes in one interaction must add up instead of replacing each other.

    A group edit walks the selection photo by photo, a lane drag writes the entrance and
    then the exit, and React does not re-render in between — so every write in the burst
    starts from the same snapshot unless the popup keeps what it last wrote. The driver
    replays a burst against `beginWrite`/`recordWrite`, which is the code the popup's
    `setSpec` runs, so this measures the composition rather than the intention.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.node = shutil.which("node")
        if not cls.node or not DRIVER.exists():
            raise unittest.SkipTest("needs node and the lane math driver")
        cls.app = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")

    def _run(self, cases: list[dict]) -> list[dict]:
        proc = subprocess.run(
            [self.node, "--experimental-strip-types", str(DRIVER)],
            input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=180,
        )
        if proc.returncode != 0:
            self.fail(f"lane math driver failed: {proc.stderr.strip()[:2000]}")
        return json.loads(proc.stdout)

    def test_a_group_edit_lands_on_every_photo_it_visited(self) -> None:
        got = self._run([{
            "script": [
                {"render": {"token": "A", "spec": {"photos": [{}, {}, {}]}}},
                {"lane": {"index": 0, "key": "anim", "value": "fade"}},
                {"lane": {"index": 1, "key": "anim", "value": "fade"}},
                {"lane": {"index": 2, "key": "anim", "value": "fade"}},
            ]
        }])[0]["burst"]
        self.assertEqual(got[0]["seen"], {"photos": [{}, {}, {}]}, "the burst starts where the item stands")
        sent = got[-1]["sent"]
        self.assertEqual([photo.get("anim") for photo in sent["photos"]], ["fade", "fade", "fade"],
                         "one write per photo, and the last one must not undo the first two")

    def test_both_edges_of_a_window_survive_one_another(self) -> None:
        got = self._run([{
            "script": [
                {"render": {"token": "A", "spec": {"photos": [{"anim": "fade"}]}}},
                {"write": {"at": 2}},
                {"write": {"until": 4}},
            ]
        }])[0]["burst"]
        sent = got[-1]["sent"]
        self.assertEqual(sent, {"photos": [{"anim": "fade"}], "at": 2, "until": 4},
                         "the field written first is still there, and so is the photo list")

    def test_the_buffer_is_dropped_once_the_item_catches_up(self) -> None:
        got = self._run([{
            "script": [
                {"render": {"token": "A", "spec": {"photos": [{"anim": "fade"}]}}},
                {"write": {"at": 2}},
                {"render": {"token": "B", "spec": {"photos": [{"anim": "fade"}], "at": 2, "duration": 9}}},
                {"write": {"until": 4}},
            ]
        }])[0]["burst"]
        self.assertEqual(got[2]["seen"]["duration"], 9, "a new item's value is the truth, buffer or not")
        self.assertEqual(got[-1]["sent"], {"photos": [{"anim": "fade"}], "at": 2, "until": 4, "duration": 9},
                         "and the next write builds on it instead of resurrecting what was dropped")

    def test_a_render_that_arrives_first_keeps_the_write_in_flight(self) -> None:
        # A re-render from something else (another field, a clock tick) must not roll a
        # drag back to where it started while the pointer is still down.
        got = self._run([{
            "script": [
                {"render": {"token": "A", "spec": {"photos": [{"n": 1}]}}},
                {"write": {"at": 2}},
                {"render": {"token": "A", "spec": {"photos": [{"n": 1}]}}},
            ]
        }])[0]["burst"]
        self.assertEqual(got[2]["seen"], {"photos": [{"n": 1}], "at": 2})

    def test_a_popup_that_writes_nothing_reads_the_item(self) -> None:
        got = self._run([{
            "script": [{"render": {"token": "A", "spec": {"photos": [{"n": 1}], "layout": "grid"}}}]
        }])[0]["burst"]
        self.assertEqual(got[0]["seen"], {"photos": [{"n": 1}], "layout": "grid"})
        self.assertNotIn("livePatch({ collage: { ...spec", self.app,
                        "no write may compose on the render's snapshot again")

    def test_every_group_writer_builds_on_the_live_list(self) -> None:
        for name in ("setPhotoFrame", "setPhotoShape", "setPhotoLane", "setPhotoMotionField",
                     "setPhotoMotionAmount", "clearPhotoLanes", "rotateFreePhoto", "turnSelectedPhoto",
                     "setSize", "movePhotoTarget", "turnPhotoTarget"):
            start = self.app.index(f"const {name} = (")
            body = self.app[start:start + 1400]
            self.assertIn("photosNow()", body, f"{name} reads the list the last write left")
        self.assertIn("const hasExit = exitChosen !== 'none' || photos.some(", self.app,
                      "a read for the panel keeps reading what this render was drawn with")
        self.assertIn("const photos = spec.photos ?? []", self.app)
        self.assertIn("const photosNow = (): CollagePhoto[] => specNow().photos ?? []", self.app)


class LaneMathTest(unittest.TestCase):
    """The lane's cursor↔second mapping, executed from the module the component
    uses — a pure function is only a promise until something outside it calls it."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.node = shutil.which("node")
        if not cls.node or not DRIVER.exists():
            raise unittest.SkipTest("needs node and the lane math driver")

    def _run(self, cases: list[dict]) -> list[dict]:
        proc = subprocess.run(
            [self.node, "--experimental-strip-types", str(DRIVER)],
            input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=180,
        )
        if proc.returncode != 0:
            self.fail(f"lane math driver failed: {proc.stderr.strip()[:2000]}")
        return json.loads(proc.stdout)

    def test_the_selection_rules_are_one_thing_for_every_control(self) -> None:
        """Checkbox, number and Shift-range: one implementation, four call sites.

        The lane's checkbox, its number cell, the chip strip and the preview all let
        a person pick which photos the panel edits. If any one of them decided its own
        modifier rules, the popup would mean different things in different halves — so
        they share `nextSelection`, and this measures the sharing.
        """
        got = self._run([
            {"sel": [], "index": 2, "mode": "single", "count": 5},
            {"sel": [2], "index": 2, "mode": "single", "count": 5},
            {"sel": [2], "index": 4, "mode": "single", "count": 5},
            {"sel": [1, 3], "index": 3, "mode": "toggle", "count": 5},
            {"sel": [1, 3], "index": 2, "mode": "toggle", "count": 5},
            {"sel": [1], "index": 4, "mode": "range", "count": 5},
            {"sel": [], "index": 3, "mode": "range", "count": 5},
            {"sel": [1], "index": 9, "mode": "toggle", "count": 5},
            {"sel": [1, 7, -2, 1.5], "index": 2, "mode": "toggle", "count": 5},
            {"sel": [0], "index": 1, "mode": "toggle", "count": 0},
        ])
        self.assertEqual(got[0]["selection"], [2], "a click on nothing selected picks that one")
        self.assertEqual(got[1]["selection"], [], "clicking the only selected photo again lets it go")
        self.assertEqual(got[2]["selection"], [4], "a plain click means this one only")
        self.assertEqual(got[3]["selection"], [1], "the checkbox unchecks: it removes, it does not replace")
        self.assertEqual(got[4]["selection"], [1, 2, 3], "and adds in index order, so the lead photo stays the lead")
        self.assertEqual(got[5]["selection"], [1, 2, 3, 4], "Shift extends from the last thing clicked")
        self.assertEqual(got[6]["selection"], [3], "with nothing to extend from, Shift is just a click")
        self.assertEqual(got[7]["selection"], [1], "an index outside the pile is not a photo")
        self.assertEqual(got[8]["selection"], [1, 2], "stored junk drops out rather than reaching the spec")
        self.assertEqual(got[9]["selection"], [], "a collage with no photos has no selection")

    def test_a_group_drag_shifts_every_member_by_what_the_anchor_moved(self) -> None:
        """A body drag moves the selection together: same shift, own width, own clamp."""
        track = {"left": 0.0, "width": 600.0}
        span = 60.0
        got = self._run([
            {"rect": track, "span": span, "from": 100.0, "to": 130.0,
             "anchor": {"at": 10.0, "until": 20.0}, "others": [{"at": 0.0, "until": 5.0}, {"at": 55.0, "until": 58.0}]},
            {"rect": track, "span": span, "from": 100.0, "to": 20.0,
             "anchor": {"at": 10.0, "until": 20.0}, "others": [{"at": 2.0, "until": 6.0}]},
            {"rect": track, "span": span, "from": 100.0, "to": 700.0,
             "anchor": {"at": 40.0, "until": 50.0}, "others": [{"at": 12.0, "until": 14.0}]},
            {"rect": track, "span": span, "from": 100.0, "to": 130.0,
             "anchor": {"at": 10.0, "until": 20.0}, "others": []},
        ])
        self.assertEqual(got[0]["group"], [{"at": 3.0, "until": 8.0}, {"at": 57.0, "until": 60.0}],
                         "3 s right: the short window keeps its 5 s, the far one stops at the end of the lane")
        self.assertEqual(got[1]["group"], [{"at": 0.0, "until": 4.0}],
                         "the group stops with the anchor instead of sliding into negative time")
        self.assertEqual(got[2]["group"], [{"at": 22.0, "until": 24.0}],
                         "and at the far end the anchor was clamped to 50, so the group shifts by 10 and no further")
        self.assertEqual(got[3]["group"], [], "one photo selected is exactly the old single drag")


        span = 60.0
        track = {"left": 140.0, "width": 660.0}
        got = self._run([
            {"rect": track, "span": span, "x": 140.0},
            {"rect": track, "span": span, "x": 470.0},
            {"rect": track, "span": span, "x": 800.0},
            {"rect": {"left": 0.0, "width": 660.0}, "span": span, "x": 330.0},
            {"rect": {"left": 140.0, "width": 898.0}, "span": span, "x": 470.0},
        ])
        self.assertAlmostEqual(got[0]["secondsAt"], 0.0, places=6)
        self.assertAlmostEqual(got[1]["secondsAt"], 30.0, places=6)
        self.assertAlmostEqual(got[2]["secondsAt"], 60.0, places=6)
        # the same offset in seconds for the same place on the track, whichever
        # column layout the popup happens to have
        self.assertAlmostEqual(got[3]["secondsAt"], got[1]["secondsAt"], places=6,
                               msg="a drag must not depend on where the lane starts on the page")
        self.assertAlmostEqual(got[4]["secondsAt"], 22.05, delta=0.02,
                               msg="across the outer box the same click is 22 s, not 30 s — the whole bug")
        self.assertLess(got[4]["secondsAt"], 30.0,
                           "measuring the track is the whole point: the outer box said 22s here")

    def test_a_drag_measures_travel_not_absolute_position(self) -> None:
        track = {"left": 140.0, "width": 660.0}
        got = self._run([
            {"rect": track, "span": 60, "from": 300, "to": 366, "at": 1.0, "until": 4.0},
            {"rect": track, "span": 60, "from": 300, "to": 366, "at": 57, "until": 59},
            {"rect": track, "span": 60, "from": 300, "to": 240, "at": 1.0, "until": 4.0},
            {"rect": track, "span": 60, "from": 300, "to": 366, "at": 1.0, "until": 1.02},
        ])
        # 66 px of travel on a 660 px track across a 60 s lane is 6 seconds
        self.assertAlmostEqual(got[0]["move"]["at"], 7.0, places=6)
        self.assertAlmostEqual(got[0]["move"]["until"], 10.0, places=6,
                               msg="the window keeps the width the person set")
        self.assertAlmostEqual(got[1]["move"]["until"], 60.0, places=6, msg="…and stops at the lane")
        self.assertAlmostEqual(got[1]["move"]["at"], 58.0, places=6)
        self.assertAlmostEqual(got[2]["move"]["at"], 0.0, places=6, msg="and never goes negative")
        self.assertAlmostEqual(got[3]["move"]["until"] - got[3]["move"]["at"], 0.12, places=6,
                               msg="two frames is the shortest window worth writing")

    def test_the_edges_pin_and_clamp_the_other_end(self) -> None:
        track = {"left": 140.0, "width": 660.0}
        got = self._run([
            # Shift-click at 15 s on a 60 s lane with room, then at 59 s on a photo
            # whose stop is already at 4 s
            {"rect": track, "span": 60, "x": 305.0, "at": 1.0, "until": 20.0},
            {"rect": track, "span": 60, "x": 790.0, "at": 1.0, "until": 4.0},
            # Ctrl-click before the arrival, and one edge dragged past the other
            {"rect": track, "span": 60, "from": 0, "to": 0, "at": 10.0, "until": 4.0},
            {"rect": track, "span": 60, "from": 300, "to": 700, "at": 1.0, "until": 4.0},
        ])
        self.assertAlmostEqual(got[0]["pinStart"], 15.0, places=6,
                               msg="Shift-click pins the arrival where the pointer is")
        self.assertAlmostEqual(got[0]["pinStop"], 15.0, places=6,
                               msg="Ctrl-click pins the departure where the pointer is — the end of the fly")
        self.assertAlmostEqual(got[1]["pinStart"], 3.88, places=6,
                               msg="a pinned start stops short of its stop, never past it")
        self.assertLessEqual(got[1]["pinStart"], 4.0 - 0.12 + 1e-9,
                             "a start cannot pass the stop it is paired with")
        self.assertGreaterEqual(got[2]["pinStop"], 10.0 + 0.12 - 1e-9)
        self.assertLessEqual(got[3]["edgeStart"], 4.0 - 0.12 + 1e-9)
        self.assertAlmostEqual(got[3]["edgeEnd"], 40.3666666667, places=6,
                               msg="the other edge does not move when one is dragged, and the one that "
                                   "does lands on a whole frame (40.3636 s snapped to 1/30 s)")

    def test_an_unusable_track_maps_to_zero_instead_of_a_division(self) -> None:
        got = self._run([
            {"rect": None, "span": 60, "x": 400},
            {"rect": {"left": 0, "width": 0}, "span": 60, "x": 400},
            {"rect": {"left": 0, "width": 660}, "span": 0, "x": 400},
            {"rect": {"left": 0, "width": 660}, "span": 60, "snap": 1.237},
        ])
        self.assertEqual([g["secondsAt"] for g in got[:3]], [0.0, 0.0, 0.0])
        self.assertAlmostEqual(got[3]["snap"], 1.2333333333, places=9, msg="a thirtieth of a second is the grid")


class FourBoundaryLaneTests(unittest.TestCase):
    """The bar's four handles, measured: `start → land → leave → gone`.

    The lane that shipped could only say when a photo appears and when it is gone, so a
    person who wanted the entrance to finish before the picture sits still — or wanted to
    move a departure without moving its length — had no handle for it. Four authored times
    is the model both engines now share (`photo_window()` in `collage.py`, `photoEdges()`
    in `collageCore.ts`), and this measures the pointer maths that writes them against an
    independent transcription of the rules it is meant to implement: hold the neighbours,
    keep the gap, stay inside the lane, land on a whole frame.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.node = shutil.which("node")
        if not cls.node or not DRIVER.exists():
            raise unittest.SkipTest("needs node and the lane math driver")

    def _run(self, cases: list[dict]) -> list[dict]:
        proc = subprocess.run(
            [self.node, "--experimental-strip-types", str(DRIVER)],
            input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=180,
        )
        if proc.returncode != 0:
            self.fail(f"lane math driver failed: {proc.stderr.strip()[:2000]}")
        return json.loads(proc.stdout)

    @staticmethod
    def _snap(t: float, fps: float = 30.0) -> float:
        """The grid, transcribed: `Math.round` is `floor(x + 0.5)`, which is not what
        Python's banker's `round` does on a half-frame, and a transcription that disagreed
        about that would report a defect where there is none."""
        return math.floor(t * fps + 0.5) / fps

    @staticmethod
    def _expect(win: dict, edge: str, target: float, span: float, gap: float = 0.12) -> dict:
        out = dict(win)
        if edge == "start":
            out["start"] = max(0.0, min(target, win["land"] - gap))
        elif edge == "land":
            out["land"] = min(span, max(target, win["start"] + gap))
        elif edge == "leave":
            out["leave"] = min(win["gone"] - gap, max(target, win["land"]))
        else:
            out["gone"] = min(span, max(target, win["leave"] + gap))
        return out

    @staticmethod
    def _handle(edge: str) -> str:
        return f"{edge[0].upper()}{edge[1:]}"

    def test_each_boundary_moves_and_holds_its_neighbours(self) -> None:
        """660 px across a 60 s lane: 66 px is 6 seconds, and one handle moves alone."""
        track = {"left": 140.0, "width": 660.0}
        span = 60.0
        win = {"start": 1.0, "land": 9.0, "leave": 20.0, "gone": 26.0}
        moves = [("start", 366), ("start", 234), ("land", 366), ("land", 234),
                 ("leave", 366), ("leave", 234), ("gone", 366), ("gone", 234),
                 ("start", 700), ("gone", 100), ("leave", 700), ("land", 100), ("gone", 700)]
        cases = [{"rect": track, "span": span, "from": 300, "to": to, "window": win, "edge": edge}
                 for edge, to in moves]
        got = self._run(cases)
        for (edge, to), case, one in zip(moves, cases, got):
            travel = (to - 300) / 660.0 * span
            want = self._expect(win, edge, self._snap(win[edge] + travel, 30), span)
            handle = f"drag{self._handle(edge)}"
            for key in ("start", "land", "leave", "gone"):
                self.assertAlmostEqual(one["window"][handle][key], want[key], places=6,
                                       msg=f"{edge} dragged to x={to}: {key}")
                if key != edge:
                    self.assertAlmostEqual(one["window"][handle][key], win[key], places=6,
                                           msg=f"{edge} dragged to x={to} must not move {key}")
        # the clamps, spelled out: free travel, the lane's own ends, and the neighbour rules
        clamps = {
            "start +6": (0, 7.0), "start -6": (1, 0.0), "land +6": (2, 15.0), "land -6": (3, 3.0),
            "leave +6": (4, 25.88), "leave -6": (5, 14.0),
            "gone +6": (6, 32.0), "gone -6": (7, 20.12),
            "start past its land": (8, 8.88), "gone before its leave": (9, 20.12),
            "leave past its gone": (10, 25.88), "land squeezed shut": (11, 1.12),
            "gone past the ruler": (12, 60.0),
        }
        for label, (index, value) in clamps.items():
            edge = moves[index][0]
            self.assertAlmostEqual(got[index]["window"][f"drag{self._handle(edge)}"][edge], value, places=6,
                                   msg=f"{label} on a 660 px track over a 60 s lane")

    def test_the_body_slide_keeps_every_span_inside_the_window(self) -> None:
        """Dragging a bar means "play this photo later", not "retime its entrance": the four
        boundaries shift together and the three spans come out unchanged."""
        track = {"left": 0.0, "width": 600.0}
        span = 60.0
        win = {"start": 2.0, "land": 3.0, "leave": 5.0, "gone": 5.5}
        got = self._run([
            {"rect": track, "span": span, "from": 100, "to": 150, "window": win},
            {"rect": track, "span": span, "from": 100, "to": 20, "window": win},
            {"rect": track, "span": span, "from": 100, "to": 900, "window": win},
            {"rect": track, "span": span, "from": 100, "to": 900, "window": win,
             "others": [{"start": 0.0, "land": 1.0, "leave": 2.0, "gone": 40.0},
                        {"start": 55.0, "land": 56.0, "leave": 57.0, "gone": 58.0}]},
        ])
        moved = got[0]["window"]["slide"]
        self.assertAlmostEqual(moved["start"], 7.0, places=6, msg="50 px of a 600 px track over 60 s is 5 s")
        self.assertEqual([round(moved[k] - win[k], 6) for k in ("land", "leave", "gone")], [5.0, 5.0, 5.0])
        self.assertEqual([round(moved[b] - moved[a], 6) for a, b in
                          (("start", "land"), ("land", "leave"), ("leave", "gone"))],
                         [1.0, 2.0, 0.5], msg="the entrance, the hold and the fly are the person's")
        self.assertAlmostEqual(got[1]["window"]["slide"]["start"], 0.0, places=6, msg="never before the lane")
        # 3.5 s wide on a 60 s ruler, so the furthest its start can go is 56.5
        far = got[2]["window"]["slide"]
        self.assertAlmostEqual(far["start"], 56.5, places=6, msg="a bar stops at the end of the ruler…")
        self.assertAlmostEqual(far["gone"], 60.0, places=6, msg="…with its whole fly still inside it")
        group = got[3]["window"]["slideGroup"]
        # the first member is 40 s wide, so its start can only reach 20 s
        self.assertEqual([round(row["start"], 6) for row in group], [20.0, 57.0],
                         "the same shift for every member, each clamped against the lane on its own")
        self.assertEqual([round(row["gone"] - row["start"], 6) for row in group], [40.0, 3.0],
                         "a member keeps its own entrance, hold and fly when it is stopped by the end")

    def test_a_click_pins_one_boundary_at_the_pointer(self) -> None:
        track = {"left": 0.0, "width": 600.0}
        span = 60.0
        win = {"start": 1.0, "land": 2.0, "leave": 5.0, "gone": 6.0}
        pins = [(edge, x) for edge in ("start", "land", "leave", "gone") for x in (250.0, 5.0, 595.0)]
        cases = [{"rect": track, "span": span, "x": x, "window": win, "edge": edge} for edge, x in pins]
        got = self._run(cases)
        for (edge, x), case, one in zip(pins, cases, got):
            t = max(0.0, min(span, x / 600.0 * span))
            want = self._expect(win, edge, self._snap(t, 30), span)
            handle = f"pin{self._handle(edge)}"
            for key in ("start", "land", "leave", "gone"):
                self.assertAlmostEqual(one["window"][handle][key], want[key], places=6,
                                       msg=f"pin {edge} at x={x}: {key}")
        read = {(edge, x): one["window"][f"pin{self._handle(edge)}"][edge]
                for (edge, x), one in zip(pins, got)}
        self.assertAlmostEqual(read[("land", 250.0)], 25.0, places=6, msg="a click pins that boundary")
        self.assertAlmostEqual(read[("start", 5.0)], 0.5, places=6, msg="…at the pointer, on the grid")
        self.assertAlmostEqual(read[("start", 250.0)], 1.88, places=6,
                               msg="…and not past the boundary in front of it")
        self.assertAlmostEqual(read[("gone", 595.0)], 59.5, places=6, msg="a click near the end is honoured")
        self.assertAlmostEqual(read[("leave", 595.0)], 5.88, places=6,
                               msg="…but a departure still stops short of its own cut")

    def test_a_cut_leaves_no_fly_to_protect(self) -> None:
        """A photo with no exit ends on a cut, so `leave` and `gone` are allowed to touch:
        the gap is the caller's, not a constant the module insists on."""
        track = {"left": 0.0, "width": 600.0}
        span = 60.0
        win = {"start": 1.0, "land": 2.0, "leave": 5.0, "gone": 5.0}
        cases = [{"rect": track, "span": span, "from": 300, "to": 240, "window": win,
                  "edge": "gone", "gap": gap} for gap in (0.0, 0.12)]
        got = self._run(cases)
        self.assertAlmostEqual(got[0]["window"]["dragGone"]["gone"], 5.0, places=6,
                               msg="with gap 0 the cut sits on its own departure, no fly at all")
        self.assertAlmostEqual(got[1]["window"]["dragGone"]["gone"], 5.12, places=6,
                               msg="with a gap the fly keeps its minimum instead of inverting")
        self.assertAlmostEqual(got[0]["window"]["gap"], 0.0, places=6)
        self.assertAlmostEqual(self._run([{"rect": track, "span": span, "from": 0, "to": 0,
                                           "window": win, "edge": "land", "gap": 7.0}])[0]["window"]["gap"],
                               7.0, places=6, msg="the gap is reported, not invented per caller")

    def test_the_grid_is_the_projects_frame_rate_not_a_constant(self) -> None:
        """The same drag on a 24 fps lane and a 60 fps lane lands on different seconds, and
        both are whole frames of the MP4 that will be rendered."""
        track = {"left": 0.0, "width": 1200.0}
        span = 12.0
        win = {"start": 1.0, "land": 2.0, "leave": 5.0, "gone": 6.0}
        rates = (24, 25, 30, 50, 60)
        cases = [{"rect": track, "span": span, "from": 600, "to": 610, "window": win,
                  "edge": "gone", "fps": fps} for fps in rates]
        got = self._run(cases)
        seen = {}
        for fps, one in zip(rates, got):
            value = one["window"]["dragGone"]["gone"]
            seen[fps] = value
            self.assertAlmostEqual(value * fps, round(value * fps), places=5,
                                   msg=f"{value}s is not a whole frame at {fps} fps")
            self.assertAlmostEqual(value, self._snap(6.1, fps), places=9)
        self.assertAlmostEqual(seen[24], 6.083333, places=5, msg="a 1/24 s grid")
        self.assertAlmostEqual(seen[25], 6.12, places=5, msg="a 1/25 s grid")
        self.assertAlmostEqual(seen[30], 6.1, places=5, msg="and the default 1/30 s grid")
        self.assertNotEqual(seen[24], seen[30],
                            msg="a lane that ignored the project's rate would offer frames the MP4 never has")
        self.assertAlmostEqual(self._run([{"rect": track, "span": span, "from": 600, "to": 610,
                                           "window": win, "edge": "gone"}])[0]["window"]["dragGone"]["gone"],
                               seen[30], places=9, msg="no rate asked means the lane's own default")

    def test_the_engine_and_the_bar_agree_on_the_same_four_numbers(self) -> None:
        """The bar's zones come from the engine's `photo_window`, so the handles cannot drift
        from what the render clips its overlays to — and the four authored fields round-trip
        through the engine's own gate with the order rules both gates share."""
        spec = normalize_collage({"collage": {
            "layout": "grid", "animation": "drop", "exit": "sweep", "hold": 2.0, "seed": 7,
            "photos": [
                {"path": "a.jpg", "delay": 0.4},
                {"path": "b.jpg", "delay": 0.4, "at": 1.0, "land": 3.0, "leave": 4.5, "until": 5.2},
                {"path": "c.jpg", "delay": 0.4, "at": 0.5, "land": 0.52},   # floors, does not cross
                {"path": "d.jpg", "delay": 0.4, "exit": "none", "leave": 3.0, "until": 9.0},
                {"path": "e.jpg", "delay": 0.4, "at": 2.0, "land": 1.0, "leave": 9.0, "until": 3.0},
            ],
        }})
        self.assertIsNotNone(spec)
        windows = [photo_window(spec, i) for i in range(5)]
        # the order the bar draws is the order the engine computes
        for win in windows:
            self.assertLessEqual(win["start"], win["land"] + 1e-9)
            self.assertLessEqual(win["land"], win["leave"] + 1e-9)
            self.assertLessEqual(win["leave"], win["gone"] + 1e-9)
        self.assertAlmostEqual(windows[1]["land"] - windows[1]["start"], 2.0, places=6,
                               msg="an authored `land` outranks the animation's own length")
        self.assertAlmostEqual(windows[1]["gone"] - windows[1]["leave"], 0.7, places=6,
                               msg="`leave` → `until` is the fly, read straight off the bar")
        self.assertAlmostEqual(windows[2]["land"] - windows[2]["start"], MIN_ENTRANCE_WINDOW, places=6,
                               msg="a window dragged shut floors instead of running backwards")
        self.assertAlmostEqual(windows[3]["leave"], 3.0, places=6)
        self.assertAlmostEqual(windows[3]["gone"], 3.0, places=6,
                               msg="a cut: the photo simply stops being composited at `leave`")
        kept = spec["photos"][4]
        self.assertNotIn("land", kept, "an arrival before its own start is not a timing")
        self.assertNotIn("leave", kept, "a departure after the stop is not a timing")
        self.assertAlmostEqual(windows[4]["gone"], windows[4]["leave"] + exit_fly_length(spec, 4), places=6)
        # and the slide ends where the last bar ends — no reserve behind it
        self.assertAlmostEqual(collage_duration(spec), round(max(w["gone"] for w in windows), 2), places=6,
                               msg="the bar's right edge is the truth about the MP4's length")



class AuthorArrivalsTest(unittest.TestCase):
    """What the new interface writes when it is asked to make arrivals longer — and whether the engine
    then reads that length back.

    The report was that moving the `arrived` line does not change the animation. It does: in both
    engines an authored `land` outranks the speed multiplier, which `test_collage_normalize.py` and
    `test_collage_photo_window.py` already pin. What the interface offered *besides* that was an
    entrance speed slider which an authored `arrived` silently overrides — so the control that keeps
    working is the one people assume is in charge, and the one they drag looks inert. The speed is gone
    from this interface; the arrival is written in seconds, into the same field the bar drags. This
    class is the round trip: starts in, `land` out, length back from the engine.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.node = shutil.which("node")
        if not cls.node or not DRIVER.exists():
            raise unittest.SkipTest("needs node and the lane math driver")
        cls.v2 = (REPO / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")

    def _run(self, cases: list[dict]) -> list[dict]:
        proc = subprocess.run(
            [self.node, "--experimental-strip-types", str(DRIVER)],
            input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=180,
        )
        if proc.returncode != 0:
            self.fail(f"lane math driver failed: {proc.stderr.strip()[:2000]}")
        return json.loads(proc.stdout)

    MIN = 0.12
    # Every start here is one the bar can actually produce. The two it cannot produce — a start below
    # zero, a start it cannot read — get their own tests below, with their own expected numbers, because
    # the writer's fallback for those is deliberately not the engine's.
    CASES = [
        # staggered starts: the same *length* for each photo, not one shared instant
        {"arrivals": {"starts": [0.4, 2.2, 5.0], "seconds": 1.2, "min": MIN}},
        {"arrivals": {"starts": [0.0, 1.0], "seconds": 0.3, "min": MIN}},
        # a pile whose first photo lands on the stagger's own beat
        {"arrivals": {"starts": [0.0, 0.15, 0.3], "seconds": 0.9, "min": MIN}},
        # below the floor, and a window dragged shut: still a runnable animation
        {"arrivals": {"starts": [3.0], "seconds": 0.0, "min": MIN}},
        {"arrivals": {"starts": [3.0], "seconds": -4, "min": MIN}},
        # above the ceiling the writer falls back to — the *default* ceiling, with no `max` given, so a
        # raised fallback cannot hide behind an explicit one — and nonsense
        {"arrivals": {"starts": [0.5], "seconds": 90, "min": MIN}},
        {"arrivals": {"starts": [0.5], "seconds": None, "min": MIN}},
    ]
    LANDS = [[1.6, 3.4, 6.2], [0.3, 1.3], [0.9, 1.05, 1.2], [3.12], [3.12], [20.5], [0.62]]
    LENGTHS = [1.2, 0.3, 0.9, MIN, MIN, 20.0, MIN]

    def test_the_pile_control_names_the_photo_it_measured(self) -> None:
        """A pile-wide row reads one photo's length back to show what it is setting. It has to say which
        photo, and say it differently when the photo it picked is not the first one."""
        got = self._run([{"arrivalLabel": [0, 1, 2, -1]}])[0]["arrivalLabel"]
        self.assertEqual(got, ["the first photo lands", "photo 2 lands", "photo 3 lands", "the first photo lands"])

    def test_the_written_arrivals_are_the_starts_plus_the_length(self) -> None:
        got = [entry["arrivals"]["lands"] for entry in self._run(self.CASES)]
        self.assertEqual(got, self.LANDS, "authorArrivals() changed what it writes")

    def test_an_unparseable_start_does_not_poison_the_photos_behind_it(self) -> None:
        """The writer's fallback and the engine's are two different rules, and this is the fence that
        says so out loud.

        Given a start it cannot read, `authorArrivals()` puts the arrival at the top of the timeline.
        `photoStart()` refuses the value entirely and schedules the photo from its neighbours instead —
        here 0.15 s of default delay, so a `land` of 1.5 reads back as 1.35 s of animation. That is
        tolerable only because the row never hands it a raw `at`: it feeds the edges the bars measure,
        which are what the engine agrees on. Asserting the difference is what stops someone "fixing"
        one side and quietly moving every arrival in a saved project.
        """
        entry = self._run([{"arrivals": {"starts": ["abc", 1.0], "seconds": 1.5, "min": self.MIN}}])[0]["arrivals"]
        self.assertEqual(entry["lands"], [1.5, 2.5], "a photo with an unreadable start must not write NaN")
        self.assertEqual(entry["lengths"], [1.35, 1.5],
                         "the preview no longer treats an unreadable start as the top of the timeline")

    def test_a_start_below_zero_is_raised_rather_than_written_negative(self) -> None:
        """Unreachable from the bar, which clamps the same way — but the writer must not be the thing
        that puts an arrival before the start of the timeline."""
        got = self._run([{"arrivals": {"starts": [-1.5], "seconds": 2, "min": self.MIN}}])[0]["arrivals"]["lands"]
        self.assertEqual(got, [2.0])

    def test_the_engine_reads_the_requested_length_back(self) -> None:
        """The half that matters: after the write, `entranceLength()` says the seconds that were asked
        for — except where a floor or a ceiling had to intervene."""
        lengths = [entry["arrivals"]["lengths"] for entry in self._run(self.CASES)]
        for want, got, starts in zip(self.LENGTHS, lengths, [c["arrivals"]["starts"] for c in self.CASES]):
            for i, seconds in enumerate(got):
                self.assertAlmostEqual(seconds, want, places=3,
                                       msg="a photo starting at %s does not arrive in %ss (got %s)" % (starts[i], want, seconds))

    def test_the_render_agrees_with_the_preview_about_the_same_write(self) -> None:
        """Same write, other engine: the arithmetic in Python's words, then the render's own
        `entrance_length()` on the dict the interface would have saved."""
        from app.collage import entrance_length, photo_window
        starts, seconds = [0.4, 2.2, 5.0], 1.2
        lands = [round(max(at + self.MIN, at + seconds) * 1000) / 1000 for at in starts]
        self.assertEqual(lands, [1.6, 3.4, 6.2])
        spec = {"layout": {}, "photos": [{"path": "p.jpg", "at": at, "land": land, "anim": "drop"}
                                          for at, land in zip(starts, lands)]}
        self.assertEqual([round(entrance_length(spec, i), 3) for i in range(3)], [1.2, 1.2, 1.2])
        # and the start the preview measured has to be the start the render uses, or the length means
        # something different in each place
        self.assertEqual([round(photo_window(spec, i, 0.0)["start"], 3) for i in range(3)], starts)

    def test_the_speed_still_rules_while_no_arrival_is_authored(self) -> None:
        """Taking the control out of one interface must not change what a project means. A photo with
        no `land` is still the animation's own length over the speed, in both engines."""
        from app.collage import entrance_length
        pile = {"layout": {}, "photos": [{"path": "p.jpg", "at": 0.0, "anim": "drop", "animSpeed": 2.0}]}
        self.assertAlmostEqual(entrance_length(pile, 0), 0.275, places=3)


    def test_a_ceiling_the_caller_sets_is_respected(self) -> None:
        """The bar's own ceiling (a photo cannot arrive after the slide ends) has to survive the trip
        through the writer, or the pile control can push a photo past its outer edge."""
        entry = self._run([{"arrivals": {"starts": [1.0], "seconds": 8, "min": self.MIN, "max": 6}}])[0]["arrivals"]
        self.assertEqual(entry["lands"], [7.0])
        self.assertEqual(entry["lengths"], [6.0])

    def test_an_unparseable_length_writes_the_shortest_arrival_not_none_at_all(self) -> None:
        entry = self._run([{"arrivals": {"starts": [0.5], "seconds": "nan", "min": self.MIN}}])[0]["arrivals"]
        self.assertEqual(entry["lands"], [0.62])
        self.assertEqual(entry["lengths"], [self.MIN])

    def test_a_window_narrower_than_the_floor_is_floored_by_the_engine_not_by_the_writer(self) -> None:
        """A typed `arrived` goes straight to the field, so a person can author 0.05 s. The engine
        floors the *animation* at 0.12 s — which means the bar and the preview disagree by the floor,
        and the disagreement is deliberate. Pinned here in both languages."""
        entry = self._run([{"arrivals": {"starts": [3.0], "lands": [3.05]}}])[0]["arrivals"]
        self.assertEqual(entry["lands"], [3.05], "hand-authored arrivals must be echoed, not rewritten")
        self.assertEqual(entry["lengths"], [self.MIN], "the preview does not floor a window dragged shut")
        from app.collage import entrance_length
        py = {"layout": {}, "photos": [{"path": "p.jpg", "at": 3.0, "land": 3.05, "anim": "drop"}]}
        self.assertAlmostEqual(entrance_length(py, 0), self.MIN, places=6)

    def test_an_arrival_at_the_start_is_not_an_arrival(self) -> None:
        """`land > start` is the whole difference between "this photo's window is closed" and "the
        speed is in charge again". Both engines fall back to the animation's own length."""
        entry = self._run([{"arrivals": {"starts": [2.0], "lands": [2.0]}}])[0]["arrivals"]
        self.assertEqual(entry["lengths"], [0.55], "a closed window should hand the length back to the speed")
        from app.collage import entrance_length
        py = {"layout": {}, "photos": [{"path": "p.jpg", "at": 2.0, "land": 2.0, "anim": "drop"}]}
        self.assertAlmostEqual(entrance_length(py, 0), 0.55, places=6)

    def test_the_floor_has_one_number_behind_three_names(self) -> None:
        """The lane calls it `MIN_WINDOW`, the preview `MIN_ENTRANCE_WINDOW`, the render
        `MIN_ENTRANCE_WINDOW`. The pile control passes the preview's into the lane's maths, so a drift
        between them is a stepper that writes a window the bar then refuses to draw."""
        core = (REPO / "src" / "collageCore.ts").read_text(encoding="utf-8")
        py = (REPO / "backend" / "app" / "collage.py").read_text(encoding="utf-8")
        lane = (REPO / "src" / "CollageLaneMath.ts").read_text(encoding="utf-8")
        values = {}
        for name, source in (("MIN_ENTRANCE_WINDOW", core), ("MIN_ENTRANCE_WINDOW", py), ("MIN_WINDOW", lane)):
            found = re.search(r"^(?:export const )?%s = (?:float )?([\d.]+)" % name, source, re.M)
            self.assertIsNotNone(found, f"{name} is no longer a plain constant where it is defined")
            values[name] = float(found.group(1))
        self.assertEqual(set(values.values()), {self.MIN}, "the three floors came apart")

    def test_the_interface_asks_the_shared_writer(self) -> None:
        """One rule, one place: the popup calls `authorArrivals()` and keeps the lock decision to the
        shared `fieldEditable()` rather than inventing a third one."""
        v2 = self.v2
        self.assertEqual(v2.count("authorArrivals({"), 1, "the arrival writer stopped going through the shared maths")
        self.assertIn("fieldEditable({ locked: photoLocked(now, i), group: true, key: 'land' })", v2)
        self.assertIn("export function authorArrivals", (REPO / "src" / "CollageLaneMath.ts").read_text(encoding="utf-8"))
        lane = (REPO / "src" / "CollageLaneMath.ts").read_text(encoding="utf-8")
        self.assertIn("export function arrivalLabel", lane, "the row built its own idea of which photo it measured")
        # and the row reads the length back from the first photo it is allowed to move, saying so when
        # none are: a control with nothing to write is not a control that merely holds still
        self.assertGreaterEqual(self.v2.count("arrivalProbe"), 2, "arrivalProbe is defined and never used")
        self.assertIn("every photo keeps its own arrival", self.v2)

class HandleGeometryTest(unittest.TestCase):
    """Where a boundary handle is *painted*, measured out of a rendered tree.

    Four things were wrong and none of them are visible to a test that only calls the maths: the
    handles were children of `.collage-bar-block`, and a percentage `left` resolves against the
    element's containing block — so all four landed inside the bar's left-hand part, the edges the
    user aims at had nothing grabbable on them, and a press there reached the track, which (since
    the playhead feature) scrubs the preview. Hence: render, walk, measure.
    """

    MARKUP = Path(__file__).resolve().parent / "collage_bar_markup.mjs"

    @classmethod
    def setUpClass(cls) -> None:
        cls.node = shutil.which("node")
        if not cls.node or not cls.MARKUP.exists():
            raise unittest.SkipTest("needs node and the markup driver")
        missing = [rel for rel in ("node_modules/typescript/lib/tsc.js", "node_modules/react-dom/server.node.js",
                                    "node_modules/@types/react/index.d.ts") if not (REPO / rel).exists()]
        if missing:
            raise unittest.SkipTest(f"the markup harness needs {', '.join(missing)}")
        proc = subprocess.run([cls.node, str(cls.MARKUP), str(REPO)],
                              capture_output=True, text=True, timeout=300)
        # Anything else is a failure, never a skip: a component that cannot be compiled or rendered is
        # exactly what this fence exists to notice, and a skipped class has been seen letting a mutant
        # through while the rest of the run printed OK.
        if proc.returncode != 0:
            cls.fail(f"the timing bars could not be rendered: {proc.stderr.strip()[:600]}")
        cls.data = json.loads(proc.stdout)
        cls.bars = [row for row in cls.data["rows"] if row["lines"]]

    def test_every_photo_renders_four_handles(self) -> None:
        self.assertEqual(len(self.bars), self.data["photos"], "a photo stopped drawing its window")
        for row in self.bars:
            self.assertEqual(sorted(l["edge"] for l in row["lines"]), ["gone", "land", "leave", "start"],
                             "the four authored boundaries are the whole interface here")

    def test_a_handle_is_a_child_of_the_track(self) -> None:
        """The regression itself. Nested in the bar, `left` was a fraction of the *bar*."""
        for row in self.bars:
            for line in row["lines"]:
                self.assertEqual(line["parent"], "track",
                                 f"the {line['edge']} handle went back inside the bar; it would paint at "
                                 f"{line['at']:.2f}% instead of {row['expected'][line['edge']]:.2f}% of the timeline")

    def test_a_handle_is_painted_at_the_time_the_engine_means(self) -> None:
        span = self.data["span"]
        self.assertGreater(span, 0)
        for row in self.bars:
            for line in row["lines"]:
                want = row["expected"][line["edge"]] / span * 100
                self.assertAlmostEqual(line["at"], want, delta=0.02,
                                       msg=f"{line['edge']} is not on its own second")

    def test_the_first_and_last_handle_are_the_edges_of_the_bar(self) -> None:
        """What makes them findable: the bar's two ends *are* the appears/gone handles."""
        for row in self.bars:
            left, right = row["block"]["left"], row["barRight"]
            at = {l["edge"]: l["at"] for l in row["lines"]}
            self.assertAlmostEqual(at["start"], left, delta=0.02)
            self.assertAlmostEqual(at["gone"], right, delta=0.02)
            self.assertLess(at["start"], at["land"], "arriving has no seconds to show")
            self.assertLessEqual(at["land"], at["leave"])

    def test_a_handle_is_a_button(self) -> None:
        """Grabbable and reachable. A stray <div> would keep the maths and lose both."""
        self.assertIn("button", self.data["lineTags"])

    def test_the_track_seeks_on_release_and_not_on_press(self) -> None:
        """A press on the ground is a *candidate* seek. Round four hung it on pointerdown, so every
        attempt to grab a bar began by scrubbing the video — which is the report verbatim."""
        bar = (REPO / "src" / "CollageTimingBars.tsx").read_text(encoding="utf-8")
        self.assertIn("pendingSeek.current = onSeek && rect", bar, "the seek is fired again, not parked")
        self.assertIn("if (Math.abs(event.clientX - held.x0) > 2) pendingSeek.current = null", bar,
                      "a drag no longer cancels the parked click")
        self.assertIn("if (at !== null && event.type === 'pointerup') onSeek?.(at)", bar,
                      "the seek left the release; a press scrubs the preview again")
        # the press handler itself must not reach the clock
        press = bar[bar.index("const clickTrack"):bar.index("if (!photos.length) return null")]
        self.assertNotIn("onSeek(", press, "clickTrack is calling the clock directly again")

    def test_holding_a_boundary_discards_any_parked_click(self) -> None:
        bar = (REPO / "src" / "CollageTimingBars.tsx").read_text(encoding="utf-8")
        self.assertIn("if (edge !== null) pendingSeek.current = null", bar)

class FieldEditableTest(unittest.TestCase):
    """The lock is a rule about *group* edits, and the bug it caused was absolute: the button that
    unlocks a photo wrote through the same guard the lock refused, so a locked photo stayed locked
    forever. `fieldEditable()` answers it as a value, so it can be tested as one."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.node = shutil.which("node")
        if not cls.node or not DRIVER.exists():
            raise unittest.SkipTest("needs node and the lane math driver")

    def _run(self, cases: list[dict]) -> list[dict]:
        proc = subprocess.run(
            [self.node, "--experimental-strip-types", str(DRIVER)],
            input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=180,
        )
        if proc.returncode != 0:
            self.fail(f"lane math driver failed: {proc.stderr.strip()[:2000]}")
        return json.loads(proc.stdout)

    CASES = [
        {"edit": {"locked": True, "group": True, "key": "anim"}},      # a group edit skips it
        {"edit": {"locked": True, "group": False, "key": "anim"}},     # the photo you are on still edits
        {"edit": {"locked": True, "group": True, "key": "locked"}},    # the way out always works
        {"edit": {"locked": True, "group": False, "key": "locked"}},
        {"edit": {"locked": False, "group": True, "key": "caption"}},  # unlocked: nothing is refused
        {"edit": {"locked": False, "group": False, "key": "until"}},
    ]
    WANT = [False, True, True, True, True, True]

    def test_the_lock_refuses_group_edits_and_nothing_else(self) -> None:
        got = [entry["edit"] for entry in self._run(self.CASES)]
        self.assertEqual(got, self.WANT, "which writes a locked photo survives has changed")

    def test_the_editors_ask_the_shared_rule(self) -> None:
        """Both writers, one rule — the inline copy of the condition is what trapped the button."""
        v2 = (REPO / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")
        self.assertEqual(v2.count("!fieldEditable({ locked: photoLocked({ photos: list } as CollageSpec, i), group, key })"), 2)
        self.assertNotIn("(group && key !== 'locked'", v2, "the guard went back inline")
        math = (REPO / "src" / "CollageLaneMath.ts").read_text(encoding="utf-8")
        self.assertIn("if (opts.key === 'locked') return true", math)
        self.assertIn("return !opts.group || !opts.locked", math)



if __name__ == "__main__":
    unittest.main()
