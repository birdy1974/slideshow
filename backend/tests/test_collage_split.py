"""A5 — Split at the playhead: cut a slide in two and keep both halves the same show.

FotoMagico's `C` halves a slide. On a plain picture that is a duration edit. On a collage it is
not: photo i lands *after the sum of the delays before it* and everyone lingers until the pile's
own end, so if each half re-derives its schedule after the cut, every photo moves — and the two
halves are two different collages that happen to share a picture list.

The fix is the one the timing bars already use: write the boundaries down as authored `at`,
`leave` and `until`. Nothing new is stored and the render needs no new code — the halves simply
say what they used to imply. So the tests here are about that claim, and they are read back with
`app.collage`, the render's own truth:

    photo_window(left half)   == photo_window(original) clipped to the cut
    photo_window(right half)  == photo_window(original) shifted back by the cut

…plus a rendered check, because a split that is right in the arithmetic and wrong in the MP4 is
still wrong.

Two decisions are asserted on purpose. The cut does not fall in the middle of an animation: a
photo arriving or departing at the requested time takes the whole animation with it, and the cut
moves to the nearest still moment (the alternative reads as a glitch, not as a cut). And a photo
that straddles the cut is *already landed* when the second half opens — its arrival belongs to the
first half — so the second half carries it with `anim: "none"` rather than playing its entrance a
second time.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from app.collage import (  # noqa: E402
    collage_duration,
    collage_graph,
    last_photo_gone,
    normalize_collage,
    photo_window,
)
from tests.test_collage_focus_zoom import FPS, H, LEAD_IN, TAIL, W, _ffmpeg_bin  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DRIVER = Path(__file__).resolve().parent / "slide_split.mjs"


def _node(cases: list[dict]) -> list[dict]:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not installed")
    proc = subprocess.run([node, "--experimental-strip-types", str(DRIVER)],
                          input=json.dumps({"cases": cases}), capture_output=True, text=True,
                          timeout=300, cwd=str(REPO))
    if proc.returncode:
        raise AssertionError(f"node twin failed: {proc.stderr[-1500:]}")
    return json.loads(proc.stdout)


def _pile(n: int, layout: str = "free", **over) -> dict:
    """A pile of `n` red mats, staggered, with a long enough hold that the middle of the slide is
    photos simply being looked at: that is where a cut has to be able to fall."""
    return {"layout": layout, "animation": over.pop("animation", "pop"), "shape": "4:3",
            "hold": over.pop("hold", 2.5), "seed": 7, "frame": {"shape": "none", "shadow": False},
            "photos": [dict({"path": f"/photos/p{i}.jpg", "name": f"p{i}.jpg"}, **over) for i in range(n)]}


def _halves(spec: dict, at: float) -> dict:
    """Ask the shipped TypeScript to split, and hand back both halves as the render sees them."""
    got = _node([{"spec": spec, "at": at}])[0]
    return {
        "cut": got["cut"], "moved": got["moved"], "total": got["total"], "windows": got["windows"],
        "plan": got["plan"],
        "left": normalize_collage({"collage": {**spec, "photos": got["left"]}}) or {},
        "right": normalize_collage({"collage": {**spec, "photos": got["right"]}}) or {},
        "rawLeft": got["left"], "rawRight": got["right"],
    }


def _windows(spec: dict) -> list[dict]:
    return [photo_window(spec, i) for i in range(len(spec.get("photos") or []))]


def _totals(ffmpeg: str, item: dict, frames: int, lead_in: float = LEAD_IN) -> list[float]:
    """Per rendered frame, how much picture is on screen: the redness sum over the whole frame.

    Deliberately not geometry math. A mat that is present but transparent, or in the list but not
    drawn, changes this number — which is the point of measuring the MP4 instead of the placement
    table.
    """
    photos = (item.get("collage") or {}).get("photos") or []
    spec = normalize_collage(item)
    duration = lead_in + collage_duration(spec) + TAIL
    lines, last = collage_graph(item, W, H, FPS, duration, lead_in, 1, "cb")
    red = "clip(r(X,Y)-max(g(X,Y),b(X,Y)),0,255)"
    graph = ("[0:v]null[cb];" + "".join(lines) + f"[{last}]geq=r='{red}':g='{red}':b='{red}',format=gray[v]")
    seconds = (frames + 2) / FPS
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
           "-f", "lavfi", "-i", f"color=c=0x606060:s={W}x{H}:r={FPS}:d={seconds}"]
    for _ in range(max(1, len(photos))):
        cmd += ["-f", "lavfi", "-i", f"color=c=red:s=160x120:r={FPS}:d={seconds}"]
    cmd += ["-filter_complex", graph, "-map", "[v]", "-frames:v", str(frames),
            "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=600)
    if proc.returncode:
        raise AssertionError(f"ffmpeg failed ({proc.returncode}):\n"
                             f"{proc.stderr.decode(errors='replace')[-1500:]}")
    size = W * H
    raw = proc.stdout
    if len(raw) < frames * size:
        raise AssertionError(f"expected {frames} frames, got {len(raw) / size:.2f}")
    return [float(sum(raw[k * size:(k + 1) * size])) for k in range(frames)]


class SplitRuleTest(unittest.TestCase):
    """The pure rule, on bare window numbers: where the cut goes, and what each half is told."""

    PILE = _pile(4)

    def test_a_still_moment_is_cut_exactly_where_it_was_asked(self) -> None:
        windows = [{"start": 0.0, "land": 0.5, "leave": 3.0, "gone": 3.4}]
        got = _node([{"windows": windows, "total": 4.0, "at": 1.8}])[0]
        self.assertEqual(got["cut"], 1.8)
        self.assertFalse(got["moved"])

    def test_an_arrival_is_not_cut_in_half(self) -> None:
        # 1.4 is inside the entrance (1.0 → 1.6), so the cut takes the whole arrival with it
        windows = [{"start": 1.0, "land": 1.6, "leave": 3.0, "gone": 3.6}]
        got = _node([{"windows": windows, "total": 4.0, "at": 1.4}])[0]
        self.assertEqual(got["cut"], 1.6, "the cut stayed inside the entrance")
        self.assertTrue(got["moved"])

    def test_a_departure_is_not_cut_in_half(self) -> None:
        windows = [{"start": 0.2, "land": 0.8, "leave": 3.0, "gone": 3.6}]
        got = _node([{"windows": windows, "total": 4.0, "at": 3.3}])[0]
        cut = got["cut"]
        self.assertFalse(0.2 < cut < 0.8, "the cut sat inside an arrival")
        self.assertFalse(3.0 < cut < 3.6, "the cut sat inside a fly-out")
        self.assertIn(cut, [2.8, 3.0])

    def test_the_nearest_still_moment_wins(self) -> None:
        windows = [{"start": 0.4, "land": 1.0, "leave": 4.0, "gone": 4.5},
                   {"start": 1.8, "land": 2.4, "leave": 4.0, "gone": 4.5}]
        self.assertEqual(_node([{"windows": windows, "total": 5.0, "at": 2.2}])[0]["cut"], 2.4)
        self.assertEqual(_node([{"windows": windows, "total": 5.0, "at": 0.9}])[0]["cut"], 1.0)
        # a tie goes to the earlier cut: a photo on screen at the request stays in the first half
        self.assertEqual(_node([{"windows": windows, "total": 5.0, "at": 0.7}])[0]["cut"], 0.4)

    def test_the_cut_keeps_away_from_the_ends(self) -> None:
        # nothing is animating at 0.01, so only the clamp can keep the first half watchable
        windows = [{"start": 0.6, "land": 1.2, "leave": 3.0, "gone": 3.4}]
        self.assertEqual(_node([{"windows": windows, "total": 3.4, "at": 0.01}])[0]["cut"], 0.2)
        # 3.2 is the clamp, and it happens to sit inside a.jpg's fly-out, so the cut steps back
        # to the boundary instead of the wall — the rule is "never inside an animation", not "as
        # close to the edge as allowed"
        edge = _node([{"windows": windows, "total": 3.4, "at": 3.39}])[0]["cut"]
        self.assertLessEqual(edge, 3.2)
        self.assertFalse(any(w and edge > w["start"] and edge < w["land"] for w in windows))
        self.assertFalse(any(w and edge > w["leave"] and edge < w["gone"] for w in windows))
        # and the report says how far it had to move
        moved = _node([{"spec": self.PILE, "at": 0.75}])[0]
        self.assertEqual(moved["shift"], round(abs(moved["cut"] - 0.75), 2))

    def test_a_switched_off_photo_is_carried_whole(self) -> None:
        # a hidden photo has no window to clip and takes no authored times: it holds its slot in
        # both halves, because dropping it would move its neighbours' cascade
        windows = [{"start": 0.0, "land": 0.6, "leave": 3.0, "gone": 3.6}, None]
        photos = [{"path": "/a.jpg", "name": "a.jpg"}, {"path": "/b.jpg", "name": "b.jpg", "hidden": True}]
        got = _node([{"windows": windows, "total": 3.6, "at": 1.6, "photos": photos}])[0]
        for side in ("left", "right"):
            self.assertEqual([p["name"] for p in got[side]], ["a.jpg", "b.jpg"], f"{side} lost the pile")
            self.assertNotIn("at", got[side][1], f"the {side} half authored a switched-off photo")

    def test_a_photo_that_begins_at_the_cut_belongs_to_the_second_half(self) -> None:
        # the cut is the first half's last frame, not its first: a photo that starts there, or a
        # photo that is gone by then, appears in exactly one of the two lists
        windows = [{"start": 0.0, "land": 0.5, "leave": 3.0, "gone": 3.4},
                   {"start": 2.0, "land": 2.6, "leave": 4.0, "gone": 4.4},
                   {"start": 0.8, "land": 1.2, "leave": 1.8, "gone": 2.0}]
        got = _node([{"windows": windows, "total": 4.4, "at": 2.0,
                      "photos": [{"path": "/a.jpg", "name": "a.jpg"}, {"path": "/b.jpg", "name": "b.jpg"},
                                 {"path": "/c.jpg", "name": "c.jpg"}]}])[0]
        self.assertEqual(got["cut"], 2.0, "a still instant was moved for no reason")
        # a.jpg is on screen across the cut so it is in both; c.jpg is gone exactly at it, so it
        # is in the first half only; b.jpg has not started, so it is in the second half only
        self.assertEqual([p["name"] for p in got["left"]], ["a.jpg", "c.jpg"])
        self.assertEqual([p["name"] for p in got["right"]], ["a.jpg", "b.jpg"])
        self.assertEqual(got["left"][1]["until"], 2.0, "a photo was allowed to outlive the cut")
        self.assertEqual(got["right"][0]["at"], 0, "a carried photo was aimed before the second half")

    def test_a_half_with_nothing_in_it_is_reported(self) -> None:
        # nothing on screen before 3.9: the first half would be an empty slide
        windows = [{"start": 4.0, "land": 4.5, "leave": 5.0, "gone": 5.4}]
        photos = [{"path": "/a.jpg", "name": "a.jpg"}]
        got = _node([{"windows": windows, "total": 5.4, "at": 0.5, "min": 0.2, "photos": photos}])[0]
        self.assertEqual(got["left"], [], "the first half was given a photo nobody could see")
        self.assertTrue(got["impossible"], "an empty half was not reported, so the app would write it")
        self.assertEqual([p["name"] for p in got["right"]], ["a.jpg"])
        # the other way round has no such problem: a photo is on screen until its own `gone`, so a
        # late cut still leaves the second half something to show — the rule is about the picture,
        # not about the clock
        back = _node([{"windows": windows, "total": 5.4, "at": 5.3, "min": 0.2, "photos": photos}])[0]
        self.assertEqual([p["name"] for p in back["right"]], ["a.jpg"])
        self.assertEqual(back["cut"], 5.0, "the cut stayed inside the fly-out")


class CollageSplitTest(unittest.TestCase):
    """The halves, read back by the render's own engine."""

    SPEC = _pile(4)

    def test_both_engines_read_the_same_windows(self) -> None:
        # the split plans from the TypeScript windows; if Python's `photo_window` disagrees, the
        # cut is planned against a show that does not exist
        got = _node([{"spec": self.SPEC, "at": 2.0}])[0]
        mine = _windows(normalize_collage({"collage": self.SPEC}) or {})
        self.assertEqual(len(mine), len(got["windows"]))
        for a, b in zip(mine, got["windows"]):
            for key in ("start", "land", "leave", "gone"):
                self.assertAlmostEqual(a[key], b[key], places=2, msg=f"the two engines differ on {key}")

    def test_the_two_halves_add_up_to_the_original(self) -> None:
        """The claim the whole feature makes: clipped on the left, shifted on the right."""
        for at in (1.2, 2.0, 2.7, 3.4):
            with self.subTest(at=at):
                spec = normalize_collage({"collage": self.SPEC}) or {}
                orig = _windows(spec)
                total = last_photo_gone(spec)
                halves = _halves(self.SPEC, at)
                cut = halves["cut"]
                for side in ("left", "right"):
                    entries = halves["plan"][side]
                    photos = (halves[side].get("photos") or [])
                    self.assertEqual(len(entries), len(photos), f"the {side} half lost a photo")
                    for k, entry in enumerate(entries):
                        win = photo_window(halves[side], k)
                        was = orig[entry["index"]]
                        if side == "left":
                            self.assertAlmostEqual(win["start"], was["start"], places=2,
                                                   msg=f"photo {entry['index']} moved its arrival")
                            self.assertAlmostEqual(win["gone"], min(was["gone"], cut), places=2,
                                                   msg=f"photo {entry['index']} outlived the cut")
                        else:
                            self.assertAlmostEqual(win["start"], max(0.0, was["start"] - cut), places=2,
                                                   msg=f"photo {entry['index']} arrived late in half two")
                            self.assertAlmostEqual(win["gone"], was["gone"] - cut, places=2,
                                                   msg=f"photo {entry['index']} never finished in half two")
                self.assertLessEqual(last_photo_gone(halves["left"]), cut + 0.02,
                                     "the first half outlives the cut")
                self.assertLessEqual(last_photo_gone(halves["right"]), total - cut + 0.02,
                                     "the second half is longer than what was left of the slide")

    def test_the_timing_is_written_down_not_re_derived(self) -> None:
        # the point of the authored numbers: after the cut, a photo's arrival no longer depends on
        # the photos in front of it, which is what makes the halves independent of each other
        halves = _halves(self.SPEC, 2.0)
        for side in ("rawLeft", "rawRight"):
            for photo in halves[side]:
                if photo.get("hidden") is True:
                    continue
                self.assertIn("at", photo, f"a {side} photo left its arrival to the cascade")
                self.assertIn("until", photo, f"a {side} photo left its stop to the pile")
                # a negative authored time is unreadable: `photo_at` rejects it and the cascade
                # speaks again, which is the exact thing the split exists to prevent
                self.assertGreaterEqual(photo["at"], 0, f"a {side} photo was aimed before its start")
                self.assertGreaterEqual(photo["until"], 0, f"a {side} photo was aimed before its start")

    def test_the_second_half_opens_with_the_photo_already_landed(self) -> None:
        """A straddler's arrival belongs to the first half. Repeating it would be a second pop and
        cutting it would be a jump, so the second half shows it as it already is."""
        halves = _halves(self.SPEC, 2.0)
        cut = halves["cut"]
        spec = normalize_collage({"collage": self.SPEC}) or {}
        orig = _windows(spec)
        straddlers = [e for e in halves["plan"]["right"] if orig[e["index"]]["start"] < cut]
        self.assertTrue(straddlers, "this cut moved nothing across at all — pick a different time")
        for entry in straddlers:
            self.assertTrue(entry["skipEntrance"], "a carried photo was allowed to re-arrive")
            photo = next(p for p in halves["rawRight"] if p["name"] == f"p{entry['index']}.jpg")
            self.assertEqual(photo.get("anim"), "none",
                             f"photo {entry['index']} plays its entrance a second time")
            self.assertIn("until", photo, f"photo {entry['index']}'s stay in half two is not its own")
            self.assertIn(entry["index"], [e["index"] for e in halves["plan"]["left"]],
                          "a straddler vanished from the first half")
        for entry in (e for e in halves["plan"]["right"] if not e["skipEntrance"]):
            photo = next(p for p in halves["rawRight"] if p["name"] == f"p{entry['index']}.jpg")
            self.assertNotEqual(photo.get("anim"), "none",
                                "a photo that arrives after the cut lost its entrance")

    def test_the_written_photos_carry_no_empty_keys(self) -> None:
        # a boundary the plan does not want is deleted, not nulled: the saved project is the
        # render's input, and a `"leave": null` in it is a field every reader must learn about
        halves = _halves(self.SPEC, 2.0)
        for side in ("rawLeft", "rawRight"):
            for photo in halves[side]:
                for key, value in photo.items():
                    self.assertIsNotNone(value, f"{side} stored {key} as null")

    def test_an_authored_departure_keeps_its_own_length(self) -> None:
        # a departure pulled in by hand is the timing bars' own work, and it is a *length* as much
        # as an instant: `leave` is where the fly starts, `until` where the photo is gone. A split
        # that kept only the end would let the animation's default length speak instead, and the
        # photo would leave earlier than the person timed it
        spec = _pile(3, exit="flip", until=4.4, leave=3.0)
        halves = _halves(spec, 2.0)
        cut = halves["cut"]
        self.assertEqual(cut, 2.0, "a still moment was moved for no reason")
        orig = _windows(normalize_collage({"collage": spec}) or {})
        self.assertGreater(orig[0]["gone"] - orig[0]["leave"], 0.1, "the test pile has no fly to measure")
        for k, entry in enumerate(halves["plan"]["right"]):
            was, now = orig[entry["index"]], photo_window(halves["right"], k)
            self.assertAlmostEqual(now["leave"], round(was["leave"] - cut, 2), places=2,
                                   msg="the fly-out lost its start, so its length is the default again")
            self.assertAlmostEqual(now["gone"], round(was["gone"] - cut, 2), places=2)
        for k, entry in enumerate(halves["plan"]["left"]):
            now = photo_window(halves["left"], k)
            self.assertLessEqual(now["gone"], cut + 0.01, "the first half outlived the cut")
        # and what is written is readable: no empty windows, no stop before its start
        for side in ("rawLeft", "rawRight"):
            for photo in halves[side]:
                self.assertGreater(photo["until"], photo["at"], f"{side} authored an empty window")
                if photo.get("leave") is not None:
                    self.assertLess(photo["leave"], photo["until"], f"{side} authored a stop after its end")
                    self.assertGreater(photo["leave"], photo["at"], f"{side} authored a flight before its arrival")

    def test_the_cut_does_not_invent_or_drop_a_picture(self) -> None:
        halves = _halves(self.SPEC, 2.0)
        names = lambda seq: [p["name"] for p in seq]  # noqa: E731
        spec = normalize_collage({"collage": self.SPEC}) or {}
        orig = _windows(spec)
        cut = halves["cut"]
        self.assertEqual(names(halves["rawLeft"]), [f"p{i}.jpg" for i, w in enumerate(orig) if w["start"] < cut])
        self.assertEqual(names(halves["rawRight"]), [f"p{i}.jpg" for i, w in enumerate(orig) if w["gone"] > cut])


class SplitWiringTest(unittest.TestCase):
    """The operation has to be reachable, and reachable from where the playhead actually is."""

    def test_the_app_halves_the_item_it_is_told(self) -> None:
        app = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")
        self.assertIn("const splitItem = (id: number, at?: number) => {", app)
        # the halves replace the original in place, and the second one is a new slide
        self.assertIn("return [...items.slice(0, index), left, right, ...items.slice(index + 1)]", app)
        self.assertIn("cloneItem(item, Date.now() + 1)", app)
        # the join is a cut: this app has no cut in its transition list, so it is the floor
        self.assertIn("transitionTime: MIN_TRANSITION_SECONDS", app)

    def test_both_popups_offer_the_cut_at_their_own_playhead(self) -> None:
        app = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")
        v2 = (REPO / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")
        for name, src in (("the old popup", v2), ("the shipped popup", app)):
            self.assertIn("onSplit?: (at: number) => void", src, f"{name} cannot be split from inside")
            self.assertIn("onSplit={onSplit}", src, f"{name} does not pass the cut down to its stage")
        # both mounts, and the button lives on the scrub bar — which is the playhead
        self.assertEqual(app.count("onSplit={at => splitItem(editingCollageFrame, at)}"), 2)
        self.assertIn(">Split here</button>", app)
        self.assertIn("onClick={() => onSplit(at)}", app)

    def test_a_slide_that_cannot_be_halved_is_not_offered(self) -> None:
        app = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")
        # a movie has its own trim editors, and a word-timed caption cannot be cut without stranding
        # words: both are refused rather than silently mangled
        self.assertIn("item.type === 'video'", app)
        self.assertIn("item.karaoke?.words?.length", app)
        self.assertIn("const canSplit = (item: MediaItem | undefined)", app)


class SplitRenderTest(unittest.TestCase):
    """The picture has to agree: run the halves back to back and the frame content is unchanged."""

    def test_the_halves_render_the_same_show(self) -> None:
        ffmpeg = _ffmpeg_bin()
        if ffmpeg is None:
            raise unittest.SkipTest("no FFmpeg binary available")
        spec = _pile(3, hold=3.0)
        item = {"collage": spec}
        total = last_photo_gone(normalize_collage(item) or {})
        halves = _halves(spec, 2.2)
        cut = halves["cut"]
        frames = int(round((LEAD_IN + total + TAIL) * FPS)) + 2
        whole = _totals(str(ffmpeg), item, frames)
        left_frames = int(round((LEAD_IN + cut) * FPS)) + 1
        right_frames = frames
        left = _totals(str(ffmpeg), {"collage": {**spec, "photos": halves["rawLeft"]}}, left_frames)
        # the join is a cut, so the second half has no incoming handle of its own: its first frame
        # is the frame the show needs, at its clock's 0. That is what makes the two halves
        # comparable at all, and it is why `splitItem` puts a cut on the join rather than leaving
        # the original transition there to stretch the show by a handle's worth of clones.
        right = _totals(str(ffmpeg), {"collage": {**spec, "photos": halves["rawRight"]}}, right_frames, lead_in=0.0)
        # the original's clock carries the lead-in the first half keeps, then the cut
        join = int(round((LEAD_IN + cut) * FPS))
        self.assertGreater(max(whole), 255 * 4000, "the pile never appeared — the test proves nothing")
        # the first half is the original, frame for frame, up to the cut
        # only as far as the show itself: past `total` the original is running out its outgoing
        # transition handle, which is not the second half's business
        content = int(round((LEAD_IN + total) * FPS))
        for k in range(1, min(join - 1, len(left))):
            self.assertAlmostEqual(whole[k], left[k], delta=max(255 * 400, whole[k] * 0.02),
                                   msg=f"frame {k}: the first half shows something else")
        # the second half carries on from it
        for k in range(join + 1, min(content, join + len(right))):
            self.assertAlmostEqual(whole[k], right[k - join], delta=max(255 * 400, whole[k] * 0.03),
                                   msg=f"frame {k}: the second half shows something else")


if __name__ == "__main__":
    unittest.main()
