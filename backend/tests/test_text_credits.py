"""A7 — the two text motions FotoMagico has and this app did not: rolling credits, and a ticker.

Both were *nearly* here already: `credits-rise` moves the block 5 em and `marquee` slides it 40 %
of the frame width. Neither is what a person means by credits, which is that the text goes all the
way through the frame — so the travel cannot be typed, it has to be **measured**: one frame extent
plus the block's own. That is the whole feature, and it is why the numbers live in the engine
(`rollSpan`) rather than in the registry: the distance depends on the font, the text and the frame,
all of which are known only when the caption is compiled.

The second half of the design is Fill versus Fit, FotoMagico's distinction for long text:

  · **Fit** (speed 0) spreads the travel over the text window. It always works, and a long block
    ends up unreadably fast — which is the price of promising it will finish.
  · **Fill** (a speed in em/s) keeps the rate, which is what credits and tickers actually do, and
    then a long block needs a longer slide. The engine cannot pick for the person, so it says what
    the choice costs (`warnings`), and the same text scrolls at the same speed however long the
    block is.

A ticker repeats: the value wraps modulo the span, and because the span includes the block's own
width, the wrap happens while the line is off screen — the one place a discontinuity is invisible.

Parity is asserted by `test_text_motion_twin.py`, which runs *every* registry effect through both
engines and compares each channel; the tests here are about what the numbers mean.
"""
from __future__ import annotations

import math
import subprocess
import unittest
from pathlib import Path

from app.text_motion import (
    READ_EM_PER_S, Caption, Compiler, Layer, block_extent, compile_caption, evaluate, effects, motion_registry,
    roll_span,
)

REPO = Path(__file__).resolve().parents[2]
FONTS = REPO / "public" / "fonts"
W, H, EM = 1280, 720, 64.0


def _cap(stack: list[Layer], text: str = "ONE\nTWO\nTHREE\nFOUR", **kw) -> Caption:
    base = dict(text=text, x=W / 2, y=H / 2, em=EM, stack=stack, start=0.0, end=4.0,
                frame_w=W, frame_h=H, fps=25.0, family="Montserrat", bold=True, colour="#ffffff")
    base.update(kw)
    return Caption(**base)


def _ctx(stack, **kw):
    cap = _cap(stack, **kw)
    return cap, Compiler(cap, FONTS).ctx


def _centre(ctx, t: float, channel: str = "y") -> float:
    """Where the block is on the frame, in pixels, at time t.

    `evaluate` answers in absolute coordinates — the channel offsets, the em and the block's rest
    position have all been folded together, which is exactly what libass is handed. So a travel
    measured in em has to be compared in em × `cap.em`, and a claim about the block being off
    screen is a claim about this number plus half the block's own height.
    """
    return evaluate(ctx, ctx.units["text"][0], t)[channel]


def _shift_em(ctx, t: float, channel: str = "y") -> float:
    """The same offset, back in em: the unit the registry writes its tracks in."""
    return (_centre(ctx, t, channel) - (ctx.units["text"][0].cy if channel == "y" else ctx.units["text"][0].cx)) / ctx.cap.em


class RollSpanTest(unittest.TestCase):
    """The distance is measured, so it follows the text and the frame."""

    def test_the_span_is_the_frame_plus_the_block(self) -> None:
        _cap_, ctx = _ctx([Layer("credits-roll")])
        w, h = block_extent(ctx)
        self.assertGreater(h, 0, "the layout has no block to measure")
        self.assertAlmostEqual(roll_span(ctx, "y"), (H + h) / EM, places=6)
        self.assertAlmostEqual(roll_span(ctx, "x"), (W + w) / EM, places=6)

    def test_a_longer_block_travels_further(self) -> None:
        _, short = _ctx([Layer("credits-roll")], text="ONLY")
        _, long = _ctx([Layer("credits-roll")], text="A\nB\nC\nD\nE\nF\nG\nH")
        self.assertGreater(roll_span(long, "y"), roll_span(short, "y") + 1.0,
                           "the roll does not care how tall the text is")
        self.assertGreater(roll_span(long, "x"), 0.0)

    def test_a_bigger_frame_travels_further(self) -> None:
        _, small = _ctx([Layer("credits-roll")], frame_h=400)
        _, big = _ctx([Layer("credits-roll")], frame_h=1200)
        self.assertGreater(roll_span(big, "y") - roll_span(small, "y"), 11.0)


class CreditsRollTest(unittest.TestCase):
    """Fit: the whole block passes the frame, once, inside the window."""

    def setUp(self) -> None:
        self.cap, self.ctx = _ctx([Layer("credits-roll")])
        self.span = roll_span(self.ctx, "y")
        _, self.block_h = block_extent(self.ctx)

    def test_the_block_starts_below_the_frame_and_ends_above_it(self) -> None:
        start, end = self.cap.start, self.cap.end
        # at the ends the block's own box is entirely outside the frame — that is the promise a
        # typed "rise 5 em" cannot make
        top_at_start = _centre(self.ctx, start + 0.001) - self.block_h / 2
        bottom_at_end = _centre(self.ctx, end - 0.001) + self.block_h / 2
        self.assertGreaterEqual(top_at_start, H - 1.0, "the credits began already on screen")
        self.assertLessEqual(bottom_at_end, 1.0, "the credits never finished leaving")

    def test_the_travel_is_the_measured_span(self) -> None:
        px = self.cap.em
        travelled = _centre(self.ctx, self.cap.start + 0.001) - _centre(self.ctx, self.cap.end - 0.001)
        # sampled just inside the window's edges, so the shortfall is the two milliseconds of
        # travel at either end — a fraction of an em, and the point is the order of magnitude
        self.assertAlmostEqual(travelled / px, self.span, delta=0.1,
                               msg="the block did not travel the distance the layout needs")

    def test_it_passes_the_middle_at_the_middle(self) -> None:
        mid = (self.cap.start + self.cap.end) / 2
        self.assertAlmostEqual(_centre(self.ctx, mid), H / 2, delta=2.0,
                               msg="the scroll is not centred in its own travel")

    def test_it_only_moves_forward(self) -> None:
        ys = [_centre(self.ctx, t / 25.0) for t in range(0, 101)]
        steps = [b - a for a, b in zip(ys, ys[1:])]
        self.assertTrue(all(s <= 1e-6 for s in steps), "the credits went back down")

    def test_a_speed_is_a_rate_not_a_fraction_of_the_window(self) -> None:
        cap, ctx = _ctx([Layer("credits-roll", params={"speed": 2.0})], end=40.0)
        # Fill: 2 em/s, measured off the clock, whatever the window is
        self.assertAlmostEqual(_shift_em(ctx, 1.0) - _shift_em(ctx, 3.0), 4.0, places=3)
        # and it stops when the block has gone: no infinite travel
        self.assertAlmostEqual(_shift_em(ctx, 39.0), -roll_span(ctx, "y") / 2, places=3)

    def test_a_speed_the_slide_cannot_afford_is_said_out_loud(self) -> None:
        # 20 em of travel at 1 em/s needs 20 s; the window is 4
        cap, ctx = _ctx([Layer("credits-roll", params={"speed": 1.0})],
                        text="A\nB\nC\nD\nE\nF\nG\nH\nI\nJ\nK\nL\nM\nN\nO\nP")
        roomy = _ctx([Layer("credits-roll", params={"speed": 1.0})],
                     text="A\nB\nC\nD\nE\nF\nG\nH\nI\nJ\nK\nL\nM\nN\nO\nP", end=60.0)[1]
        tight = [w for w in ctx.warnings if "Credits roll" in w]
        self.assertTrue(tight, "the engine stayed quiet about a roll it could not finish")
        self.assertIn("speed", " ".join(tight).lower())
        self.assertFalse([w for w in roomy.warnings if "Credits roll" in w],
                         "a window long enough for the same roll was still warned about")

    def test_the_delay_eats_into_the_room_the_warning_measures(self) -> None:
        # a layer that starts late has less window than the slide has, and the warning has to count
        # the same room the roll gets. The travel is measured, so the speed is chosen from it: 3.5 s
        # of roll fits the 4.0 s window, and does not fit the 3.0 s that a 1 s delay leaves.
        text = "\n".join(str(i) for i in range(6))
        _, bctx = _ctx([Layer("credits-roll")], text=text)
        speed = roll_span(bctx, "y") / 3.5
        _, plain = _ctx([Layer("credits-roll", params={"speed": speed})], text=text)
        self.assertEqual([w for w in plain.warnings if "Credits roll" in w], [],
                         "a roll that fits its window was warned about")
        _, late = _ctx([Layer("credits-roll", params={"speed": speed}, delay=1.0)], text=text)
        self.assertTrue([w for w in late.warnings if "Credits roll" in w],
                        "a roll whose own start ate the difference was not warned about")

    def test_a_roll_delayed_past_its_window_does_not_divide_by_it(self) -> None:
        # a layer that starts after its own window ends has no room at all; the warning has to say
        # nothing rather than compute a rate over a zero-second window
        _, ctx = _ctx([Layer("credits-roll", delay=5.0)], text="ONE\nTWO\nTHREE")
        self.assertEqual([w for w in ctx.warnings if "Credits roll" in w], [],
                         "a roll with no window was given a rate to be warned about")
        # and the compiled graph still says where the block sits: the roll is simply not finished
        first = evaluate(ctx, ctx.units["text"][0], 1.0)
        self.assertTrue(math.isfinite(first["y"]), "the roll produced a non-finite position")

    def test_fit_is_quiet_only_when_the_rate_it_invented_is_readable(self) -> None:
        # Fit is not "safe": it always finishes, and the way it finishes is by going as fast as the
        # window demands. Sixteen lines through a 4-second window is 9 em/s — nobody reads that, and
        # the engine says so, which is the other half of what the choice costs.
        text = "\n".join(str(i) for i in range(16))
        _, tight = _ctx([Layer("credits-roll")], text=text)
        fast = [w for w in tight.warnings if "Credits roll" in w]
        self.assertTrue(fast, "a roll that had to run at 9 em/s stayed quiet")
        self.assertIn("faster than most people read", " ".join(fast))
        # the same block on a slide long enough to hold it at a readable pace gets no comment
        _, roomy = _ctx([Layer("credits-roll")], text=text, end=40.0)
        self.assertEqual([w for w in roomy.warnings if "Credits roll" in w], [],
                         "a readable fit was warned about anyway")

    def test_the_rate_limit_is_the_same_number_in_both_engines(self) -> None:
        # the warning is a *threshold*, so a test has to sit on both sides of it, or the two engines
        # could each pick their own and both would look right
        text = "\n".join(str(i) for i in range(6))
        _, bctx = _ctx([Layer("credits-roll")], text=text)
        span = roll_span(bctx, "y")
        just_slow, s1 = _ctx([Layer("credits-roll")], text=text, end=span / (READ_EM_PER_S - 0.5))
        just_fast, s2 = _ctx([Layer("credits-roll")], text=text, end=span / (READ_EM_PER_S + 0.5))
        self.assertEqual([w for w in s1.warnings if "Credits roll" in w], [], "warned at a readable rate")
        self.assertTrue([w for w in s2.warnings if "Credits roll" in w], "silent past the readable rate")


class TickerTest(unittest.TestCase):
    """Fill by default: a constant rate, wrapping while the line is off screen."""

    def setUp(self) -> None:
        # one pass is the frame's width plus the line's own, so the window has to be long enough to
        # see a wrap at all — which is also why a ticker is a hold motion on a slide, not on a frame
        self.speed = 6.0
        self.cap, self.ctx = _ctx([Layer("ticker", params={"speed": self.speed})],
                                  text="BREAKING · SUN SHINES · RAIN FALLS", end=20.0)
        self.span = roll_span(self.ctx, "x")
        self.period = self.span / self.speed
        self.assertGreater(self.period, 1.0, "the window is not long enough for two passes")

    def _x(self, t: float) -> float:
        # the offset in em, not the absolute position: `evaluate` answers in pixels, and a wrap is
        # a statement about the travel
        return _shift_em(self.ctx, t, "x")

    def test_the_line_enters_and_exits_whole(self) -> None:
        _, w = block_extent(self.ctx)
        # the span is the frame plus the line, so a wrap can only happen with the line entirely
        # outside the frame — which is why the discontinuity is invisible
        self.assertGreater(self.span * self.cap.em, W + w - 1.0)
        # sampled a millisecond into the window, so the line has already gone 0.006 em
        self.assertAlmostEqual(self._x(self.cap.start + 0.001), self.span / 2, delta=0.05,
                               msg="the line did not start off screen")

    def test_it_wraps_at_the_same_distance_every_time(self) -> None:
        period = self.period
        a, b = 0.7, 0.7 + period
        self.assertAlmostEqual(self._x(a), self._x(b), places=3,
                               msg="the ticker did not return to the same place after one pass")
        mid = self._x(0.7 + period / 2)
        self.assertLess(mid, self._x(0.7), "the ticker is not travelling left")

    def test_the_wrap_happens_off_screen(self) -> None:
        _, w = block_extent(self.ctx)
        for k in range(1, 4):
            t = k * self.period - 0.001
            centre = _centre(self.ctx, t, "x")
            self.assertLessEqual(centre + w / 2, 1.0,
                                 "the line teleported while part of it was still on screen")

    def test_a_roll_that_wraps_is_never_warned_about_running_out(self) -> None:
        # the ticker never runs out of road, so the Fill warning would be a lie: a short slide
        # with a repeating roll is short and correct anyway
        cap, ctx = _ctx([Layer("ticker", params={"speed": 0.5})], text="A VERY LONG TICKER LINE INDEED")
        self.assertEqual([w for w in ctx.warnings if "Stock ticker" in w and "needs" in w], [],
                         "a repeating roll was warned about as if it had to finish")
        # a single pass of the same travel at the same rate genuinely cannot
        single, sctx = _ctx([Layer("credits-roll", params={"speed": 0.5})], text="A VERY LONG TICKER LINE INDEED")
        self.assertTrue([w for w in sctx.warnings if "Credits roll" in w])

    def test_a_fitted_ticker_is_still_judged_on_readability(self) -> None:
        # Fit means "finish inside the window", repeat or not: a ticker squeezed through the whole
        # travel in four seconds is exactly as unreadable as credits that do the same
        _, fast = _ctx([Layer("ticker", params={"speed": 0.0})], text="LONG TICKER LINE WITH WORDS IN IT")
        self.assertTrue([w for w in fast.warnings if "Stock ticker" in w],
                        "a fitted ticker that had to fly was not mentioned")
        _, slow = _ctx([Layer("ticker", params={"speed": 0.0})], text="ONE LINE", end=30.0)
        self.assertEqual([w for w in slow.warnings if "Stock ticker" in w], [])

    def test_a_speed_is_still_a_rate_here(self) -> None:
        # the ticker's default is a rate, and a rate is the point of a ticker: the same em/s no
        # matter how wide the line is or how long the slide runs
        self.assertAlmostEqual(_shift_em(self.ctx, 1.0, "x") - _shift_em(self.ctx, 2.0, "x"), self.speed, places=3)


class RollCompositionTest(unittest.TestCase):
    """FotoMagico's credits are not one line, and this app's karaoke is per word: the roll has to
    carry the words along instead of fighting them."""

    def setUp(self) -> None:
        self.cap, self.ctx = _ctx([Layer("credits-roll"), Layer("word-pop")], text="ONE TWO THREE FOUR")

    def _state(self, unit, t: float):
        return evaluate(self.ctx, unit, t)

    def test_the_roll_carries_every_word(self) -> None:
        t = 1.0
        block = self._state(self.ctx.units["text"][0], t)
        for word in self.ctx.units["word"]:
            self.assertAlmostEqual(self._state(word, t)["y"], block["y"], places=6,
                                   msg=f"'{word.text}' is not riding the roll")
            self.assertAlmostEqual(self._state(word, t)["tot"]["x"], block["tot"]["x"], places=6)

    def test_the_words_keep_their_own_timing(self) -> None:
        # the roll moves the block, word-pop still decides who is readable: one is bright at the
        # start of the window and the last one is not, and by the end they all are
        first = self._state(self.ctx.units["word"][0], 0.1)["tot"]["opacity"]
        last = self._state(self.ctx.units["word"][-1], 0.1)["tot"]["opacity"]
        self.assertGreater(first, last, "the karaoke entrance did not survive the roll")
        self.assertEqual([self._state(w, 3.9)["tot"]["opacity"] for w in self.ctx.units["word"]],
                         [1.0, 1.0, 1.0, 1.0], "the words never finished arriving")

    def test_a_roll_still_clears_the_frame_with_words_inside_it(self) -> None:
        # the block extent is measured from the whole layout, so the karaoke stack rolls exactly as
        # far as the plain one — the last word leaves too
        _, plain = _ctx([Layer("credits-roll")], text="ONE TWO THREE FOUR")
        self.assertAlmostEqual(roll_span(self.ctx, "y"), roll_span(plain, "y"), places=6)


class RollPresetTest(unittest.TestCase):
    """A person should find the pair as a show, not only as two tiles."""

    def test_a_credits_preset_exists_and_is_a_show_not_a_motion(self) -> None:
        presets = {pr["id"]: pr for pr in motion_registry()["presets"]}
        self.assertIn("rolling-credits", presets)
        ids = [l["effect"] for l in presets["rolling-credits"]["layers"]]
        self.assertIn("credits-roll", ids)
        self.assertEqual(ids[0], "fade", "the credits appeared without arriving")
        self.assertEqual(ids[-1], "fade-out", "the credits left without going out")

    def test_every_preset_layer_resolves(self) -> None:
        fx = effects()
        for pr in motion_registry()["presets"]:
            for layer in pr["layers"]:
                self.assertIn(layer["effect"], fx, f"{pr['id']} references a missing effect")


class RollRegistryTest(unittest.TestCase):
    """The two effects have to be reachable through the same door as every other effect."""

    def test_both_are_registered_as_hold_motions_on_the_whole_block(self) -> None:
        fx = effects()
        for eid in ("credits-roll", "ticker"):
            self.assertIn(eid, fx, f"{eid} is not in the registry the renderer reads")
            self.assertEqual(fx[eid]["phase"], "hold")
            self.assertEqual(fx[eid]["unit"], "text")
            self.assertEqual(fx[eid]["category"], "motion")
            self.assertTrue(any("roll" in (tr or {}) for tr in fx[eid]["tracks"].values()),
                            f"{eid} has no measured travel to compile")
            self.assertIn("speed", [p["name"] for p in fx[eid]["params"]])

    def test_the_neighbouring_effects_were_left_alone(self) -> None:
        # `credits-rise` and `marquee` are in shipped projects: the new pair supplements them, and
        # changing the old numbers would restyle somebody's show without being asked
        fx = effects()
        self.assertEqual(fx["credits-rise"]["tracks"]["y"], [[0, 0], [1, -5]])
        self.assertEqual(fx["marquee"]["tracks"]["vx"], [[0, 0.4], [1, -0.4]])

    def test_the_picker_sees_them(self) -> None:
        # the editor imports registry/text-motion.json directly (src/textFx.ts), so an effect that
        # is in the file is in the browser's list — but only if the label and category the tiles
        # are grouped by are there too
        fx = effects()
        for eid in ("credits-roll", "ticker"):
            self.assertTrue(fx[eid].get("label"), f"{eid} has no label to show")
            self.assertIn(fx[eid]["category"], [c["id"] for c in motion_registry()["categories"]])
        src = (REPO / "src" / "textFx.ts").read_text(encoding="utf-8")
        self.assertIn("import registryData from '../registry/text-motion.json'", src)
        self.assertIn("registry.effects", src)

def _ffmpeg_with_ass() -> str | None:
    """A usable FFmpeg, from the environment the render jobs use — and only if it can burn subtitles.

    `shutil.which` alone is not enough: the repo's own test harness points at a build through
    FFMPEG_BIN, and an ASS burn needs libass compiled in.
    """
    import os
    import shutil

    binary = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")
    if not binary:
        return None
    try:
        listing = subprocess.run([binary, "-hide_banner", "-filters"], capture_output=True,
                                 text=True, timeout=30).stdout
    except Exception:  # noqa: BLE001
        return None
    have = {line.split()[1] for line in listing.splitlines() if len(line.split()) > 2}
    return binary if {"ass", "color"} <= have else None


FFMPEG = _ffmpeg_with_ass()


@unittest.skipUnless(FFMPEG, "needs an FFmpeg with the ass filter")
class RollRenderTest(unittest.TestCase):
    """The promise is about pixels: the text has to actually cross the picture."""

    RW, RH, RFPS = 480, 270, 25

    def _ink(self, ass_text: str, times: list[float]) -> list[dict]:
        """Burn the caption and, per sampled frame, which rows and which columns have ink in them.

        Counting bright pixels per row *and* per column turns one render into both measurements:
        the credits are a vertical story, the ticker a horizontal one.
        """
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "roll.ass"
            path.write_text(ass_text, encoding="utf-8")
            picks = "+".join(f"eq(n\\,{int(round(t * self.RFPS))})" for t in times)
            graph = (f"color=c=black:s={self.RW}x{self.RH}:r={self.RFPS}:d=8,"
                     f"ass=filename={path.as_posix()}:fontsdir={FONTS.as_posix()},"
                     f"select='{picks}',format=rgb24[v]")
            out = subprocess.run([FFMPEG, "-v", "error", "-filter_complex", graph, "-map", "[v]",
                                  "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                                 capture_output=True, timeout=300)
            self.assertEqual(0, out.returncode, out.stderr.decode(errors="replace")[-1200:])
        size = self.RW * self.RH * 3
        frames = [out.stdout[i * size:(i + 1) * size] for i in range(len(out.stdout) // size)]
        self.assertEqual(len(times), len(frames), f"expected {len(times)} frames, got {len(frames)}")
        measured = []
        for f in frames:
            rows, cols = [], []
            for y in range(self.RH):
                row = y * self.RW * 3
                if sum(1 for x in range(0, self.RW, 2) if max(f[row + 3 * x:row + 3 * x + 3]) > 150) > 3:
                    rows.append(y)
            for x in range(0, self.RW, 2):
                if sum(1 for y in range(self.RH) if max(f[y * self.RW * 3 + 3 * x:y * self.RW * 3 + 3 * x + 3]) > 150) > 2:
                    cols.append(x)
            measured.append({"rows": rows, "cols": cols})
        return measured

    def test_the_credits_cross_the_frame_on_screen(self) -> None:
        cap = _cap([Layer("credits-roll")], text="DIRECTED BY\nA\nPERSON\nWITH\nWORDS",
                   x=self.RW / 2, y=self.RH / 2, frame_w=self.RW, frame_h=self.RH,
                   fps=self.RFPS, em=36.0, end=4.0)
        doc, _ = compile_caption(cap, FONTS)
        shots = self._ink(doc, [0.05, 1.0, 2.0, 3.0, 3.95])
        self.assertFalse(shots[0]["rows"], "the block was already on screen at the start")
        self.assertFalse(shots[-1]["rows"], "the block had not left by the end")
        mids = [shots[i]["rows"] for i in (1, 2, 3)]
        self.assertTrue(all(mids), "the credits never crossed the middle of the frame")
        centres = [sum(r) / len(r) for r in mids]
        self.assertEqual(centres, sorted(centres, reverse=True),
                         f"the text is not travelling up: {[round(c, 1) for c in centres]}")
        self.assertGreater(centres[0] - centres[-1], self.RH / 4,
                           "the whole burn barely moved — the travel is not reaching the pixels")

    def test_the_ticker_crosses_the_frame_sideways(self) -> None:
        cap = _cap([Layer("ticker")], text="STOCK TICKER ONE TWO THREE FOUR",
                   x=self.RW / 2, y=self.RH / 2, frame_w=self.RW, frame_h=self.RH,
                   fps=self.RFPS, em=36.0, end=8.0)
        doc, _ = compile_caption(cap, FONTS)
        shots = self._ink(doc, [0.6, 1.2, 1.8])
        self.assertTrue(all(s["cols"] for s in shots), "the line was off screen when it should have been read")
        centres = [sum(c) / len(c) for c in (s["cols"] for s in shots)]
        # right to left, so the ink's centre column falls with every sample — the same direction
        # test as the credits use, on the other axis
        self.assertEqual(centres, sorted(centres, reverse=True),
                         f"the ticker is not travelling left: {[round(c, 1) for c in centres]}")
        self.assertGreater(centres[0] - centres[-1], 20, "the burn moved too little to be a scroll")
        # and the line stays in one horizontal band: a ticker scrolls, it does not rise
        for s in shots:
            self.assertLess(max(s["rows"]) - min(s["rows"]), self.RH / 3)


if __name__ == "__main__":
    unittest.main()
