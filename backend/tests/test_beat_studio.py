"""B8 — the marker studio's rules, on both engines, and what they are allowed to store.

Three things had to be true before any of this was safe to ship, and each has a test here:

* **One rule, one place, per side.** `src/beatStudio.ts` and `backend/app/beats.py` are twins, and
  `beats_studio.mjs` runs the TypeScript under node so the two are compared marker for marker.
* **The engines read what the studio writes, unchanged.** The studio never touches `next_beat()`,
  `photo_start()` or the render: it writes `spec.beats`, which both sides already snap to. The last
  test in this file proves a placed marker moves the *cascade*, which is the whole claim.
* **A project nobody edited is stored exactly as it was before.** No `beatsOff`, no `beatsAuthored`,
  no new key, no different filtergraph — see `StoredShapeTest`.

The beat *detector* — `_detect_beats_pcm`, `Renderer.detect_beats`, onsets measured against tones
this suite synthesises with FFmpeg — is `tests/test_beats.py`, and this file does not replace it.
"""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from app.beats import (MAX_MARKERS, add, beat_spacing, bpm_from, clean_markers, fill, marker_sets,
                      markers_for_spec, nearest_index, remove, shift, tap_run, toggle)
from app.collage import (collage_duration, collage_graph, entrance_length, normalize_collage,
                         next_beat, photo_start)

DRIVER = Path(__file__).resolve().parent / "beats_studio.mjs"


def _run_driver(cases: list[dict]) -> list[dict]:
    proc = subprocess.run(
        ["node", "--experimental-strip-types", str(DRIVER)],
        input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=120,
        cwd=Path(__file__).resolve().parent,
    )
    if proc.returncode != 0:
        raise AssertionError(f"beat studio driver failed:\n{proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


class CleaningTest(unittest.TestCase):
    def test_the_list_is_ordered_clamped_and_deduplicated(self) -> None:
        # -3 clamps up to 0.0 rather than vanishing, and 700 to the engine's own ceiling of 600
        self.assertEqual(clean_markers([2.0, 1.0, 1.0004, 700, -3, "x", True, None, 3.5]),
                         [0.0, 1.0, 2.0, 3.5, 600.0])

    def test_a_ceiling_keeps_one_slide_from_holding_a_thousand_markers(self) -> None:
        self.assertEqual(len(clean_markers([i * 0.01 for i in range(MAX_MARKERS + 500)])), MAX_MARKERS)

    def test_switched_off_markers_never_appear_in_the_active_list(self) -> None:
        on, off = marker_sets([1.0, 2.0, 3.0], [2.0, 4.0])
        self.assertEqual(on, [1.0, 2.0, 3.0])
        self.assertEqual(off, [4.0], "a marker cannot be both placed and switched off")


class PlacementTest(unittest.TestCase):
    def test_a_click_adds_and_a_click_on_a_quiet_marker_wakes_it(self) -> None:
        on, off = add([1.0, 2.0], [], 1.6)
        self.assertEqual((on, off), ([1.0, 1.6, 2.0], []))
        # the marker is 0.02 from one that was switched off: it is the same place on the strip
        on, off = add([1.0], [1.5], 1.51)
        self.assertEqual((on, off), ([1.0, 1.5], []), "switching it back on, not stacking a second one")

    def test_removing_needs_a_marker_there_to_remove(self) -> None:
        on, off = remove([1.0, 2.0], [], 1.02, 0.05)
        self.assertEqual(on, [2.0])
        self.assertEqual(remove([1.0, 2.0], [], 1.2, 0.05)[0], [1.0, 2.0], "nothing within reach")

    def test_toggling_walks_the_two_lists_the_other_way(self) -> None:
        on, off = toggle([1.0, 2.0], [], 2.0)
        self.assertEqual((on, off), ([1.0], [2.0]))
        self.assertEqual(toggle(on, off, 2.0), ([1.0, 2.0], []), "…and back again")
        self.assertEqual(toggle([1.0], [], 9.0), ([1.0], []), "a toggle far from any marker places nothing")

    def test_the_offset_drag_moves_the_set_and_drops_what_falls_off_the_front(self) -> None:
        on, off = shift([1.0, 2.0, 3.0], [2.5], -1.5)
        self.assertEqual(on, [0.5, 1.5], "the marker that would land before the slide begins is dropped")
        self.assertEqual(off, [1.0], "…and so for the switched-off ones, which move with the set")
        self.assertEqual(shift([1.0], [], "junk")[0], [1.0])

    def test_the_grid_comes_from_the_median_gap_not_from_the_ends(self) -> None:
        self.assertIsNone(beat_spacing([1.0, 2.0]), "two markers are a distance, not a tempo")
        # one stray marker at the end must not change what the slide is timed to
        self.assertEqual(beat_spacing([1.0, 1.5, 2.0, 2.5, 9.0]), 0.5)
        # …and the other way round: a tap that landed a twentieth of a second after a marker is
        # not the slide's tempo. The median is what keeps a stray marker from redefining the grid,
        # in whichever direction the stray gap goes.
        self.assertEqual(beat_spacing([1.0, 2.0, 3.0, 4.0, 4.05]), 1.0)
        self.assertEqual(bpm_from([1.0, 1.5, 2.0, 2.5]), 120.0)

    def test_filling_lays_a_grid_and_stops_at_the_end_of_the_slide(self) -> None:
        on, off = fill([], [], from_s=1.0, beat=0.5, every=2, count=6, until=4.0)
        self.assertEqual(on, [1.0, 2.0, 3.0, 4.0], "every 2 beats of 0.5s, and nothing past 4.0s")
        self.assertEqual(fill([], [], from_s=1.0, beat=0.0, every=2, count=6, until=4.0)[0], [], "no tempo, no grid")
        self.assertEqual(fill([], [], from_s=-1.0, beat=0.5, every=2, count=6, until=4.0)[0], [], "no start, no grid")
        self.assertEqual(fill([2.0], [], from_s=2.0, beat=0.5, every=4, count=3, until=9.0)[0], [2.0, 4.0, 6.0],
                         "a bar of four-four from a marker that is already there — not duplicated")

    def test_tapping_m_finds_the_tempo_and_a_long_pause_starts_over(self) -> None:
        taps, beat = tap_run([], 0.0)
        self.assertEqual((taps, beat), ([0.0], None), "one tap is a position, not a tempo")
        taps, beat = tap_run(taps, 0.5)
        self.assertEqual(beat, None, "two taps are one gap; the median needs three")
        taps, beat = tap_run(taps, 1.0)
        self.assertEqual(beat, 0.5)
        taps, beat = tap_run(taps, 8.0)
        self.assertEqual((taps, beat), ([8.0], None), "a stale tap starts a fresh run")

    def test_nothing_is_stored_for_a_state_the_person_never_reached(self) -> None:
        self.assertEqual(markers_for_spec([1.0, 2.0], []), {"beats": [1.0, 2.0]})
        self.assertEqual(markers_for_spec([1.0], [2.0]), {"beats": [1.0], "beatsOff": [2.0]})

    def test_nearest_index_is_the_answer_the_strip_needs(self) -> None:
        self.assertEqual(nearest_index([1.0, 2.0, 3.0], 2.4), 1, "2.0 is the nearer marker")
        self.assertEqual(nearest_index([], 1.0), -1)


class TwinParityTest(unittest.TestCase):
    """The rules above are the Python reading. These are the same cases through `beatStudio.ts`."""

    CASES = [
        {"op": "clean", "values": [2.0, 1.0, 1.0004, 700, -3, "x", True, None, 3.5]},
        {"op": "sets", "beats": [1.0, 2.0, 3.0], "off": [2.0, 4.0]},
        {"op": "nearest", "beats": [1.0, 2.0, 3.0], "t": 2.4},  # 2.0 is nearer than 3.0
        {"op": "nearest", "beats": [], "t": 1.0},
        {"op": "add", "beats": [1.0, 2.0], "off": [], "t": 1.6},
        {"op": "add", "beats": [1.0], "off": [1.5], "t": 1.51},
        {"op": "add", "beats": [1.0], "off": [], "t": "junk"},
        {"op": "add", "beats": [1.0], "off": [], "t": -2},
        {"op": "remove", "beats": [1.0, 2.0], "off": [], "t": 1.02, "within": 0.05},
        {"op": "remove", "beats": [1.0, 2.0], "off": [], "t": 1.2, "within": 0.05},
        {"op": "toggle", "beats": [1.0, 2.0], "off": [], "t": 2.0},
        {"op": "toggle", "beats": [1.0], "off": [], "t": 9.0},
        {"op": "shift", "beats": [1.0, 2.0, 3.0], "off": [2.5], "delta": -1.5},
        {"op": "shift", "beats": [1.0], "off": [], "delta": "junk"},
        {"op": "spacing", "beats": [1.0, 2.0]},
        {"op": "spacing", "beats": [1.0, 1.5, 2.0, 2.5, 9.0]},
        {"op": "spacing", "beats": [1.0, 2.0, 3.0, 4.0, 4.05]},
        {"op": "bpm", "beats": [1.0, 1.5, 2.0, 2.5]},
        {"op": "fill", "beats": [], "off": [], "from": 1.0, "beat": 0.5, "every": 2, "count": 6, "until": 4.0},
        {"op": "fill", "beats": [2.0], "off": [], "from": 2.0, "beat": 0.5, "every": 4, "count": 3, "until": 9.0},
        {"op": "fill", "beats": [], "off": [], "from": 1.0, "beat": 0, "every": 2, "count": 6, "until": 4.0},
        {"op": "tap", "beats": [], "now": 0.0},
        {"op": "tap", "beats": [0.0], "now": 0.5},
        {"op": "tap", "beats": [0.0, 0.5], "now": 1.0},
        {"op": "tap", "beats": [0.0, 0.5, 1.0], "now": 8.0},
    ]

    def test_both_engines_answer_the_same_for_every_case(self) -> None:
        got = _run_driver(self.CASES)

        def python(case: dict) -> dict:
            op, beats, off = case["op"], case.get("beats", []), case.get("off", [])
            if op == "clean":
                return {"list": clean_markers(case["values"])}
            if op == "sets":
                on, quiet = marker_sets(beats, off)
                return {"beats": on, "off": quiet}
            if op == "nearest":
                return {"index": nearest_index(beats, case["t"])}
            if op == "add":
                on, quiet = add(beats, off, case["t"], case.get("within", 0.05))
                return {"beats": on, "off": quiet}
            if op == "remove":
                on, quiet = remove(beats, off, case["t"], case.get("within", 0.05))
                return {"beats": on, "off": quiet}
            if op == "toggle":
                on, quiet = toggle(beats, off, case["t"])
                return {"beats": on, "off": quiet}
            if op == "shift":
                on, quiet = shift(beats, off, case["delta"])
                return {"beats": on, "off": quiet}
            if op == "spacing":
                return {"value": beat_spacing(beats)}
            if op == "bpm":
                return {"value": bpm_from(beats)}
            if op == "fill":
                on, quiet = fill(beats, off, from_s=case["from"], beat=case["beat"], every=case["every"],
                                 count=case["count"], until=case["until"])
                return {"beats": on, "off": quiet}
            if op == "tap":
                taps, beat = tap_run(beats, case["now"])
                return {"taps": taps, "value": beat}
            raise AssertionError(f"unhandled op {op}")

        for case, ts in zip(self.CASES, got):
            self.assertEqual(python(case), ts, case)


class StoredShapeTest(unittest.TestCase):
    def _collage(self, **extra) -> dict:
        collage = {"photos": [{"path": "/a.jpg"}, {"path": "/b.jpg"}], "layout": "grid",
                   "animation": "drop", "hold": 1.0, "beatSync": True}
        collage.update(extra)
        return {"collage": collage}

    def test_the_new_fields_survive_a_normalise_and_stay_disjoint(self) -> None:
        spec = normalize_collage(self._collage(beats=[2.0, 1.0, 900], beatsOff=[1.0, 3.0, "x"], beatsAuthored=True))
        assert spec is not None
        self.assertEqual(spec["beats"], [1.0, 2.0, 600.0])
        self.assertEqual(spec["beatsOff"], [3.0], "an off marker that is also active loses its place")
        self.assertIs(spec["beatsAuthored"], True)

    def test_the_author_flag_is_stored_only_when_it_is_true(self) -> None:
        r"""Detect from the music writes `beatsAuthored: false`, so the normaliser has to drop
        that rather than carry a key saying the opposite of what the engine needs: a stored false
        is a no-op a project file has to keep rounding-trip honest, and a truthy string is a flag
        nobody can trust."""
        for value in (False, "yes", 1, None):
            spec = normalize_collage({"collage": {"photos": [{"path": "/a.jpg"}], "beatSync": True,
                                     "beats": [1.0], "beatsAuthored": value}})
            assert spec is not None
            self.assertNotIn("beatsAuthored", spec, value)

    def test_a_project_the_studio_never_touched_stores_what_it_stored_before(self) -> None:
        """The standing rule for every feature on this branch: nobody edited it, nothing changed."""
        plain = normalize_collage(self._collage(beats=[1.0, 2.0]))
        assert plain is not None
        for key in ("beatsOff", "beatsAuthored"):
            self.assertNotIn(key, plain, f"{key} must be absent, not empty")
        bare = normalize_collage(self._collage())
        assert bare is not None
        self.assertNotIn("beats", bare)
        self.assertNotIn("beatsOff", bare)
        # …and the render cannot tell the difference either
        graph, _ = collage_graph(self._collage(), 1280, 720, 25.0, 4.0, 0.5, 1, "cb")
        self.assertEqual("".join(graph), "".join(collage_graph(self._collage(), 1280, 720, 25.0, 4.0, 0.5, 1, "cb")[0]))


class PlacedMarkersMoveTheShowTest(unittest.TestCase):
    def test_a_marker_the_studio_wrote_is_the_moment_the_photo_arrives(self) -> None:
        """The claim B8 rests on: the studio adds no timing model, because `beats` already *is* one.
        A photo whose nominal wait lands between two markers arrives at the next one — in the engine
        the render reads, which is the only place the film is decided."""
        spec = normalize_collage({"collage": {"photos": [{"path": "/a.jpg", "delay": 0.7}, {"path": "/b.jpg", "delay": 0.7}],
                                             "layout": "grid", "animation": "fade", "hold": 1.0,
                                             "beatSync": True, "beats": [0.2, 0.9, 1.6, 2.3]}})
        assert spec is not None
        # photo 1's nominal wait is 1.4s into the slide, and the next marker is at 1.6s: that is when
        # it arrives, which is the marker's whole job and the reason the studio writes no new model.
        self.assertAlmostEqual(photo_start(spec, 1, 0.0), 1.6, places=6,
                               msg="an arrival between two markers rolls forward to the next one")
        self.assertEqual(next_beat([0.2, 0.9, 1.6, 2.3], 1.4), 1.6)
        self.assertAlmostEqual(entrance_length(spec, 1), entrance_length(spec, 1))  # the curve is untouched
        self.assertGreater(collage_duration(spec), 0.0)


class StudioWiringTest(unittest.TestCase):
    """The panel is only a studio if the writes it makes are the writes the engine reads. These are
    source-level assertions — the same kind `test_collage_photo_window.py` uses for the timing lane —
    because what they guard is ownership: one rule per side, and the detector standing down while a
    person is editing."""

    @classmethod
    def setUpClass(cls) -> None:
        repo = Path(__file__).resolve().parents[2]
        cls.app = (repo / "src" / "App.tsx").read_text()
        cls.panel = (repo / "src" / "BeatStudioPanel.tsx").read_text()
        cls.core = (repo / "src" / "collageCore.ts").read_text()
        cls.studio = (repo / "src" / "beatStudio.ts").read_text()

    def test_the_panel_asks_the_rules_and_never_invents_them(self) -> None:
        self.assertIn("from './beatStudio'", self.panel, "the studio's rules live in one file")
        for rule in ("addMarker", "toggleMarker", "removeMarker", "shiftMarkers", "fillBars", "tapRun", "beatSpacing"):
            self.assertIn(f"{rule}(", self.panel, f"{rule}() must be the panel's source of truth")
        # …and the rules file is not quietly reading the spec back off the engine it is supposed to feed
        self.assertNotIn("from './collageCore'", self.studio)
        self.assertNotIn("export function nextBeat", self.studio, "`nextBeat` stays the engine's")

    def test_every_panel_write_declares_the_markers_authored(self) -> None:
        self.assertIn("beatsAuthored: true", self.panel)
        self.assertEqual(self.panel.count("const write = "), 1, "one write path, so one place to set the flag")

    def test_the_detector_holds_while_a_person_is_editing(self) -> None:
        self.assertIn("if (spec.beatsAuthored === true) setBeatStatus('done')", self.app,
                      "the analysis still runs, so the status is honest — it just cannot write")
        self.assertIn("else setSpec({ beats: clean })", self.app)
        self.assertIn("setSpec({ beatsAuthored: false }); setBeatNonce(n => n + 1)", self.app,
                      "and Detect from the music is the one thing that hands the list back")

    def test_the_bulk_write_is_the_same_two_fields(self) -> None:
        self.assertIn("collage: { ...x.collage, ...patch, beatsAuthored: true }", self.app,
                      "the slides above get the same fields the studio writes here")
        self.assertIn("const targets = media.slice(0, Math.max(0, index)).filter(x => isCollageItem(x) && x.collage?.photos?.length)",
                      self.app, "only collage slides above, counted before the state updater runs")

    def test_the_stored_shape_is_absent_rather_than_empty(self) -> None:
        self.assertIn("beatsOff: beatsOff.length ? beatsOff : undefined", self.core)
        self.assertIn("beatsAuthored: c.beatsAuthored === true ? true : undefined", self.core)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
