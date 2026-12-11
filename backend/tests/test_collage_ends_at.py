"""A photo can be authored to *end up* somewhere the generator did not choose.

FotoMagico's stage is two halves — a start state and a finish state — and this app has only
ever had the start: the cascade picks where a photo lands, the ladder picks how it gets there.
`endX` / `endY` / `endZoom` / `endRotate` add the other half, as an **offset from the generated
one** rather than a replacement of it, which is what keeps it honest with everything else the
engine does:

* a Free arrangement, a seeded scatter and a re-roll still own the photo's resting place — an
  authored end moves *from* it, so shuffling the pile does not throw the destination away;
* the trip rides `entrance_progress()` (A1), so the curve picker and the two delays move the
  destination together with the arrival instead of fighting it;
* the size half needs the same treatment as `breathe` and `zoom`: FFmpeg's `scale` freezes its
  output dimensions at init, so an authored end size has to be sampled by the ladder;
* and a photo turned by hand needs a sprite canvas big enough to hold it, or the render clips
  its corners — which is the second rendered check below, and the one that a string test would
  never see.

Nothing is written when the numbers are the defaults, so a project that never uses the feature
emits exactly the graph it always did.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from app.collage import (  # noqa: E402
    END_RANGE,
    END_ROT_MAX,
    END_ZOOM_MAX,
    END_ZOOM_MIN,
    collage_duration,
    collage_graph,
    normalize_collage,
    photo_end,
    photo_state,
    placements,
)
from tests.test_collage_focus_zoom import (  # noqa: E402
    FPS, H, LEAD_IN, TAIL, W, _boxes, _ffmpeg_bin, _item, _spec,
)

REPO = Path(__file__).resolve().parents[2]
DRIVER = Path(__file__).resolve().parent / "collage_end.mjs"


def _node(cases: list[dict]) -> list[dict]:
    """Ask the editor's own code, through the TypeScript twin, the same questions."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not installed")
    proc = subprocess.run([node, "--experimental-strip-types", str(DRIVER)],
                          input=json.dumps({"cases": cases}), capture_output=True, text=True,
                          timeout=180, cwd=str(REPO))
    if proc.returncode:
        raise AssertionError(f"node twin failed: {proc.stderr[-1500:]}")
    return json.loads(proc.stdout)


def _photo(item: dict) -> dict:
    return (normalize_collage(item) or {}).get("photos", [{}])[0]


class AuthoredEndTest(unittest.TestCase):
    def test_nothing_authored_reads_as_no_end(self) -> None:
        self.assertIsNone(photo_end(normalize_collage(_item()) or {}, 0))
        self.assertIsNone(photo_end(normalize_collage(_item(endX=0, endY=0, endZoom=1, endRotate=0)) or {}, 0))
        for key in ("endX", "endY", "endZoom", "endRotate"):
            self.assertNotIn(key, _photo(_item(**{key: 0 if key != "endZoom" else 1})))

    def test_each_half_is_independent(self) -> None:
        """One number authored is a destination; the other three stay generated."""
        only = normalize_collage(_item(endY=-8)) or {}
        self.assertEqual(photo_end(only, 0), {"dy": -8.0})
        self.assertEqual(photo_end(normalize_collage(_item(endZoom=1.6)) or {}, 0), {"zoom": 1.6})

    def test_the_reach_is_bounded(self) -> None:
        for key, lo, hi in (("endX", -END_RANGE, END_RANGE), ("endY", -END_RANGE, END_RANGE),
                            ("endZoom", END_ZOOM_MIN, END_ZOOM_MAX), ("endRotate", -END_ROT_MAX, END_ROT_MAX)):
            self.assertEqual(normalize_collage(_item(**{key: 1e6}))["photos"][0][key], hi, key)
            self.assertEqual(normalize_collage(_item(**{key: -1e6}))["photos"][0][key], lo, key)

    def test_the_reader_reads_a_rest_size_as_no_end(self) -> None:
        """The gate is not the only door: a hand-written project can carry `endZoom: 1`, and a
        reader that treats it as an authored destination makes the render build a size ladder
        for a photo that never changes size."""
        raw = {"photos": [{"path": "/photos/red.jpg", "endZoom": 1.0, "endX": 0, "endRotate": 0}]}
        self.assertIsNone(photo_end(raw, 0))
        # …and a zero offset is not "no destination" for the other three: it is the same number
        # used two ways, which is why the sentinel is per field rather than a global `if v:`
        self.assertEqual(photo_end({"photos": [{"path": "/x", "endZoom": 0.5}]}, 0), {"zoom": 0.5})

    def test_the_reader_clamps_a_spec_that_skipped_the_gate(self) -> None:
        """The graph always normalises, but `photo_end` is a public reader and a hand-written
        project is not: an out-of-range number must not be able to throw a photo across the
        frame or turn it twenty times."""
        raw = {"photos": [{"path": "/photos/red.jpg", "endX": 900, "endY": -400,
                           "endZoom": 40, "endRotate": -900}]}
        self.assertEqual(photo_end(raw, 0), {"dx": END_RANGE, "dy": -END_RANGE,
                                             "zoom": END_ZOOM_MAX, "rot": -END_ROT_MAX})

    def test_junk_reads_as_not_authored_field_by_field(self) -> None:
        """A bad number cannot teleport a photo: it drops out, and its siblings survive."""
        spec = normalize_collage(_item(endX="far", endY=True, endRotate=float("nan"), endZoom=1.4)) or {}
        self.assertEqual(photo_end(spec, 0), {"zoom": 1.4})
        for junk in ("", None, "x", True, float("nan"), []):
            self.assertIsNone(photo_end(normalize_collage(_item(endX=junk)) or {}, 0), f"endX={junk!r}")

    def test_the_trip_rides_the_arrival_and_ends_at_the_number(self) -> None:
        """Before the arrival has begun the photo is exactly where the generator put it; once
        it is over, it is exactly `endX` further. That is the whole promise."""
        aspect = 16 / 9
        plain = normalize_collage(_item(endX=20, endY=-10)) or {}
        none = normalize_collage(_item()) or {}
        ent = 1.0
        early = photo_state(plain, 0, 0.0, 0.0, aspect)
        base = photo_state(none, 0, 0.0, 0.0, aspect)
        self.assertAlmostEqual(early["dx"], base["dx"], places=9, msg="it moved before it started")
        late = photo_state(plain, 0, ent + 1.5, 0.0, aspect)
        after = photo_state(none, 0, ent + 1.5, 0.0, aspect)
        self.assertAlmostEqual(late["dx"] - after["dx"], 20.0, places=6)
        self.assertAlmostEqual(late["dy"] - after["dy"], -10.0, places=6)
        # and it holds: a destination is a place, not a wobble
        self.assertAlmostEqual(photo_state(plain, 0, ent + 9.0, 0.0, aspect)["dx"] - after["dx"],
                               20.0, places=6)

    def test_a_size_destination_multiplies_the_resting_size(self) -> None:
        aspect = 16 / 9
        spec = normalize_collage(_item(endZoom=1.5)) or {}
        none = normalize_collage(_item()) or {}
        t = entrance_over(spec)
        self.assertAlmostEqual(photo_state(spec, 0, t, 0.0, aspect)["scale"],
                               1.5 * photo_state(none, 0, t, 0.0, aspect)["scale"], places=6)
        self.assertAlmostEqual(photo_state(spec, 0, 0.0, 0.0, aspect)["scale"],
                               photo_state(none, 0, 0.0, 0.0, aspect)["scale"], places=6)

    def test_a_turn_destination_is_added_to_the_resting_tilt(self) -> None:
        aspect = 16 / 9
        spec = normalize_collage(_item(endRotate=40)) or {}
        none = normalize_collage(_item()) or {}
        t = entrance_over(spec)
        delta = photo_state(spec, 0, t, 0.0, aspect)["rot"] - photo_state(none, 0, t, 0.0, aspect)["rot"]
        self.assertAlmostEqual(delta, 40.0, places=6)

    def test_it_composes_with_a_motion_and_with_the_fix_point(self) -> None:
        """The destination is not a mode: a `move` motion still travels, from wherever the
        photo was sent, and the anchor still pins the point it was aimed at."""
        aspect = 16 / 9
        alone = normalize_collage(_item(endX=15, motion="move", moveX=10, motionDuration=1.0)) or {}
        t = entrance_over(alone) + 3.0
        st = photo_state(alone, 0, t, 0.0, aspect)
        self.assertGreater(st["dx"], 24.0, f"move did not ride on top of the end: {st['dx']}")
        aimed = normalize_collage(_item(endZoom=2.0, fx=20)) or {}
        grown = photo_state(aimed, 0, entrance_over(aimed) + 1.0, 0.0, aspect)
        self.assertGreater(grown["dx"], 0.0, "the anchor stopped compensating for an authored size")


def entrance_over(spec: dict) -> float:
    """The first moment the arrival is certainly finished."""
    from app.collage import entrance_length
    return entrance_length(spec, 0) + 0.6


def _graph(item: dict, **kw) -> str:
    spec = normalize_collage(item)
    assert spec is not None
    lines, _ = collage_graph(item, W, H, FPS, LEAD_IN + collage_duration(spec) + TAIL,
                             LEAD_IN, 1, "cb", **kw)
    return "".join(lines)


class EndGraphTest(unittest.TestCase):
    def test_an_untouched_project_emits_the_bytes_it_always_did(self) -> None:
        for kw in ({}, {"compact_ladders": True}):
            with self.subTest(**kw):
                self.assertEqual(_graph(_item(), **kw),
                                 _graph(_item(endX=0, endY=0, endZoom=1, endRotate=0), **kw))

    def test_the_position_destination_rides_the_overlay(self) -> None:
        # 18% of a 320px frame, −9% of a 180px one, on the arrival's own progress expression
        graph = _graph(_item(endX=18, endY=-9))
        self.assertRegex(graph, r"overlay=x='[^']*\+57(\.6)?\*")
        self.assertRegex(graph, r"overlay=[^;]*y='[^']*-16(\.2)?\*")

    def test_a_size_destination_needs_the_ladder(self) -> None:
        """`scale` freezes its output size at init, so an authored end size that is not sampled
        renders as no size change at all — the bug this test exists to keep away."""
        for anim in ("pop", "unfold", "fade"):
            with self.subTest(anim=anim):
                plain = _graph(_item(anim=anim))
                zoomed = _graph(_item(anim=anim, endZoom=1.7))
                self.assertGreater(zoomed.count("overlay="), plain.count("overlay="),
                                   f"{anim}: an authored end size added no ladder level")

    def test_every_rotation_the_graph_can_write_carries_the_destination(self) -> None:
        """The graph builds its angle in two shapes — the swinging pendulum's, and the plain
        one — and the authored turn has to be in both, or a photo that ends turned renders
        turned only for some entrances."""
        for anim in ("swing", "pop", "fold", "none"):
            with self.subTest(anim=anim):
                graph = _graph(_item(anim=anim, endRotate=63))
                self.assertIn("63", graph, f"{anim}: the authored turn is not in the angle")
                self.assertIn("rotate=", graph)

    def test_a_turn_destination_widens_the_sprite_canvas(self) -> None:
        flat = _graph(_item())
        turned = _graph(_item(endRotate=80))
        self.assertNotEqual(flat, turned)
        self.assertRegex(turned, r"rotate='[^']*80(\.0)?\*")
        # the last pad in the chain is the sprite canvas; the one before it is the mat
        canvas = lambda g: tuple(map(int, re.findall(r"pad=(\d+):(\d+):\d+:\d+:color", g)[-1]))
        self.assertGreater(canvas(turned)[0], canvas(flat)[0], "the canvas did not grow wider")
        self.assertGreater(canvas(turned)[1], canvas(flat)[1], "the canvas did not grow taller")


def _ffmpeg_bin_():
    return _ffmpeg_bin()


@unittest.skipIf(_ffmpeg_bin() is None, "no FFmpeg binary available")
class RenderedEndTest(unittest.TestCase):
    """`endX` is a claim about where the picture ends up, so measure the picture."""

    def _settled(self, frames: int, compact: bool, **photo):
        ffmpeg = str(_ffmpeg_bin())
        boxes = _boxes(ffmpeg, _item(**photo), frames, compact)
        return [b for b in boxes if b["seen"]]

    def test_the_photo_lands_where_it_was_sent(self) -> None:
        for compact in (False, True):
            with self.subTest(compact=compact):
                # a mat with room to travel, so the soft edge of a box pushed against the
                # frame's own border cannot bias the centroid being compared
                plain = self._settled(44, compact, anim="pop", size=0.7)
                sent = self._settled(44, compact, anim="pop", size=0.7, endX=14, endY=-8)
                # the last frames are after the arrival, so the difference IS the destination
                dx = sent[-1]["cx"] - plain[-1]["cx"]
                dy = sent[-1]["cy"] - plain[-1]["cy"]
                self.assertAlmostEqual(dx, 14 / 100 * W, delta=1.5,
                                       msg="the MP4 did not move the photo across by endX")
                self.assertAlmostEqual(dy, -8 / 100 * H, delta=1.5,
                                       msg="the MP4 did not move the photo down by endY")
                # and the destination is held, not visited: the last frame is the same place
                self.assertAlmostEqual(sent[-4]["cx"], sent[-1]["cx"], places=6)

    def test_the_size_destination_actually_changes_the_size(self) -> None:
        plain = self._settled(40, False, anim="pop", size=0.7)
        grown = self._settled(40, False, anim="pop", size=0.7, endZoom=1.5)
        ratio = grown[-1]["w"] / plain[-1]["w"]
        self.assertAlmostEqual(ratio, 1.5, delta=0.06, msg=f"the rendered box grew by {ratio:.2f}×")

    def test_a_photo_turned_by_hand_is_not_clipped(self) -> None:
        """The rotation headroom has to know about the authored turn: a canvas sized for the
        entrance alone cuts the corners off a photo that ends up on its side."""
        # a small mat, so the turned one still fits inside the frame and what is left is the
        # sprite canvas's own business: without the headroom its corners are cut
        for degrees in (85, -95):
            with self.subTest(degrees=degrees):
                up = self._settled(40, False, anim="pop", size=0.5)
                turned = self._settled(40, False, anim="pop", size=0.5, endRotate=degrees)
                last = turned[-1]
                # a 4:3 mat turned ~90° stands up: taller than it is wide, and whole
                self.assertGreater(last["h"], last["w"],
                                   f"the turned photo is {last['w']:.0f}×{last['h']:.0f}, not standing up")
                self.assertGreater(last["h"], up[-1]["h"] * 1.2,
                                   "the turned photo lost height — the sprite canvas clipped it")
                # …and nothing is missing at the frame's own edges, which is the other way to
                # lose a corner
                self.assertGreater(last["x0"], 0.5, "cut off at the left")
                self.assertLess(last["x1"], W - 0.5, "cut off at the right")
                self.assertGreater(last["y0"], 0.5, "cut off at the top")
                self.assertLess(last["y1"], H - 0.5, "cut off at the bottom")


class EndTwinTest(unittest.TestCase):
    CASES = [
        ("plain", {}),
        ("x", {"endX": 22}),
        ("y", {"endY": -17}),
        ("size", {"endZoom": 1.8}),
        ("shrink", {"endZoom": 0.6}),
        ("turn", {"endRotate": 70}),
        ("all", {"endX": 12, "endY": -6, "endZoom": 1.4, "endRotate": -25}),
        ("with-motion", {"endX": 10, "motion": "move", "moveX": 8}),
        ("with-anchor", {"endZoom": 2.0, "fx": 20, "fy": 80}),
        ("with-entrance", {"_anim": "pop", "endX": 14, "endRotate": 30}),
        ("clamped", {"endX": 900, "endZoom": 40, "endRotate": -900}),
        ("junk", {"endX": "far", "endY": True, "endZoom": None, "endRotate": "x"}),
    ]
    TIMES = [0.0, 0.2, 0.5, 1.0, 1.6, 2.4, 3.6, 5.0]

    def test_the_save_gate_agrees(self) -> None:
        got = _node([{"spec": _spec(f.get("_anim", "none"),
                                    **{k: v for k, v in f.items() if not k.startswith("_")})}
                     for _n, f in self.CASES])
        self.assertEqual(len(got), len(self.CASES))
        for (name, fields), have in zip(self.CASES, got):
            mine = photo_end(normalize_collage(_item(**{k: v for k, v in fields.items()
                                                        if not k.startswith("_")},
                                                anim=fields.get("_anim", "none"))) or {}, 0)
            self.assertEqual(have["end"], mine, f"{name}: {have['end']} vs {mine}")

    def test_python_and_typescript_agree_on_the_path(self) -> None:
        for name, fields in self.CASES:
            with self.subTest(case=name):
                real = {k: v for k, v in fields.items() if not k.startswith("_")}
                spec = normalize_collage(_item(**real, anim=fields.get("_anim", "none"))) or {}
                got = _node([{"spec": _spec(fields.get("_anim", "none"), **real),
                              "times": self.TIMES, "aspect": 16 / 9}])[0]
                for ti, mine, theirs in zip(self.TIMES,
                                            [photo_state(spec, 0, t, 0.0, 16 / 9) for t in self.TIMES],
                                            got["states"]):
                    for key in ("dx", "dy", "scale", "scaleX", "rot"):
                        self.assertAlmostEqual(mine[key], theirs[key], places=6,
                                               msg=f"{name} {key} at {ti}s: {mine[key]} vs {theirs[key]}")


class EndEditorWiringTest(unittest.TestCase):
    def test_the_destination_is_editable_in_both_interfaces(self) -> None:
        v2 = (REPO / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")
        popup = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")
        core = (REPO / "src" / "collageCore.ts").read_text(encoding="utf-8")
        self.assertIn("export function photoEnd (", core)
        for src, where in ((v2, "the second interface"), (popup, "the shipped popup")):
            for field in ("endX", "endY", "endZoom", "endRotate"):
                self.assertIn(field, src, f"{field} is not editable in {where}")
        self.assertIn("Ends at", v2)
        self.assertIn("ends at", popup)


if __name__ == "__main__":
    unittest.main()
