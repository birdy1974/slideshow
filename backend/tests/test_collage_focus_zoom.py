"""A photo can grow to a size the person picked, about a point the person picked.

Two halves of one FotoMagico mechanic — its authored finish state (pan & zoom) and its
fix-point indicator:

* **the `zoom` motion**: an authored destination scale, held. It joins `move` and `turn` as
  the third motion whose end state is a number on the photo rather than a share of the
  strength slider, and it joins `breathe`/`pulse`/`beat` on the size ladder, because FFmpeg's
  `scale` freezes its output dimensions at init. The ladder *samples the twin*, so an authored
  destination needs no new render machinery: the graph gains levels, not expressions.
* **`fx`/`fy`**: the point of the mat that does NOT move while the photo scales. The whole
  compensation is one offset — (focus − centre) × (1 − scale) — applied once, after every
  scale in the chain has spoken.

The rendered checks are the point of this file. A fix point is a claim about pixels: zoom a
photo about its left third and the box's centre has to slide right, in the MP4, by the number
the preview uses. Both ladders are rendered, because the compact variant holds one sprite
re-scaled per frame and takes the correction as an *expression*, while the reference variant
holds discrete sizes and takes it as a literal — a patch that only reaches one of them silently
drops the anchor for whoever renders with the other.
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
    MOTIONS,
    MOTION,
    ONESHOT_MOTIONS,
    SCALE_MOTIONS,
    TARGET_MOTIONS,
    ZOOM_RANGE_MAX,
    ZOOM_RANGE_MIN,
    collage_duration,
    collage_graph,
    focus_shift,
    has_focus,
    mat_height,
    motion_spin,
    normalize_collage,
    photo_focus,
    photo_motion,
    photo_state,
    photo_zoom_to,
    placements,
)

REPO = Path(__file__).resolve().parents[2]
DRIVER = Path(__file__).resolve().parent / "collage_focus.mjs"
W, H, FPS = 320, 180, 25
LEAD_IN, TAIL = 0.4, 0.4


def _spec(anim: str = "none", **photo) -> dict:
    photo = {"path": "/photos/red.jpg", "name": "red.jpg", **photo}
    return {"layout": "grid", "animation": anim, "shape": "4:3", "hold": 2.0, "seed": 3,
            "frame": {"shape": "none", "shadow": False}, "photos": [photo]}


def _item(anim: str = "none", **photo) -> dict:
    return {"collage": _spec(anim, **photo)}


def _node(cases: list[dict]) -> list[dict]:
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


class ZoomMotionTest(unittest.TestCase):
    def test_zoom_is_a_target_motion_that_rides_the_ladder(self) -> None:
        self.assertIn("zoom", MOTIONS)
        self.assertIn("zoom", SCALE_MOTIONS)      # it changes size → the ladder must sample it
        self.assertIn("zoom", ONESHOT_MOTIONS)    # and it holds the end state
        self.assertIn("zoom", TARGET_MOTIONS)     # its amplitude IS the target
        self.assertEqual(MOTION["zoom"]["scale"], 0.0)   # its size comes from the photo
        self.assertEqual(motion_spin(normalize_collage(_item(motion="zoom", zoomTo=2.5)) or {}, 0), 0.0)

    def test_the_destination_clamps_and_junk_means_no_zoom(self) -> None:
        # 0 is dropped on the way in, like every falsy number the person left behind: it
        # reads as "no destination chosen", not as "shrink to nothing".
        for raw, want in ((None, 1.0), ("x", 1.0), (True, 1.0), (float("nan"), 1.0), (0, 1.0),
                          (0.4, 0.4), (-3, ZOOM_RANGE_MIN), (99, ZOOM_RANGE_MAX), (1.25, 1.25)):
            self.assertAlmostEqual(photo_zoom_to(normalize_collage(_item(zoomTo=raw)) or {}, 0),
                                   want, msg=f"zoomTo={raw!r}")

    def test_the_default_is_not_written_and_a_choice_is(self) -> None:
        self.assertNotIn("zoomTo", _photo(_item()))
        self.assertNotIn("zoomTo", _photo(_item(zoomTo=1.0)))
        self.assertEqual(_photo(_item(zoomTo=1.4))["zoomTo"], 1.4)
        self.assertEqual(_photo(_item(zoomTo=99))["zoomTo"], ZOOM_RANGE_MAX)

    def test_it_grows_to_the_size_and_holds_it_there(self) -> None:
        spec = normalize_collage(_item(motion="zoom", zoomTo=1.5, motionDuration=1.0)) or {}
        self.assertLess(photo_state(spec, 0, 0.05, 0.0, 16 / 9)["scale"], 1.05)
        self.assertAlmostEqual(photo_state(spec, 0, 6.0, 0.0, 16 / 9)["scale"], 1.5, places=6)

    def test_an_amount_and_a_strength_are_ignored(self) -> None:
        """Like `move` and `turn`: the destination is the whole story, so the strength
        slider must not be able to talk it out of the size the person typed."""
        plain = normalize_collage(_item(motion="zoom", zoomTo=1.8)) or {}
        fiddled = normalize_collage(_item(motion="zoom", zoomTo=1.8, motionAmount=0.1)) or {}
        for ti in (0.3, 1.0, 3.0):
            self.assertAlmostEqual(photo_state(plain, 0, ti, 0.0, 16 / 9)["scale"],
                                   photo_state(fiddled, 0, ti, 0.0, 16 / 9)["scale"], places=9)


class FocusTest(unittest.TestCase):
    def test_the_centre_is_the_default_and_is_never_written(self) -> None:
        self.assertEqual(photo_focus(normalize_collage(_item()) or {}, 0), (50.0, 50.0))
        self.assertNotIn("fx", _photo(_item()))
        self.assertNotIn("fy", _photo(_item(fx=50, fy=50)))
        self.assertFalse(has_focus(normalize_collage(_item(fx=50, fy=50)) or {}, 0))
        self.assertTrue(has_focus(normalize_collage(_item(fx=20)) or {}, 0))
        self.assertEqual(_photo(_item(fx=140, fy=-40))["fx"], 100.0)
        self.assertEqual(_photo(_item(fx=140, fy=-40))["fy"], 0.0)

    def test_junk_reads_as_the_centre(self) -> None:
        for junk in ("", "x", True, float("nan"), None):
            self.assertEqual(photo_focus(normalize_collage(_item(fx=junk)) or {}, 0)[0], 50.0,
                             f"fx={junk!r}")

    def test_the_shift_is_zero_at_the_centre_and_signed_as_expected(self) -> None:
        aspect = 16 / 9
        self.assertEqual(focus_shift(normalize_collage(_item(motion="zoom", zoomTo=2.0)) or {}, 0,
                                     {"dx": 0.0, "dy": 0.0, "scale": 2.0, "scaleX": 1.0}, aspect),
                         (0.0, 0.0))
        at = normalize_collage(_item(motion="zoom", zoomTo=2.0, fx=20.0)) or {}
        left, top = focus_shift(at, 0, {"dx": 0.0, "dy": 0.0, "scale": 2.0, "scaleX": 1.0}, aspect)
        # S = 2, so the box comes back by (focus − centre) × (1 − 2): an anchor LEFT of centre
        # means the box slides RIGHT, because the anchor is what stays put.
        pl = placements(at, aspect)[0]
        self.assertAlmostEqual(left, (20.0 - 50.0) / 100 * pl["w"] * (1 - 2.0), places=9)
        self.assertGreater(left, 0.0)
        self.assertEqual(top, 0.0)

    def test_the_shift_uses_the_mat_of_this_photo_not_of_any_photo(self) -> None:
        """`mat_height` is the frame's; a photo with its own size or shape has its own mat,
        and an anchor is a percentage of THAT."""
        aspect = 16 / 9
        big = normalize_collage(_item(size=2.4, fx=10.0)) or {}
        small = normalize_collage(_item(size=0.8, fx=10.0)) or {}
        st = {"dx": 0.0, "dy": 0.0, "scale": 2.0, "scaleX": 1.0}
        wide = focus_shift(big, 0, st, aspect)[0]
        narrow = focus_shift(small, 0, st, aspect)[0]
        self.assertGreater(abs(wide), abs(narrow), "the same aim on a smaller mat moves less")
        pl = placements(big, aspect)[0]
        self.assertAlmostEqual(wide, (10.0 - 50.0) / 100 * pl["w"] * (1 - 2.0), places=9)

    def test_a_mirror_does_not_move_the_box(self) -> None:
        """A flop turns the picture inside the mat and leaves the mat where it was, so the
        anchor — read on the unmirrored mat, as the stage marker shows it — holds."""
        aspect = 16 / 9
        spec = normalize_collage(_item(fx=25.0)) or {}
        st = {"dx": 0.0, "dy": 0.0, "scale": 1.5, "scaleX": 1.0}
        a = focus_shift(spec, 0, st, aspect)
        b = focus_shift(spec, 0, {**st, "scaleX": -1.0}, aspect)
        self.assertAlmostEqual(a[0], b[0], places=12)

    def test_a_photo_at_rest_is_not_shifted_at_all(self) -> None:
        """At the size it rests at, (1 − S) is 0: an anchor cannot move a photo that is not
        growing, which is why an untouched project keeps the bytes it always had."""
        aspect = 16 / 9
        spec = normalize_collage(_item(fx=10.0, fy=90.0)) or {}
        self.assertEqual(focus_shift(spec, 0, {"dx": 0, "dy": 0, "scale": 1.0, "scaleX": 1.0}, aspect),
                         (0.0, 0.0))
        rest = photo_state(spec, 0, 0.0, 0.0, aspect)
        plain = photo_state(normalize_collage(_item()) or {}, 0, 0.0, 0.0, aspect)
        self.assertAlmostEqual(rest["dx"], plain["dx"], places=9)
        self.assertAlmostEqual(rest["dy"], plain["dy"], places=9)


def _graph(item: dict, **kw) -> str:
    spec = normalize_collage(item)
    assert spec is not None
    lines, _ = collage_graph(item, W, H, FPS, LEAD_IN + collage_duration(spec) + TAIL,
                             LEAD_IN, 1, "cb", **kw)
    return "".join(lines)


def _xs(graph: str) -> list[str]:
    return re.findall(r"overlay=x='([^']*)'", graph)


def _numbers(exprs: list[str]) -> list[float]:
    """The leading literal of each overlay's x, which is where the anchor correction rides."""
    out = []
    for e in exprs:
        m = re.match(r"^(-?\d+(?:\.\d+)?)", e)
        out.append(float(m.group(1)) if m else float("nan"))
    return out


class LadderGraphTest(unittest.TestCase):
    def test_a_zoom_destination_adds_ladder_levels(self) -> None:
        plain, zoom = _graph(_item()), _graph(_item(motion="zoom", zoomTo=1.8, motionDuration=1.5))
        self.assertEqual(plain.count("overlay="), 1)
        self.assertGreater(zoom.count("overlay="), 1, "a photo that changes size needs levels")
        self.assertNotEqual(plain, zoom)

    def test_the_anchor_is_untouched_when_nobody_aimed(self) -> None:
        for kw in ({}, {"compact_ladders": True}):
            with self.subTest(**kw):
                self.assertEqual(_graph(_item(), **kw),
                                 _graph(_item(fx=50, fy=50, zoomTo=1.0), **kw))

    def test_the_reference_ladder_shifts_every_level_that_is_not_at_rest(self) -> None:
        aimed = _graph(_item(motion="zoom", zoomTo=1.6, fx=20.0, fy=80.0))
        centred = _graph(_item(motion="zoom", zoomTo=1.6))
        a, c = _numbers(_xs(aimed)), _numbers(_xs(centred))
        self.assertEqual(len(a), len(c))
        self.assertGreater(len(a), 1)
        self.assertTrue(all(math.isfinite(v) for v in a + c), "literals, not expressions")
        # the first level is the resting size, where (1 − S) is 0 and nothing may move
        self.assertAlmostEqual(a[0], c[0], places=6)
        self.assertTrue(all(x >= y - 1e-9 for x, y in zip(a[1:], c[1:])),
                        f"an anchor left of centre must push every grown level right: {a} vs {c}")
        self.assertTrue(any(x > y + 1e-6 for x, y in zip(a[1:], c[1:])))

    def test_the_compact_ladder_takes_the_correction_as_an_expression(self) -> None:
        # Here ONE sprite is re-scaled every frame, so its width is a term and the anchor's
        # correction has to follow it: `frac*(cw-(w_expr))` is (1 − S) written in sizes.
        aimed = _graph(_item(motion="zoom", zoomTo=1.6, fx=20.0, fy=80.0), compact_ladders=True)
        centred = _graph(_item(motion="zoom", zoomTo=1.6), compact_ladders=True)
        self.assertIn("scale=w=", aimed)
        self.assertEqual(aimed.count("overlay="), 1)
        self.assertEqual(aimed.count("overlay="), centred.count("overlay="))
        self.assertNotEqual(aimed, centred)
        ax = _xs(aimed)[0]
        self.assertRegex(ax, r"\*\(\d+(?:\.\d+)?-\(\d+", "a fraction times (canvas − size expression)")
        self.assertNotIn("*(213-(", _xs(centred)[0])
        # the y lane carries its own correction, on the sprite's own height expression
        ay = re.findall(r"overlay=[^;]*?y='([^']*)'", aimed)[0]
        self.assertRegex(ay, r"\*\(\d+(?:\.\d+)?-\(\d+")
        # the correction is a fraction of a size, so at rest — where the expression equals the
        # canvas — the whole term vanishes and the photo sits where an un-aimed one sits
        self.assertAlmostEqual(_numbers([ax])[0], _numbers(_xs(centred))[0], places=6)

    def test_the_resting_level_does_not_move_in_either_ladder(self) -> None:
        """The first level is the size the photo rests at, where (1 − S) is 0. Whatever ladder
        built the graph, aiming must not have shifted that one."""
        for kw in ({}, {"compact_ladders": True}):
            with self.subTest(**kw):
                aimed = _numbers(_xs(_graph(_item(motion="zoom", zoomTo=1.6, fx=20.0), **kw)))
                centred = _numbers(_xs(_graph(_item(motion="zoom", zoomTo=1.6), **kw)))
                self.assertAlmostEqual(aimed[0], centred[0], places=6)


def _ffmpeg_bin() -> str | None:
    env = os.environ.get("FFMPEG_BIN")
    if env and ((os.path.isabs(env) and os.path.exists(env)) or shutil.which(env)):
        return env
    return shutil.which("ffmpeg")


def _boxes(ffmpeg: str, item: dict, frames: int, compact: bool) -> list[dict]:
    """Per rendered frame, where the red photo actually is: its extent and its centroid.

    The output is a redness mask (`r − max(g, b)`), so the grey bed and nothing else
    contributes; soft bicubic edges count fractionally, which is why the edges are read at a
    threshold instead of at the first non-zero pixel. Measuring the box this way needs no
    knowledge of the sprite canvas, the pad or the ladder's rounding — which is the point: the
    test checks the picture, not the arithmetic that produced it.
    """
    spec = normalize_collage(item)
    duration = LEAD_IN + collage_duration(spec) + TAIL
    lines, last = collage_graph(item, W, H, FPS, duration, LEAD_IN, 1, "cb", compact_ladders=compact)
    red = "clip(r(X,Y)-max(g(X,Y),b(X,Y)),0,255)"
    graph = ("[0:v]null[cb];" + "".join(lines)
             + f"[{last}]geq=r='{red}':g='{red}':b='{red}',format=gray[v]")
    seconds = (frames + 2) / FPS
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
           "-f", "lavfi", "-i", f"color=c=0x606060:s={W}x{H}:r={FPS}:d={seconds}",
           "-f", "lavfi", "-i", f"color=c=red:s=160x120:r={FPS}:d={seconds}",
           "-filter_complex", graph, "-map", "[v]", "-frames:v", str(frames),
           "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=600)
    if proc.returncode:
        raise AssertionError(f"ffmpeg failed ({proc.returncode}):\n"
                             f"{proc.stderr.decode(errors='replace')[-1500:]}")
    raw, size, out = proc.stdout, W * H, []
    if len(raw) < frames * size:
        raise AssertionError(f"expected {frames} frames, got {len(raw) / size:.2f}")
    for k in range(frames):
        f = raw[k * size:(k + 1) * size]
        down = [sum(f[y * W:(y + 1) * W]) for y in range(H)]      # per row
        across = [sum(f[x::W]) for x in range(W)]                 # per column
        total = sum(across)
        if total < 255 * 40:                      # nothing on screen to measure
            out.append({"seen": False, "x0": 0.0, "x1": 0.0, "y0": 0.0, "y1": 0.0,
                        "w": 0.0, "h": 0.0, "cx": float("nan"), "cy": float("nan")})
            continue
        cut = max(across) * 0.12
        live = [x for x, v in enumerate(across) if v > cut]
        x0, x1 = live[0], live[-1] + 1
        livey = [y for y, v in enumerate(down) if v > max(down) * 0.12]
        out.append({"seen": True, "x0": float(x0), "x1": float(x1), "w": float(x1 - x0),
                    "y0": float(livey[0]), "y1": float(livey[-1] + 1), "h": float(livey[-1] - livey[0] + 1),
                    "cx": sum((x + 0.5) * v for x, v in enumerate(across)) / total,
                    "cy": sum((y + 0.5) * v for y, v in enumerate(down)) / total})
    return out


@unittest.skipIf(_ffmpeg_bin() is None, "no FFmpeg binary available")
class RenderedFixPointTest(unittest.TestCase):
    """A fix point is a promise about pixels — that one point of the picture does not move
    while everything around it slides away — so pixels are how it gets checked."""

    FX = 15.0

    def _both(self, ffmpeg: str, frames: int, compact: bool):
        photo = {"motion": "zoom", "zoomTo": 1.55, "motionDuration": 1.0}
        plain = _boxes(ffmpeg, _item(**photo), frames, compact)
        aimed = _boxes(ffmpeg, _item(fx=self.FX, **photo), frames, compact)
        return plain, aimed

    def assert_anchor_holds(self, compact: bool) -> None:
        ffmpeg = str(_ffmpeg_bin())
        plain, aimed = self._both(ffmpeg, 34, compact)
        # The point, measured as a share of the box the photo actually paints: a fifth of the
        # way in from its own left edge, which is exactly what fx = 15 means.
        anchor = lambda b: b["x0"] + self.FX / 100 * b["w"]
        first = next(k for k, b in enumerate(aimed) if b["seen"])
        rest = anchor(aimed[first])
        first_plain = next(b for b in plain if b["seen"])
        drift, plain_drift, grew = [], [], 0
        for mine, theirs in zip(aimed, plain):
            if not mine["seen"]:
                continue
            grew = max(grew, mine["w"] - first_plain["w"])
            if mine["w"] < first_plain["w"] + 8:  # barely grown yet: nothing to cancel
                continue
            drift.append(abs(anchor(mine) - rest))
            plain_drift.append(abs(anchor(theirs) - rest))
        self.assertGreater(len(drift), 6, "no zoomed frames to measure")
        self.assertGreater(grew, 20, "the photo did not visibly change size")
        # A whole pixel is the finest thing the size ladder can promise: each level's sprite is
        # an integer width, and the anchor is a fraction of it, so the point can wander by a
        # couple of pixels as the levels step. What matters is the ratio — aimed versus not.
        self.assertLess(max(drift), 4.0,
                        f"the fix point wandered by {max(drift):.2f}px while the photo grew")
        # …and the measurement is not blind: the same point on the same zoom, un-aimed, has to
        # move a long way. A test that passes on a graph that ignores fx is no test at all.
        self.assertGreater(max(plain_drift), 3 * max(drift),
                           f"an un-aimed zoom moved the point as much as an aimed one "
                           f"({max(plain_drift):.2f} vs {max(drift):.2f})")

    def test_the_reference_ladder_holds_the_point_still(self) -> None:
        self.assert_anchor_holds(compact=False)

    def test_the_compact_ladder_holds_the_point_still(self) -> None:
        self.assert_anchor_holds(compact=True)

    def test_the_centre_is_the_point_that_stays_put_by_default(self) -> None:
        """With no fix point the *centre* is what a zoom holds still — that is the old, and
        the expected, behaviour, and the anchor's own work has to leave it alone."""
        ffmpeg = str(_ffmpeg_bin())
        plain, _ = self._both(ffmpeg, 20, False)
        rest = next(b for b in plain if b["seen"])
        for b in plain:
            if not b["seen"]:
                continue
            self.assertLess(abs(b["cx"] - rest["cx"]), 1.5, "the centre drifted without being asked")
            self.assertLess(abs(b["cy"] - rest["cy"]), 1.5, "the centre drifted without being asked")

    def test_an_untouched_photo_renders_where_it_always_did(self) -> None:
        ffmpeg = str(_ffmpeg_bin())
        plain = _boxes(ffmpeg, _item(), 16, False)
        stamped = _boxes(ffmpeg, _item(fx=50, fy=50, zoomTo=1.0), 16, False)
        for a, b in zip(plain, stamped):
            self.assertEqual(a["seen"], b["seen"])
            if a["seen"]:
                self.assertAlmostEqual(a["cx"], b["cx"], places=6)
                self.assertAlmostEqual(a["cy"], b["cy"], places=6)
                self.assertAlmostEqual(a["w"], b["w"], places=6)


class TwinTest(unittest.TestCase):
    """Python's numbers and the preview's numbers, from the same saved project."""

    CASES = [
        ("plain", {}),
        ("zoom", {"motion": "zoom", "zoomTo": 1.5}),
        ("zoom-centred", {"motion": "zoom", "zoomTo": 1.5, "fx": 50, "fy": 50}),
        ("zoom-aimed", {"motion": "zoom", "zoomTo": 1.5, "fx": 20, "fy": 75}),
        ("aimed-only", {"fx": 12, "fy": 88}),
        ("aimed-and-moved", {"motion": "move", "moveX": 10, "fx": 30}),
        ("aimed-and-kb", {"kenBurns": True, "fx": 25, "fy": 25}),
        ("aimed-and-spin", {"motion": "spin", "motionDuration": 1.5, "fx": 25, "fy": 25}),
        ("aimed-and-flip", {"flipH": True, "fx": 25, "fy": 25}),
        ("aimed-at-the-edge", {"motion": "zoom", "zoomTo": 2.2, "fx": 0, "fy": 100}),
    ]
    TIMES = [0.0, 0.2, 0.5, 1.0, 1.6, 2.4, 3.6, 5.0]

    def test_the_save_gate_keeps_only_choices(self) -> None:
        case = {"spec": _spec(motion="zoom", zoomTo=1.4, fx=30, fy=60)}
        kept = _node([case])[0]["kept"]
        self.assertEqual(kept["zoomTo"], 1.4)
        self.assertEqual(kept["fx"], 30)
        self.assertEqual(kept["fy"], 60)

    def test_python_and_typescript_agree(self) -> None:
        cases = [{"spec": _spec(**fields), "times": self.TIMES, "aspect": 16 / 9}
                 for _name, fields in self.CASES]
        got = _node(cases)
        self.assertEqual(len(got), len(self.CASES))
        for (name, fields), have in zip(self.CASES, got):
            spec = normalize_collage(_item(**fields)) or {}
            self.assertAlmostEqual(have["zoomTo"], photo_zoom_to(spec, 0), places=9, msg=name)
            self.assertEqual(list(have["focus"]), list(photo_focus(spec, 0)), name)
            self.assertEqual(have["hasFocus"], has_focus(spec, 0), name)
            self.assertEqual(have["motion"]["id"], photo_motion(spec, 0)[0], name)
            self.assertAlmostEqual(have["spin"], motion_spin(spec, 0), places=9, msg=name)
            want = [photo_state(spec, 0, ti, 0.0, 16 / 9) for ti in self.TIMES]
            for ti, mine, theirs in zip(self.TIMES, want, have["states"]):
                for key in ("dx", "dy", "scale", "scaleX", "rot", "alpha"):
                    self.assertAlmostEqual(mine[key], theirs[key], places=6,
                                           msg=f"{name} {key} at {ti}s (mine {mine[key]}, "
                                               f"theirs {theirs[key]})")
            shift = _node([{"spec": _spec(**fields), "scale": 1.7, "aspect": 16 / 9}])[0]["shift"]
            mine = focus_shift(spec, 0, {"dx": 0.0, "dy": 0.0, "scale": 1.7, "scaleX": 1.0}, 16 / 9)
            self.assertAlmostEqual(shift[0], mine[0], places=6, msg=f"{name} shift x")
            self.assertAlmostEqual(shift[1], mine[1], places=6, msg=f"{name} shift y")


class EditorWiringTest(unittest.TestCase):
    def setUp(self) -> None:
        self.core = (REPO / "src" / "collageCore.ts").read_text(encoding="utf-8")
        self.v2 = (REPO / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")
        self.stage = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")

    def test_the_readers_exist_on_both_sides(self) -> None:
        py = (REPO / "backend" / "app" / "collage.py").read_text(encoding="utf-8")
        for name in ("photo_zoom_to", "photo_focus", "has_focus", "focus_shift"):
            self.assertIn(f"def {name}(", py, name)
        for name in ("photoZoomTo", "photoFocus", "hasFocus", "focusShift"):
            self.assertIn(f"function {name} (", self.core, name)

    def test_the_preview_counterscales_the_marker_like_the_knob_does(self) -> None:
        """The layer is scaled down to the stage, so a marker written in layer units arrives a
        quarter as big. Everything else on the stage divides that away; so does the crosshair."""
        self.assertRegex(self.stage,
                         r"focusMarkRef[\s\S]{0,900}scale\(\$\{\(1 / k\)\.toFixed\(4\)\}\)")

    def test_the_destination_and_the_anchor_are_editable(self) -> None:
        for src, where in ((self.v2, "the second interface"), (self.stage, "the shipped popup")):
            for field in ("zoomTo", "fx", "fy"):
                self.assertIn(field, src, f"{field} is not editable in {where}")
        self.assertIn("onFocusTarget", self.stage)
        self.assertIn("collage-focus-mark", self.stage)
        self.assertIn(".collage-focus-mark", (REPO / "src" / "styles.css").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
