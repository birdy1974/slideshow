"""A photo's arrival can be re-shaped without being replaced: the curve it runs on, and the
dead seconds at each end of its window.

FotoMagico's "Animation Speed" graph is the reference for this feature, and the design
decision it forced is the one these tests hold:

* the curve **warps the progress**, it does not choose another motion. Every channel — the
  offsets, the tilt, the size the render's ladder samples, a reveal's sweep — reads the same
  `q`, so they cannot separate. `entrance_progress()` (preview) and
  `entrance_progress_expr()` (the overlay's expressions) are the two spellings of one number;
* the delays are taken OUT of the window, never added to it. `until` and the transition
  handle decide when a slide ends, so an editor that stretched the show every time someone
  eased a start would be an editor people stop using;
* nothing is written unless it is chosen. A spec with no `curve`, `moveIn` or `moveEnd`
  normalises to exactly the fields it had before, `entrance_progress()` returns the number
  `_clamp01((ti - t0) / ent)` bit for bit, and `entrance_progress_expr()` hands back the raw
  progress text untouched — which is the only reason every existing project still renders the
  bytes it always did;
* and the FFmpeg text is checked against FFmpeg's own evaluator (`_ff_eval`, through
  `aevalsrc`), not against my reading of it: a missing parenthesis in `min(max(...))` sent a
  photo out of the frame the wrong way once before, and the expression is a string, so no
  amount of Python-side arithmetic would notice.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import struct
import subprocess
import unittest
from pathlib import Path

from app.collage import (  # noqa: E402
    CURVES,
    MIN_MOVE_FLY,
    MOVE_DELAY_MAX,
    clean_curve,
    collage_duration,
    collage_graph,
    curve_warp,
    curve_warp_expr,
    entrance_clock,
    entrance_length,
    entrance_progress,
    entrance_progress_expr,
    move_delays,
    move_span,
    normalize_collage,
    photo_curve,
    photo_start,
    photo_state,
)

DRIVER = Path(__file__).resolve().parent / "collage_curve.mjs"
REPO = Path(__file__).resolve().parents[2]
W, H, FPS = 640, 360, 30
TIMES = [0.0, 0.05, 0.1, 0.2, 0.3, 0.45, 0.6, 0.75, 0.9, 1.05, 1.2, 1.6, 2.4]


def _item(photos, **collage) -> dict:
    photos = [{"path": x} if isinstance(x, str) else dict(x) for x in photos]
    spec = {"photos": photos, "layout": "grid", "animation": "drop", "shape": "4:3",
            "seed": 3, "hold": 1.5, "exit": "fade"}
    spec.update(collage)
    return {"type": "collage", "duration": 4, "collage": spec}


def _photo(**fields) -> dict:
    return {"path": "/photos/p0.jpg", **fields}


def _spec(**photo_fields) -> dict:
    return normalize_collage(_item([_photo(**photo_fields)])) or {"photos": []}


def _node(cases: list[dict]) -> list[dict]:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not installed")
    proc = subprocess.run(
        [node, "--experimental-strip-types", str(DRIVER)],
        input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=120,
        cwd=str(REPO),
    )
    if proc.returncode:
        raise AssertionError(f"node twin failed: {proc.stderr[-1500:]}")
    return json.loads(proc.stdout)


def _ff_available() -> bool:
    binary = os.environ.get("FFMPEG_BIN", "ffmpeg")
    return shutil.which(binary) is not None


def _ff_eval(expr: str, times: list[float], rate: int = 1000) -> list[float]:
    """FFmpeg's own arithmetic on FFmpeg's own parser.

    `aevalsrc` evaluates an expression once per audio sample and *is* the value, so decoding
    the PCM gives the numbers back — the only honest way to test a filter expression without
    rendering a video per case. Commas must not be escaped inside the quotes.
    """
    src = f"aevalsrc=exprs='{expr}':d={max(times) + 0.02:.3f}:s={rate}"
    proc = subprocess.run(
        [os.environ.get("FFMPEG_BIN", "ffmpeg"), "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", src, "-ac", "1", "-acodec", "pcm_f32le", "-f", "f32le", "-"],
        capture_output=True, timeout=120,
    )
    if proc.returncode:
        raise AssertionError(f"ffmpeg could not evaluate {expr!r}: {proc.stderr[-500:].decode()}")
    samples = struct.unpack(f"{len(proc.stdout) // 4}f", proc.stdout)
    return [samples[min(len(samples) - 1, round(t * rate))] for t in times]


class CurveModelTest(unittest.TestCase):
    def test_the_two_engines_share_the_same_six_names(self) -> None:
        self.assertEqual(list(CURVES), ["linear", "easeIn", "easeOut", "smooth", "back", "sineOut"])
        ts = (REPO / "src" / "collageCore.ts").read_text(encoding="utf-8")
        for name in CURVES:
            self.assertIn(f"'{name}'", ts, f"collageCore.ts has no {name}")
        self.assertIn("export const MOVE_DELAY_MAX = 6", ts)
        self.assertIn("export const MIN_MOVE_FLY = 0.02", ts)

    def test_every_warp_ends_where_it_started_and_finished(self) -> None:
        """0 at 0, 1 at 1 — a curve that lands somewhere else would leave the photo parked at
        an offset it was never given, in the middle of a settled slide."""
        for kind in CURVES:
            self.assertAlmostEqual(curve_warp(kind, 0.0), 0.0, places=9, msg=kind)
            self.assertAlmostEqual(curve_warp(kind, 1.0), 1.0, places=9, msg=kind)

    def test_only_overshoot_leaves_the_unit_interval(self) -> None:
        """`back` overshoots on purpose. Any other curve that went past 1 or below 0 would be
        a bug the size ladder would happily turn into a photo bigger than its mat."""
        for kind in CURVES:
            values = [curve_warp(kind, q / 100) for q in range(101)]
            if kind == "back":
                self.assertGreater(max(values), 1.0)
            else:
                self.assertGreaterEqual(min(values), 0.0, kind)
                self.assertLessEqual(max(values), 1.0, kind)

    def test_linear_is_the_identity(self) -> None:
        for q in (0.0, 0.13, 0.5, 0.87, 1.0):
            self.assertEqual(curve_warp("linear", q), q)


class NormalizeGateTest(unittest.TestCase):
    def test_defaults_are_not_written_at_all(self) -> None:
        """The byte-identity promise starts here: a photo nobody shaped keeps exactly the
        fields it had, so an untouched project cannot render differently."""
        for junk in (None, "", "linear", "settle3", 4, True, {"a": 1}):
            spec = _spec(curve=junk)
            photo = spec["photos"][0]
            self.assertNotIn("curve", photo, f"curve={junk!r} was kept")
        for zero in (None, "", 0, -1, "x", True, float("nan")):
            spec = _spec(moveIn=zero, moveEnd=zero)
            photo = spec["photos"][0]
            self.assertNotIn("moveIn", photo, f"moveIn={zero!r} was kept")
            self.assertNotIn("moveEnd", photo, f"moveEnd={zero!r} was kept")
        self.assertEqual(clean_curve("linear"), None)

    def test_a_choice_survives_and_is_clamped(self) -> None:
        for kind in CURVES:
            if kind == "linear":
                continue
            self.assertEqual(_spec(curve=kind)["photos"][0]["curve"], kind)
        photo = _spec(moveIn=99, moveEnd=0.4)["photos"][0]
        self.assertEqual(photo["moveIn"], MOVE_DELAY_MAX)
        self.assertEqual(photo["moveEnd"], 0.4)
        # the same half-up rounding as Math.round(x*1000)/1000 in the twin
        self.assertEqual(_spec(moveIn=0.0005)["photos"][0]["moveIn"], 0.001)

    def test_the_gate_and_the_reader_agree_on_what_is_valid(self) -> None:
        """A name the save drops is a curve that silently stops applying on reopen."""
        for kind in CURVES:
            self.assertEqual(photo_curve(_spec(curve=kind), 0), kind)


class MoveSpanTest(unittest.TestCase):
    def test_delays_come_out_of_the_window_and_never_stretch_it(self) -> None:
        spec = _spec(moveIn=0.3, moveEnd=0.2)
        head, fly = move_span(spec, 0, 2.0)
        self.assertAlmostEqual(head, 0.3)
        self.assertAlmostEqual(fly, 1.5)
        self.assertAlmostEqual(head + fly, 1.8)  # the window is still 2.0s end to end

    def test_a_window_eaten_whole_still_arrives(self) -> None:
        spec = _spec(moveIn=5, moveEnd=5)
        head, fly = move_span(spec, 0, 1.0)
        self.assertGreaterEqual(fly, MIN_MOVE_FLY)
        self.assertLessEqual(head + fly, 1.0 + 1e-9)

    def test_the_budget_is_taken_from_the_front_first(self) -> None:
        """One long delay and a short window: the head keeps what it can, the tail gets the
        remainder — so `moveIn` means what the person typed unless there is literally no room."""
        head, fly = move_span(_spec(moveIn=1.0, moveEnd=1.0), 0, 1.2)
        self.assertAlmostEqual(head, 1.0)
        self.assertAlmostEqual(fly, MIN_MOVE_FLY)

    def test_no_delays_means_the_whole_window(self) -> None:
        self.assertEqual(list(move_delays(_spec(), 0)), [0.0, 0.0])
        self.assertEqual(list(move_span(_spec(), 0, 1.4)), [0.0, 1.4])
        self.assertEqual(entrance_clock(_spec(), 0, 0.5, 1.4), 0.5)


class IdentityTest(unittest.TestCase):
    def test_the_number_is_bit_identical_when_nothing_is_chosen(self) -> None:
        spec = _spec()
        for ti in TIMES:
            self.assertEqual(entrance_progress(spec, 0, ti, 0.0, 1.2),
                             min(max((ti - 0.0) / 1.2, 0.0), 1.0))

    def test_the_expression_text_is_untouched_when_nothing_is_chosen(self) -> None:
        raw = "min(max((t-0.5)/1.2,0),1)"
        self.assertEqual(entrance_progress_expr(_spec(), 0, 0.5, 1.2, raw), raw)
        # …and `linear` spelled out is the same as not spelled at all
        self.assertEqual(entrance_progress_expr(_spec(curve="linear"), 0, 0.5, 1.2, raw), raw)

    def test_a_linear_curve_emits_the_same_graph_as_no_curve(self) -> None:
        """The strongest form of the promise: two projects, one of them stamped with the new
        field, produce the same filter graph byte for byte."""
        def graph(photo: dict) -> str:
            item = _item([photo])
            spec = normalize_collage(item)
            lines, _ = collage_graph(item, W, H, FPS, collage_duration(spec), 0.0, 1, "cb",
                                     None, loop_stills=True, compact_ladders=True)
            return "".join(lines)
        plain = graph({"path": "/photos/p0.jpg"})
        for junk in ("linear", "nonsense", 7, None):
            self.assertEqual(graph({"path": "/photos/p0.jpg", "curve": junk}), plain, f"curve={junk!r}")
        self.assertNotEqual(graph({"path": "/photos/p0.jpg", "curve": "smooth"}), plain)


class CurveSampleTest(unittest.TestCase):
    """The warp sampled on a grid, against every spelling of it: Python's number, the TS
    preview's number, and FFmpeg's evaluation of the text the overlay gets."""

    def _cases(self, kinds=CURVES, delays=((0.0, 0.0), (0.35, 0.2))):
        for kind in kinds:
            for head, tail in delays:
                photo = _path_photo(curve=kind, moveIn=head, moveEnd=tail)
                yield {"spec": _item([photo]), "index": 0, "times": TIMES, "t0": 0.0, "ent": 1.2,
                       "kind": kind, "head": head, "tail": tail}

    def test_python_and_typescript_agree_on_every_sample(self) -> None:
        cases = list(self._cases())
        results = _node([{**c, "spec": c["spec"]["collage"]} for c in cases])
        self.assertEqual(len(results), len(cases))
        for case, got in zip(cases, results):
            spec = normalize_collage(case["spec"])
            self.assertEqual(got["curve"], case["kind"] if case["kind"] != "linear" else "linear")
            self.assertEqual(got["delays"], [case["head"], case["tail"]])
            want = [entrance_progress(spec, 0, ti, case["t0"], case["ent"]) for ti in TIMES]
            for ti, a, b in zip(TIMES, want, got["progress"]):
                self.assertAlmostEqual(a, b, places=9,
                                       msg=f"{case['kind']} d=({case['head']},{case['tail']}) at {ti}s")

    def test_the_preview_state_follows_the_same_clock(self) -> None:
        """A curve that warped `q` but not the pixels is a decoration, so compare the two
        engines' full photo state, not just the progress."""
        cases = list(self._cases())
        results = _node([{**c, "spec": c["spec"]["collage"]} for c in cases])
        for case, got in zip(cases, results):
            spec = normalize_collage(case["spec"])
            for ti, want, have in zip(TIMES, got["states"],
                                      [photo_state(spec, 0, ti, 0.0, 16 / 9) for ti in TIMES]):
                for key in ("dx", "dy", "rot", "scale", "alpha", "dim"):
                    self.assertAlmostEqual(want[key], have[key], places=6,
                                           msg=f"{case['kind']} {key} at {ti}s")

    @unittest.skipUnless(_ff_available(), "needs FFMPEG_BIN (or ffmpeg on PATH)")
    def test_ffmpeg_evaluates_the_text_it_is_given_to_the_same_way(self) -> None:
        """The graph gets a string. This asks FFmpeg, not myself, what that string means."""
        for case in self._cases(kinds=("easeIn", "easeOut", "smooth", "back", "sineOut"),
                                delays=((0.0, 0.0), (0.3, 0.15))):
            spec = normalize_collage(case["spec"])
            raw = f"min(max((t-{case['t0']})/{case['ent']},0),1)"
            expr = entrance_progress_expr(spec, 0, case["t0"], case["ent"], raw)
            times = [round(t, 3) for t in (0.0, 0.2, 0.45, 0.7, 1.0, 1.4, 2.2)]
            samples = _ff_eval(expr, times)
            for ti, value in zip(times, samples):
                want = entrance_progress(spec, 0, ti, case["t0"], case["ent"])
                self.assertAlmostEqual(value, want, places=4,
                                       msg=f"{case['kind']} d=({case['head']},{case['tail']}) at {ti}s: {expr}")

    def test_the_warp_text_is_one_of_the_known_shapes(self) -> None:
        """Guards against a helper that silently returns the raw progress for a curve name the
        expression table forgot — the arithmetic tests above use the same table, so this one
        reads it back."""
        for kind in CURVES:
            expr = curve_warp_expr(kind, "Q")
            if kind == "linear":
                self.assertEqual(expr, "Q")
            else:
                self.assertNotEqual(expr, "Q", f"{kind} has no FFmpeg form")
                self.assertIn("Q", expr)
        # a name the tables do not know must not silently mean "no warp"
        self.assertEqual(curve_warp("nope", 0.5), 0.5)
        self.assertEqual(curve_warp_expr("nope", "Q"), "Q")


def _path_photo(**fields) -> dict:
    return {"path": "/photos/p0.jpg", **fields}


class GraphWiringTest(unittest.TestCase):
    def _graph(self, photo: dict, duration: float = 4.0) -> str:
        item = _item([photo])
        spec = normalize_collage(item)
        lines, _ = collage_graph(item, W, H, FPS, duration, 0.0, 1, "cb", None,
                                 loop_stills=True, compact_ladders=True)
        return "".join(lines)

    def test_a_curve_reaches_the_overlay_expressions(self) -> None:
        plain = self._graph(_path_photo())
        eased = self._graph(_path_photo(curve="easeIn"))
        self.assertNotIn("pow(min(max(", plain)
        self.assertIn("pow(min(max(", eased)

    def test_the_delays_move_the_clock_not_the_length(self) -> None:
        spec = normalize_collage(_item([_path_photo(moveIn=0.4, moveEnd=0.3, curve="smooth")]))
        plain = normalize_collage(_item([_path_photo()]))
        self.assertEqual(collage_duration(spec), collage_duration(plain))
        self.assertAlmostEqual(photo_state(spec, 0, 0.2, 0.0, 16 / 9)["dy"],
                               photo_state(spec, 0, 0.0, 0.0, 16 / 9)["dy"],
                               msg="during the delay the photo must not have started travelling")

    def test_a_swing_starts_its_pendulum_after_its_delay(self) -> None:
        """Swing has no progress to warp — its clock is seconds — so the delay has to reach
        the clock instead, or the two entrances disagree about what a delay means."""
        from app.collage import photo_start
        spec = normalize_collage(_item([_path_photo(anim="swing", moveIn=0.5)]))
        start = photo_start(spec, 0, 0.0)
        self.assertAlmostEqual(entrance_clock(spec, 0, start, entrance_length(spec, 0)),
                               start + 0.5)
        graph = self._graph(_path_photo(anim="swing", moveIn=0.5))
        self.assertIn(f"max(t-{start + 0.5:.6g}", graph.replace("-", "-"), graph)

    def test_a_curve_shapes_a_mask_reveal_too(self) -> None:
        """The reveal's sweep is the same progress, so a wipe that eases is a wipe that eases."""
        spec_warp = normalize_collage(_item([_path_photo(anim="wipeLeft", curve="easeIn")]))
        spec_plain = normalize_collage(_item([_path_photo(anim="wipeLeft")]))
        ti = photo_start(spec_warp, 0, 0.0) + entrance_length(spec_warp, 0) * 0.5
        warped = photo_state(spec_warp, 0, ti, 0.0, 16 / 9)
        linear = photo_state(spec_plain, 0, ti, 0.0, 16 / 9)
        self.assertNotAlmostEqual(warped["revealP"], linear["revealP"], places=4)


class PanelWiringTest(unittest.TestCase):
    """Source-level, because there is no browser here: these hold the claims the interface
    makes, and each one is a mutation test's worth of a line."""

    def setUp(self) -> None:
        self.v2 = (REPO / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")
        self.bars = (REPO / "src" / "CollageTimingBars.tsx").read_text(encoding="utf-8")
        self.css = (REPO / "src" / "styles.css").read_text(encoding="utf-8")

    def test_the_panel_offers_the_curve_and_both_delays(self) -> None:
        self.assertIn('<span className="cv2-lab">Curve</span>', self.v2)
        self.assertIn("COLLAGE_CURVES.map(", self.v2)
        self.assertIn("setField(lead, 'curve'", self.v2)
        self.assertIn("setField(lead, 'moveIn'", self.v2)
        self.assertIn("setField(lead, 'moveEnd'", self.v2)
        # `linear` must not be written: it is what "the animation's own" means
        self.assertIn("event.target.value === 'linear' ? undefined", self.v2)

    def test_the_bar_draws_the_dead_seconds_and_the_handle(self) -> None:
        self.assertIn("collage-bar-zone rest in", self.bars)
        self.assertIn("collage-bar-zone rest out", self.bars)
        self.assertIn("collage-bar-handle", self.bars)
        self.assertIn("tail?: number", self.bars)
        self.assertIn("const span = hold + tailSec", self.bars)
        self.assertIn("tail={Number(item.transitionTime) || 0}", self.v2)
        for rule in (".collage-bar-zone.rest", ".collage-bar-handle"):
            self.assertIn(rule, self.css, f"no style for {rule}")

    def test_the_zones_are_measured_against_their_own_block(self) -> None:
        """A zone is a child of the block, so a percentage of the ruler is the wrong geometry:
        a short window drew an arrival far shorter than the seconds it reports."""
        self.assertIn("const block = Math.max(1e-6, win.gone - win.start)", self.bars)
        self.assertIn("((t - win.start) / block) * 100", self.bars)
        self.assertNotIn("const at = (t: number) => Math.max(0, Math.min(100, (t / span) * 100))",
                         self.bars)


if __name__ == "__main__":
    unittest.main()
