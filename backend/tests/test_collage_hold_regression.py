"""What the hold means, and what one lane write is allowed to move.

`main`'s #97 read the hold as a *background-only* pause: every photo with no exit is cut at the
last departure, and the remaining seconds belong to the background alone. This branch keeps the
other reading, which is the one the rest of the timing work stands on — **the photos are still on
screen during the hold** — so this file is the fence that decision has to survive:

* `collage_duration()` is the instant the last photo is gone, so the bar's right edge, the render's
  overlay windows and the exported length stay one number;
* the hold moves the automatic schedule with it, because `exit_start()` of a photo with nothing
  authored hangs off `base_duration()`, hold included;
* a stop somebody wrote down is a stop: the hold is a floor under the schedule, not an add-on to an
  authored edge.

The second half of this file is #97's independent-timing fix, which *is* taken. The rule lives in
`writePhotoWindow()` in `src/collageCore.ts` and nowhere else, so the driver below runs the real
TypeScript and the Python engine has to agree with it, number for number, about whether a
neighbour moved.
"""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from app.collage import (base_duration, collage_duration, exit_fly_length, exit_start, last_photo_gone,
                         normalize_collage, photo_state, photo_window)

DRIVER = Path(__file__).resolve().parent / "collage_lane_write.mjs"


def _spec(**extra) -> dict:
    """Three photos on the default cascade, no authored edges."""
    collage = {"photos": [{"path": "a"}, {"path": "b", "delay": 1}, {"path": "c", "delay": 1}],
               "layout": "grid", "animation": "drop", "exit": "none", "hold": 0}
    collage.update(extra)
    spec = normalize_collage({"collage": collage})
    assert spec is not None
    return spec


def _stops(spec: dict) -> list[float]:
    return [round(exit_start(spec, i) + exit_fly_length(spec, i), 3) for i in range(len(spec["photos"]))]


def _alpha(spec: dict, i: int, t: float) -> float:
    return photo_state(spec, i, t, 0.0, 16 / 9)["alpha"]


def _run_driver(cases: list[dict]) -> list[dict]:
    proc = subprocess.run(
        ["node", "--experimental-strip-types", str(DRIVER)],
        input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=120,
        cwd=Path(__file__).resolve().parent,
    )
    if proc.returncode != 0:
        raise AssertionError(f"lane write driver failed:\n{proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


class HoldStaysInsideTheSlide(unittest.TestCase):
    def test_the_photos_are_still_on_screen_for_the_whole_hold(self) -> None:
        """The sentence #97 reversed, said as a number: at the end of the slide there are still
        photos to see, because the hold is their time and not the background's."""
        for hold in (0, 2, 5):
            spec = _spec(hold=hold)
            dur = collage_duration(spec)
            self.assertEqual(dur, round(2.7 + hold, 3), "the hold is on the end of the slide")
            for i in range(len(spec["photos"])):
                self.assertEqual(_alpha(spec, i, dur - 0.02), 1.0, (hold, i))
            self.assertEqual(last_photo_gone(spec), dur, "the slide ends when the last photo is gone")
            self.assertEqual(_stops(spec), [dur] * len(spec["photos"]),
                             "nothing was told to leave, so every window closes with the slide")

    def test_the_hold_moves_the_automatic_exits_with_it(self) -> None:
        """A photo that follows the schedule leaves later when the hold gets longer — which is what
        makes "hold after last" a stay rather than a pause. #97's reading would have kept these stops
        where they were and grown the background behind them."""
        short, long_ = _spec(hold=1), _spec(hold=4)
        self.assertEqual(round(collage_duration(long_) - collage_duration(short), 3), 3.0)
        for i in range(len(short["photos"])):
            self.assertGreater(round(exit_start(long_, i) - exit_start(short, i), 3), 0.0, i)

    def test_an_authored_stop_is_not_stretched_by_the_hold(self) -> None:
        """The other direction of the same rule: a stop somebody wrote down is the stop, and the
        hold is a floor under the schedule rather than something added to that edge."""
        def authored(hold: float) -> dict:
            spec = normalize_collage({"collage": {
                "photos": [{"path": "a", "at": 0, "until": 8}, {"path": "b", "delay": 1},
                           {"path": "c", "delay": 1, "exit": "none"}],
                "layout": "grid", "animation": "drop", "exit": "fade", "hold": hold}})
            assert spec is not None
            return spec

        tight, wide = authored(0), authored(2)
        self.assertEqual(base_duration(tight), 8.0, "the written stop is past the cascade's own landing")
        self.assertEqual(base_duration(wide), base_duration(tight), "and a short hold does not extend it")
        self.assertEqual(collage_duration(wide), 8.58, "the slide is the last departure, which the stop sets")

    def test_the_pile_stays_open_with_a_window_written_past_it(self) -> None:
        """The half of the floor rule that is easy to get wrong. When a written stop holds the slide
        open past last-landing-plus-hold, the photos that follow the schedule do **not** leave at
        their own earlier time and sit there as background: `exit_start()` reads the same
        `base_duration()` the stop decided, so they ride it and stay on screen too. Measured against
        the un-authored pile, where the same accessor lands on last-landing-plus-hold."""
        authored = normalize_collage({"collage": {
            "photos": [{"path": "a", "until": 8}, {"path": "b"}, {"path": "c"}],
            "layout": "grid", "animation": "drop", "exit": "none", "hold": 2}})
        assert authored is not None
        plain = _spec(hold=2)
        self.assertGreater(base_duration(authored), base_duration(plain), "the written stop holds the slide open")
        for i in (1, 2):
            self.assertEqual(photo_window(authored, i)["gone"], base_duration(authored),
                             f"photo {i} stays with the stop instead of leaving at its own schedule")
        self.assertEqual(photo_window(plain, 1)["gone"], base_duration(plain),
                         "and with nothing authored the end is last landing plus the hold")

    def test_a_photo_that_was_told_to_stop_is_cut_there_not_kept(self) -> None:
        """The one part of #97's behaviour this branch shares: `until` is an edge, so a photo pinned
        there is not composited after it, even with no exit picked to leave with."""
        spec = normalize_collage({"collage": {
            "photos": [{"path": "a", "until": 1.5}, {"path": "b"}],
            "layout": "grid", "animation": "drop", "exit": "none", "hold": 6}})
        assert spec is not None
        self.assertEqual(_alpha(spec, 0, 1.52), 0.0)
        self.assertGreater(_alpha(spec, 0, 1.48), 0.0)
        self.assertEqual(_alpha(spec, 1, collage_duration(spec) - 0.02), 1.0,
                         "and its neighbour, which was never pinned, stays to the end of the slide")


class OneLaneWriteLeavesTheOtherWindowsAlone(unittest.TestCase):
    """#97's independent-timing fix, kept: the neighbours were sliding because their windows are
    measured off the shared schedule, and the edit changed that schedule."""

    CASE = {"photos": [{"path": "a", "at": 0, "until": 8}, {"path": "b", "delay": 1},
                       {"path": "c", "delay": 1, "exit": "none"}],
            "layout": "grid", "animation": "drop", "exit": "fade", "hold": 0}

    def test_the_freeze_holds_the_windows_the_viewer_sees(self) -> None:
        result = _run_driver([{"spec": self.CASE, "index": 0, "lane": "until", "value": 10}])[0]
        self.assertEqual(result["before"], [[0, 8], [1.15, 8.58], [2.15, 8]])
        self.assertEqual(result["naive"], [[0, 10], [1.15, 10.58], [2.15, 10]],
                         "a write straight onto the field moves every window that follows the schedule")
        self.assertEqual(result["frozen"], [[0, 10], [1.15, 8.58], [2.15, 8]],
                         "the same edit through the engine moves only the row that was dragged")
        self.assertEqual(result["duration"]["frozen"], 10)
        # Both edges, on every row: pinning only the stop would leave a neighbour's *start* following
        # a schedule the drag just changed, and a row that answers to the pile is not a frozen window.
        self.assertEqual([row["at"] for row in result["stored"]], [0, 1.15, 2.15])
        self.assertEqual([row["until"] for row in result["stored"]], [10, 8.58, 8])

    def test_the_render_agrees_that_the_neighbours_stayed(self) -> None:
        """The stored numbers are the contract, so the Python engine gets the last word: re-read the
        spec the TypeScript wrote and confirm the windows it claims to have preserved are the windows
        the render will actually clip. `photo_window()` is the bar's source of truth here, and a
        divergence would mean the lane promises one film and the renderer cuts another."""
        result = _run_driver([{"spec": self.CASE, "index": 0, "lane": "until", "value": 10}])[0]
        stored = result["stored"]
        collage = {**self.CASE, "photos": [{**photo, "at": row["at"], "until": row["until"]}
                                          for photo, row in zip(self.CASE["photos"], stored)]}
        spec = normalize_collage({"collage": collage})
        assert spec is not None
        for i, (from_s, to_s) in enumerate(result["frozen"]):
            win = photo_window(spec, i)
            self.assertAlmostEqual(win["start"], from_s, places=2, msg=i)
            self.assertAlmostEqual(win["gone"], to_s, places=2, msg=i)
        self.assertAlmostEqual(last_photo_gone(spec), 10.0, places=2)

    def test_a_window_narrower_than_an_entrance_is_still_a_window(self) -> None:
        """Two numbers, both honest: the engine says this photo is gone 0.02 s after it arrives, and
        the lane draws it 0.12 s wide because a block nobody can grab is not a control. The floor is
        `MIN_WINDOW`'s, which the engine keeps as its own constant — the pair the write freezes has to
        be the pair the block shows, or a drag would pin a window the bar never drew."""
        tiny = {"photos": [{"path": "a", "at": 2, "until": 2.02, "exit": "none"}],
                "layout": "grid", "animation": "none", "exit": "none", "hold": 1}
        result = _run_driver([{"spec": tiny, "index": 0, "lane": "until", "value": 4}])[0]
        self.assertEqual(result["before"], [[2, 2.12]], "the block is drawn at the lane's floor")
        self.assertEqual(result["duration"]["before"], 2.02, "while the slide keeps the authored stop")
        self.assertEqual(result["frozen"], [[2, 4]])

    def test_handing_a_row_back_to_the_schedule_pins_nobody(self) -> None:
        """An empty value means "the schedule owns this again". It is the one write that must not
        pin anybody: handing a row back is precisely letting the shared schedule re-derive the pile,
        so the neighbours follow it — and they must do so as *unwritten* rows, or clearing one edge
        would quietly freeze every other window in the collage."""
        result = _run_driver([{"spec": self.CASE, "index": 0, "lane": "until", "value": ""}])[0]
        self.assertEqual([row["until"] for row in result["stored"]][1:], [None, None])
        self.assertEqual([row["at"] for row in result["stored"]][1:], [None, None])
        self.assertEqual(result["frozen"], result["naive"], "auto is a real release, not a freeze")
        self.assertEqual(result["duration"]["frozen"], 3.28, "and the slide shrinks back to the cascade")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
