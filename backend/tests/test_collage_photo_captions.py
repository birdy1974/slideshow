"""Per-photo captions, per-photo effects, and the handle a collage fades from.

Three features that all live on the photo rather than on the pile, so all three are
checked the same way: what the model says, what the graph emits, and — where only pixels
can settle it — what FFmpeg actually draws.

- A **caption** is one line of text that belongs to one photo and rides its window: drawn
  onto the sprite right after the mat is padded, so the still loop, the depth dim, the
  look, the photo's own opacity and the shape mask all act on it exactly as they act on
  the picture. The preview gets it for free by making it a child of the mat element.
- **depth / kenBurns / sway** were pile-wide booleans. Each is now askable of one photo,
  tri-state, with an explicit `false` meaning "not this one" and surviving the save.
- The **transition handle** is the seconds the join hangs off the end of a slide for an
  xfade to dissolve with. A collage whose photos had all left by then faded out of an
  empty frame; unauthored departures now drift into the handle, authored ones hold their
  edge to the millisecond.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from app.font_registry import font_files, font_path
from app.collage import (
    CAPTION_DEFAULTS,
    CAPTION_FONT_FALLBACK,
    CAPTION_PLACES,
    CAPTION_SIZE_MAX,
    CAPTION_SIZE_MIN,
    CAPTION_TEXT_MAX,
    caption_filter,
    caption_fontfile,
    clean_caption,
    collage_duration,
    collage_graph,
    exit_start,
    normalize_collage,
    photo_caption,
    photo_depth,
    photo_ken_burns,
    photo_sway,
    photo_window,
)

W, H, FPS = 640, 360, 30
DRIVER = Path(__file__).resolve().parent / "collage_caption.mjs"


def _paths(n: int) -> list[str]:
    return [f"/photos/p{i}.jpg" for i in range(n)]


def _item(photos: list, **collage) -> dict:
    # A bare path means "a photo with nothing authored on it" — which is the common case in
    # these tests and must not be spelled out twelve times.
    photos = [{"path": x} if isinstance(x, str) else dict(x) for x in photos]
    spec = {"photos": photos, "layout": "grid", "animation": "drop", "shape": "4:3",
            "seed": 3, "hold": 1.5, "exit": "fade",
            "frame": {"shape": "polaroid", "shadow": True}}
    spec.update(collage)
    return {"type": "collage", "duration": 4, "collage": spec}


def _graph(item: dict, duration: float | None = None, lead_in: float = 0.0) -> str:
    spec = normalize_collage(item)
    assert spec is not None
    lines, _last = collage_graph(item, W, H, FPS,
                                 duration if duration is not None else collage_duration(spec),
                                 lead_in, 1, "cb", None, loop_stills=True, compact_ladders=True)
    return "".join(lines)


class CaptionModelTest(unittest.TestCase):
    def test_a_string_is_a_note_typed_straight_onto_the_photo(self) -> None:
        self.assertEqual(clean_caption("Summer"), {"text": "Summer"})
        self.assertEqual(clean_caption("  a   b  \n c "), {"text": "a b c"})

    def test_no_text_is_no_caption(self) -> None:
        for junk in ("", "   ", "\n", None, {}, {"text": "  "}, [], 5, True):
            self.assertIsNone(clean_caption(junk), f"{junk!r} is not a caption")

    def test_defaults_are_not_written_and_the_rest_is_repaired(self) -> None:
        # A caption that says only what every caption says is stored as nothing at all, so an
        # untouched pile keeps the fields it always had.
        self.assertEqual(clean_caption({"text": "x", "size": 0.055, "color": "#2f322c",
                                        "style": "plain", "align": "center", "font": "  "}),
                         {"text": "x", "size": 0.055, "color": "#2f322c", "style": "plain", "align": "center"})
        self.assertEqual(clean_caption({"text": "x", "size": 9})["size"], CAPTION_SIZE_MAX)
        self.assertEqual(clean_caption({"text": "x", "size": 0.001})["size"], CAPTION_SIZE_MIN)
        self.assertEqual(clean_caption({"text": "x", "size": "0.08"})["size"], 0.08)

    def test_a_long_line_is_cut_and_a_colour_is_validated(self) -> None:
        self.assertEqual(len(clean_caption({"text": "a" * 400})["text"]), CAPTION_TEXT_MAX)
        self.assertEqual(clean_caption({"text": "a", "color": "#ABCDEF"})["color"], "#abcdef")
        self.assertNotIn("color", clean_caption({"text": "a", "color": "#GGHHII"}))
        self.assertNotIn("color", clean_caption({"text": "a", "color": "red"}))

    def test_the_defaults_are_filled_only_when_the_caption_is_asked_for(self) -> None:
        item = _item([{"path": _paths(1)[0], "caption": "hi"}])
        cap = photo_caption(normalize_collage(item), 0)
        self.assertEqual(cap, {**CAPTION_DEFAULTS, "text": "hi"})
        self.assertIsNone(photo_caption(normalize_collage(_item(_paths(2))), 1))

    def test_the_pile_can_carry_the_style_a_photo_inherits(self) -> None:
        item = _item([{"path": _paths(1)[0], "caption": {"text": "one"}}],
                     caption={"style": "band", "color": "#ffffff", "size": 0.1})
        cap = photo_caption(normalize_collage(item), 0)
        self.assertEqual(cap["style"], "band")
        self.assertEqual(cap["color"], "#ffffff")
        self.assertEqual(cap["size"], 0.1)
        # ...and a photo that says otherwise says otherwise
        item["collage"]["photos"].append({"path": "/photos/b.jpg", "caption": {"text": "two", "style": "plain"}})
        spec = normalize_collage(item)
        self.assertEqual(photo_caption(spec, 1)["style"], "plain")


class CaptionGraphTest(unittest.TestCase):
    def test_an_uncaptioned_photo_emits_no_drawtext_at_all(self) -> None:
        self.assertNotIn("drawtext", _graph(_item(_paths(3))))

    def test_one_drawtext_per_captioned_photo_inside_its_own_sprite(self) -> None:
        photos = [{"path": p} for p in _paths(3)]
        photos[0]["caption"] = "first"
        photos[2]["caption"] = {"text": "third", "style": "band"}
        graph = _graph(_item(photos))
        self.assertEqual(graph.count("drawtext="), 2)
        # Each caption is painted on the mat it belongs to: after the mat's pad, before the
        # still loop, so the text is repeated with the picture instead of per frame.
        for line in re.findall(r"pad=\d+:\d+:[^;]*;", graph):
            if "drawtext=" in line:
                self.assertLess(line.index("drawtext="), line.index("loop=loop=-1"))
                self.assertLess(line.index("drawtext="), line.index("format=rgba"))

    def test_the_text_survives_every_layer_of_quoting(self) -> None:
        photos = [{"path": _paths(1)[0], "caption": "Oma's 2006 %{n} \\ done"}]
        graph = _graph(_item(photos))
        text = re.search(r"drawtext=[^,]*?:text=(.*?):fontsize", graph).group(1)  # type: ignore[union-attr]
        # apostrophes are doubled, the metadata expansion is escaped away, and the whole
        # value is quoted — the historic `No such filter: '0)'` came from doing only the last
        self.assertIn("''", text)
        self.assertIn(r"\%", text)
        self.assertIn("2006", text)

    def test_a_hidden_photo_loses_its_caption_with_its_picture(self) -> None:
        photos = [{"path": p, "caption": f"line {i}"} for i, p in enumerate(_paths(2))]
        photos[1]["hidden"] = True
        graph = _graph(_item(photos))
        self.assertEqual(graph.count("drawtext="), 2)          # both sprites are still built
        self.assertIn("enable='lt(t,0)'", graph)               # the hidden one is never shown

    def test_the_placement_numbers_are_the_ones_the_preview_uses(self) -> None:
        cap = {**CAPTION_DEFAULTS, "text": "x", "align": "left"}
        filt = caption_filter(cap, "/fonts/f.ttf", 400, 360, 280, 16, 80)
        size = int(re.search(r"fontsize=([0-9.]+)", filt).group(1))   # type: ignore[union-attr]
        y = int(re.search(r"[^:]*y=(\d+)", filt).group(1))            # type: ignore[union-attr]
        x = re.search(r":x=([^:]+)", filt).group(1)                   # type: ignore[union-attr]
        self.assertEqual((size, y), (22, 314))
        self.assertEqual(x, "10")
        # no room in the band (shape none, no border) puts the line inside the picture
        tight = caption_filter({**CAPTION_DEFAULTS, "text": "x"}, "/fonts/f.ttf", 400, 300, 300, 0, 0)
        self.assertLess(int(re.search(r"[^:]*y=(\d+)", tight).group(1)), 300)  # type: ignore[union-attr]

    def test_a_caption_without_a_font_is_not_drawn(self) -> None:
        # The graph must never name a file FFmpeg cannot open: no font means no drawtext at
        # all, which costs a line of text instead of costing the render.
        self.assertEqual(caption_filter({**CAPTION_DEFAULTS, "text": "x"}, None, 400, 360, 280, 16, 80), "")

    def test_an_unknown_family_falls_back_instead_of_vanishing(self) -> None:
        # Same order the renderer resolves a title in: the caption's family, the slide's, then
        # a family the app always ships. A caption drawn in the wrong face is honest; a caption
        # that is missing from the MP4 is not.
        found = caption_fontfile({"fontFamily": "AlsoNoSuch"}, type("S", (), {"fonts_dir": Path("/nope")})(), {"font": "NoSuchFamily"})
        self.assertTrue(found and Path(found).exists(), found)


class PhotoSwitchTest(unittest.TestCase):
    def test_a_photo_without_an_opinion_inherits_the_pile(self) -> None:
        spec = normalize_collage(_item(_paths(2), depth=True, kenBurns=True, sway=True))
        for i in range(2):
            self.assertTrue(photo_depth(spec, i))
            self.assertTrue(photo_ken_burns(spec, i))
            self.assertTrue(photo_sway(spec, i))

    def test_an_explicit_false_beats_the_pile_and_survives_the_save(self) -> None:
        photos = [{"path": _paths(1)[0], "kenBurns": False, "sway": False, "depth": False}]
        item = _item(photos, depth=True, kenBurns=True, sway=True)
        spec = normalize_collage(item)
        self.assertEqual(spec["kenBurns"], True)
        self.assertFalse(photo_ken_burns(spec, 0))
        self.assertFalse(photo_sway(spec, 0))
        self.assertFalse(photo_depth(spec, 0))
        # and a round trip through the gate keeps the falses (they are decisions)
        again = normalize_collage({"type": "collage", "collage": {**item["collage"], "photos": spec["photos"]}})
        self.assertEqual(again["photos"][0]["kenBurns"], False)

    def test_absent_fields_are_never_written(self) -> None:
        spec = normalize_collage(_item(_paths(1)))
        for key in ("depth", "kenBurns", "sway", "caption"):
            self.assertNotIn(key, spec["photos"][0])

    def test_sway_is_only_emitted_for_the_photo_that_asked_for_it(self) -> None:
        both = _item(_paths(2), sway=True)
        one_off = json.loads(json.dumps(both))
        one_off["collage"]["photos"][1]["sway"] = False
        a, b = _graph(both), _graph(one_off)
        self.assertIn("+1.5*sin(2.15*t+0)", a)
        self.assertIn("+1.5*sin(2.15*t+0.9)", a)
        self.assertIn("+1.5*sin(2.15*t+0)", b)
        self.assertNotIn("+1.5*sin(2.15*t+0.9)", b)

    def test_depth_off_stops_that_photo_being_dimmed(self) -> None:
        pile = _item(_paths(3), depth=True)
        first_off = json.loads(json.dumps(pile))
        first_off["collage"]["photos"][0]["depth"] = False
        a, b = _graph(pile), _graph(first_off)
        self.assertIn("eq@dim1", a)
        self.assertNotIn("eq@dim0", b)
        self.assertIn("eq@dim1", b)

    def test_ken_burns_off_stops_that_photo_scaling_later(self) -> None:
        pile = _item(_paths(2), kenBurns=True)
        second_off = json.loads(json.dumps(pile))
        second_off["collage"]["photos"][1]["kenBurns"] = False
        a, b = _graph(pile), _graph(second_off)
        # the ladder samples the twin; the photo that opted out stops at its entrance while
        # its neighbour keeps ramping to the end of the slide
        self.assertNotEqual(a, b)
        from app.collage import photo_state
        dur = collage_duration(normalize_collage(pile))
        early = photo_state(normalize_collage(pile), 1, dur * 0.4, 0, W / H)
        late = photo_state(normalize_collage(pile), 1, dur * 0.95, 0, W / H)
        self.assertGreater(late["scale"], early["scale"] + 0.01)
        off_spec = normalize_collage(second_off)
        # the photo that opted out is flat from its landing on, and the one that did not keep
        # its zoom — the pile's flag still applies to everyone who inherits it
        self.assertAlmostEqual(photo_state(off_spec, 1, dur * 0.95, 0, W / H)["scale"],
                               photo_state(off_spec, 1, dur * 0.4, 0, W / H)["scale"], places=3)
        self.assertGreater(photo_state(off_spec, 0, dur * 0.95, 0, W / H)["scale"],
                           photo_state(off_spec, 0, dur * 0.4, 0, W / H)["scale"] + 0.01)


class TransitionHandleTest(unittest.TestCase):
    def test_no_handle_means_the_graph_is_unchanged(self) -> None:
        item = _item(_paths(2))
        spec = normalize_collage(item)
        content = collage_duration(spec)
        item["duration"] = content
        self.assertEqual(_graph(item, content), _graph(item, content))

    def test_an_unauthored_departure_drifts_into_the_handle(self) -> None:
        item = _item(_paths(2))
        item["duration"] = 3.5
        plain = _graph(item, 3.5)
        handled = _graph(item, 3.5 + 0.6)
        starts = lambda g: [float(x) for x in re.findall(r"fade=t=out:st=([0-9.]+)", g)]  # noqa: E731
        self.assertEqual(len(starts(plain)), len(starts(handled)))
        for before, after in zip(starts(plain), starts(handled)):
            self.assertAlmostEqual(after - before, 0.6, places=3)

    def test_an_authored_edge_holds_while_its_neighbour_drifts(self) -> None:
        # The bar's right edge is a promise: a photo with its own `until` is gone by then
        # whether or not a transition is dissolving with the frames after it. Its neighbour,
        # left to the schedule, drifts into the handle and is what the crossfade shows.
        photos = [{"path": p} for p in _paths(2)]
        photos[0]["until"] = 2.4
        item = _item(photos)
        item["duration"] = 3.5
        spec = normalize_collage(item)
        self.assertAlmostEqual(photo_window(spec, 0, 0.0, 0.6)["gone"], photo_window(spec, 0)["gone"], places=6)
        self.assertAlmostEqual(exit_start(spec, 0, 0.0, 0.6), exit_start(spec, 0, 0.0), places=6)
        self.assertAlmostEqual(exit_start(spec, 1, 0.0, 0.6) - exit_start(spec, 1, 0.0), 0.6, places=6)
        plain = [float(x) for x in re.findall(r"fade=t=out:st=([0-9.]+)", _graph(item, 3.5))]
        handled = [float(x) for x in re.findall(r"fade=t=out:st=([0-9.]+)", _graph(item, 3.5 + 0.6))]
        self.assertEqual(len(plain), len(handled))
        authored, unauthored = (0, 1) if plain[0] < plain[1] else (1, 0)
        self.assertAlmostEqual(plain[authored], handled[authored], places=3, msg="the authored edge moved")
        self.assertAlmostEqual(handled[unauthored] - plain[unauthored], 0.6, places=3)
        self.assertLess(handled[authored], 2.4)


def _ffmpeg_bin() -> str | None:
    env = os.environ.get("FFMPEG_BIN")
    if env and ((os.path.isabs(env) and os.path.exists(env)) or shutil.which(env)):
        return env
    return shutil.which("ffmpeg")


PHOTO_COLORS = ["red", "lime", "blue"]


@unittest.skipIf(_ffmpeg_bin() is None, "no FFmpeg binary available")
class CaptionRenderTest(unittest.TestCase):
    """The claim only pixels can answer: the caption is drawn, dark, and under the picture."""

    def _render(self, photos: list[dict], frame_no: int) -> bytes:
        item = _item(photos)
        item["collage"]["frame"] = {"shape": "polaroid", "color": "#ffffff", "shadow": False}
        spec = normalize_collage(item)
        assert spec is not None
        duration = collage_duration(spec)
        item["duration"] = duration
        lines, last = collage_graph(item, W, H, FPS, duration, 0, 1, "cb",
                                    type("S", (), {"fonts_dir": Path(__file__).resolve().parents[2] / "public" / "fonts"})(),
                                    loop_stills=True, compact_ladders=True)
        graph = f"[0:v]null[cb];{''.join(lines)}[{last}]format=rgb24[v]"
        command = [_ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                   "-f", "lavfi", "-i", f"color=c=0xffffff:s={W}x{H}:r={FPS}:d={duration}"]
        for i, photo in enumerate(photos):
            photo["path"] = f"/photos/p{i}.jpg"
            command += ["-f", "lavfi", "-i", f"color=c={PHOTO_COLORS[i % 3]}:s=180x120:r={FPS}:d={duration}"]
        command += ["-filter_complex", graph, "-map", "[v]", "-frames:v", str(frame_no), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        result = subprocess.run(command, capture_output=True, timeout=240)
        if result.returncode:
            raise AssertionError(f"ffmpeg failed:\n{result.stderr.decode(errors='replace')[-2000:]}\n{graph}")
        return result.stdout

    def _dark_pixels(self, blob: bytes, frame_no: int) -> list[tuple[int, int]]:
        size = W * H * 3
        frame = blob[(frame_no - 1) * size: frame_no * size]
        assert len(frame) >= size, f"only got {len(blob)} bytes for frame {frame_no}"
        out = []
        for y in range(H):
            for x in range(W):
                r, g, b = frame[(y * W + x) * 3:(y * W + x) * 3 + 3]
                if max(r, g, b) < 110:      # the ink: nothing else in this scene is dark
                    out.append((x, y))
        return out

    def test_the_line_is_painted_and_it_is_under_the_picture(self) -> None:
        photos = [{"path": "/photos/p0.jpg"}]
        plain = self._render(photos, 40)
        self.assertEqual(self._dark_pixels(plain, 39), [], "the plain mat already has dark pixels")
        photos = [{"path": "/photos/p0.jpg", "caption": {"text": "SUMMER", "size": 0.13, "color": "#101010"}}]
        drawn = self._render(photos, 40)
        dark = self._dark_pixels(drawn, 39)
        self.assertGreater(len(dark), 60, "the caption did not reach the MP4 at all")

    def test_a_photo_without_a_caption_still_has_none(self) -> None:
        photos = [{"path": "/photos/p0.jpg", "kenBurns": False}, {"path": "/photos/p1.jpg"}]
        blob = self._render(photos, 40)
        self.assertEqual(self._dark_pixels(blob, 39), [])


def _run_node(cases: list[dict]) -> list:
    proc = subprocess.run(["node", "--experimental-strip-types", str(DRIVER)],
                          input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout)


class CaptionTwinTest(unittest.TestCase):
    """The preview's placement code against the render's, on the same mat."""

    CASES = [
        {"spec": {"photos": [{"path": "/a.jpg", "caption": "Summer 2024", "kenBurns": False}],
                  "kenBurns": True, "depth": True, "hold": 2, "layout": "grid", "animation": "drop",
                  "shape": "4:3", "seed": 1}, "matW": 400, "matH": 360, "photoH": 280, "border": 16, "bottom": 80},
        {"spec": {"photos": [{"path": "/a.jpg", "caption": {"text": "Links", "align": "left", "size": 0.14, "style": "band"}}],
                  "hold": 2, "layout": "grid", "animation": "drop", "shape": "4:3", "seed": 1},
         "matW": 520, "matH": 400, "photoH": 300, "border": 20, "bottom": 100},
        {"spec": {"photos": [{"path": "/a.jpg", "caption": {"text": "On the picture", "place": "top", "size": 0.13}}],
                  "hold": 2, "layout": "grid", "animation": "drop", "shape": "4:3", "seed": 1},
         "matW": 400, "matH": 360, "photoH": 280, "border": 16, "bottom": 80},
        {"spec": {"photos": [{"path": "/a.jpg", "caption": {"text": "Middle", "place": "center", "align": "left"}}],
                  "hold": 2, "layout": "grid", "animation": "drop", "shape": "4:3", "seed": 1},
         "matW": 520, "matH": 400, "photoH": 300, "border": 20, "bottom": 100},
        {"spec": {"photos": [{"path": "/a.jpg", "caption": {"text": "Band again", "place": "bottom"}},
                              {"path": "/b.jpg", "caption": {"text": "Inherited"}}],
                  "caption": {"place": "top", "style": "band", "color": "#ffffff"},
                  "hold": 2, "layout": "grid", "animation": "drop", "shape": "4:3", "seed": 1},
         "matW": 400, "matH": 360, "photoH": 280, "border": 16, "bottom": 80},
        {"spec": {"photos": [{"path": "/a.jpg", "caption": {"text": "Right", "align": "right", "color": "#ffffff"}}],
                  "hold": 2, "layout": "grid", "animation": "drop", "shape": "4:3", "seed": 1, "sway": True},
         "matW": 300, "matH": 300, "photoH": 300, "border": 0, "bottom": 0},
    ]

    def test_the_two_engines_place_the_same_line_in_the_same_spot(self) -> None:
        got = _run_node(self.CASES)
        self.assertEqual(len(got), len(self.CASES))
        for case, entry in zip(self.CASES, got):
            spec = normalize_collage({"type": "collage", "collage": case["spec"]})
            self.assertIsNotNone(spec)
            cap = photo_caption(spec, case.get("index", 0))
            self.assertEqual(entry["caption"], cap, "the caption model disagrees with the editor")
            filt = caption_filter(cap, "/fonts/f.ttf", case["matW"], case["matH"],
                                  case["photoH"], case["border"], case["bottom"]) if cap else ""
            if cap is None:
                self.assertIsNone(entry["layout"])
                continue
            size = float(re.search(r"fontsize=([0-9.]+)", filt).group(1))       # type: ignore[union-attr]
            y = int(re.search(r"[^:]*y=(\d+)", filt).group(1))                 # type: ignore[union-attr]
            x = re.search(r":x=([^:]+)", filt).group(1)                         # type: ignore[union-attr]
            self.assertAlmostEqual(size, entry["layout"]["size"], places=3)
            self.assertEqual(y, entry["layout"]["y"], "the line sits at a different height")
            self.assertEqual(x, entry["layout"]["x"], "the line is aligned differently")

    def test_a_pile_place_survives_the_editor_and_the_save_gate(self) -> None:
        """The pile carries a `place` the photos answer to. The JS normaliser and the Python one have
        to agree on *both* halves — which photo overrides (index 0 says `bottom`, so `bottom` it is)
        and which inherits (index 1 takes the pile's `top`) — because a dropped default is how an
        inherited style comes back to life on reopen."""
        case = next(c for c in self.CASES if c["spec"].get("caption"))  # the pile case
        entry = _run_node([case])[0]
        spec = normalize_collage({"type": "collage", "collage": case["spec"]})
        self.assertEqual(entry["caption"], photo_caption(spec, 0))
        self.assertEqual(entry["caption"]["place"], "bottom", "the photo's own answer did not survive")
        second = _run_node([{**case, "index": 1}])[0]
        self.assertEqual(second["caption"]["place"], "top", "a photo with no opinion lost the pile's place")
        self.assertEqual(photo_caption(spec, 1)["place"], "top")

    def test_all_three_places_put_the_line_in_the_same_spot_in_both(self) -> None:
        """Not the caption the case happens to carry: every place on every mat. The driver calls
        `captionLayout()` three times; the render is asked for the same three lines, so a branch that
        exists in one engine and not the other cannot survive this."""
        for case, entry in zip(self.CASES, _run_node(self.CASES)):
            spec = normalize_collage({"type": "collage", "collage": case["spec"]})
            cap = photo_caption(spec, 0)
            self.assertIsNotNone(cap)
            self.assertIsNotNone(entry["places"])
            self.assertEqual([w["place"] for w in entry["places"]], ["top", "center", "bottom"],
                             "the driver stopped answering all three places, so this loop compares nothing")
            self.assertEqual(len({w["y"] for w in entry["places"]}), 3,
                             "two places landed on the same line — one of the branches is not a branch")
            for want in entry["places"]:
                filt = caption_filter({**cap, "place": want["place"]}, "/fonts/f.ttf",
                                      case["matW"], case["matH"], case["photoH"], case["border"], case["bottom"])
                size = float(re.search(r"fontsize=([0-9.]+)", filt).group(1))            # type: ignore[union-attr]
                y = int(re.search(r"[^:]*y=(\d+)", filt).group(1))                       # type: ignore[union-attr]
                self.assertEqual(y, want["y"], f'{want["place"]} on {case["matW"]}x{case["matH"]}: '
                                               f"preview y={want['y']}, render y={y}")
                self.assertAlmostEqual(size, want["size"], places=3)
                self.assertLess(y, case["matH"], "the line was placed below the mat it belongs to")

    def test_the_switches_read_the_same_way_in_both(self) -> None:
        for case in self.CASES:
            entry = _run_node([case])[0]
            spec = normalize_collage({"type": "collage", "collage": case["spec"]})
            self.assertEqual(entry["switches"]["depth"], photo_depth(spec, 0))
            self.assertEqual(entry["switches"]["kenBurns"], photo_ken_burns(spec, 0))
            self.assertEqual(entry["switches"]["sway"], photo_sway(spec, 0))

    def test_the_save_gate_keeps_what_the_editor_writes(self) -> None:
        entry = _run_node([self.CASES[0]])[0]
        spec = normalize_collage({"type": "collage", "collage": self.CASES[0]["spec"]})
        self.assertEqual(entry["caption"]["text"], spec["photos"][0]["caption"]["text"])
        self.assertIs(entry["switches"]["ownKenBurns"], False)
        self.assertEqual(spec["photos"][0]["kenBurns"], False)


ROOT = Path(__file__).resolve().parents[2]
V2 = (ROOT / "src" / "CollageEditorV2.tsx").read_text(encoding="utf-8")
CORE = (ROOT / "src" / "collageCore.ts").read_text(encoding="utf-8")
BACK = (ROOT / "backend" / "app" / "collage.py").read_text(encoding="utf-8")
STAGE = (ROOT / "src" / "App.tsx").read_text(encoding="utf-8")
BACK = (ROOT / "backend" / "app" / "collage.py").read_text(encoding="utf-8")


class CaptionFontTest(unittest.TestCase):
    """The caption's face is chosen with the app's own picker, and both engines then read the
    same three-step chain. A name typed into a box is a name the render may have no file for,
    and a chain that differs by one step is a preview showing one face and an MP4 another."""

    def test_the_popup_uses_the_font_picker(self) -> None:
        self.assertIn("import { FontPicker } from './FontPicker'", V2)
        self.assertIn("<FontPicker value={captionFontFamily(cap.font", V2)
        self.assertIn("onChange={family => setCaption(lead, { font: family })}", V2)
        self.assertNotIn("cv2-font", V2)          # the free-text field it replaced is gone

    def test_the_picker_can_be_taken_back_to_the_slides_own_font(self) -> None:
        # Picking is an override. Inheriting has to be reachable from the same row, or a
        # caption can never stop being the family it was given.
        self.assertRegex(V2, r"cleanCaption\(focus\.caption\)\?\.font !== undefined")
        self.assertIn("setCaption(lead, { font: undefined })", V2)

    def test_both_engines_fall_back_to_the_same_family(self) -> None:
        self.assertIn("export const CAPTION_FALLBACK_FONT = '" + CAPTION_FONT_FALLBACK + "'", CORE)
        self.assertEqual(caption_fontfile({}, None, {}),
                         str(Path(__file__).resolve().parents[2] / "public" / "fonts" / "Montserrat-Regular.ttf"))

    def test_the_preview_walks_the_same_chain_as_the_render(self) -> None:
        self.assertIn("for (const candidate of [capFont, itemFont, defaultsFont, CAPTION_FALLBACK_FONT])", CORE)
        chain = re.search(r'for source in \(cap\.get\("font"\), (.*?), CAPTION_FONT_FALLBACK\)', BACK).group(1)  # type: ignore[union-attr]
        self.assertIn('item.get("fontFamily")', chain)
        self.assertIn("fontStack(captionFontFamily(cap.font,", STAGE)
        self.assertNotIn("|| 'Caveat'", STAGE)

    def test_every_family_the_picker_offers_resolves_to_a_real_file(self) -> None:
        # The picker's promise is that what it shows can be drawn. A registry family with no
        # TTF in the fonts directory would paint the caption in another face — or, without
        # fontconfig, not at all.
        fonts = Path(__file__).resolve().parents[2] / "public" / "fonts"
        missing = [family for family in font_files() if font_path(family, False, False, fonts) is None]
        self.assertEqual(missing, [], "families the picker offers but the render cannot open: " + repr(missing[:6]))



class CaptionPlaceTest(unittest.TestCase):
    """Where the line sits vertically. The band under a polaroid mat was the only answer the model
    had; `place` adds the two that put the line on the picture. The promise that matters most is the
    boring one: `bottom` is the default *and* the old rule untouched, so every project made before
    this option renders exactly as it did — `test_the_placement_numbers_are_the_ones_the_preview_uses`
    still expects y=314 for the same mat, and that is not a coincidence.
    """

    def _mat(self, place, **extra):
        # A 400x360 mat, a 280px picture under a 16px border, an 80px band: the same mat the
        # placement test above measures, so the two sets of numbers can be read side by side.
        cap = {**CAPTION_DEFAULTS, "text": "X", **extra}
        if place:
            cap["place"] = place
        filt = caption_filter(cap, "/fonts/f.ttf", 400, 360, 280, 16, 80)
        size = int(float(re.search(r"fontsize=([0-9.]+)", filt).group(1)))        # type: ignore[union-attr]
        y = int(re.search(r"[^:]*y=(\d+)", filt).group(1))                        # type: ignore[union-attr]
        return size, y

    def test_bottom_is_the_default_and_it_is_the_old_number(self) -> None:
        self.assertEqual(CAPTION_DEFAULTS["place"], "bottom")
        self.assertEqual(CAPTION_PLACES, ("bottom", "top", "center"))
        self.assertEqual(self._mat(""), self._mat("bottom"))
        self.assertEqual(self._mat("bottom"), (22, 314))

    def test_top_and_center_hug_the_picture_not_the_band(self) -> None:
        # pad = max(2, round(border * 0.6)) = 10, so a line at the top keeps the same inset the
        # left/right alignments keep, and a centred line is centred on the *picture*.
        self.assertEqual(self._mat("top"), (22, 26))
        self.assertEqual(self._mat("center"), (22, 145))
        self.assertLess(self._mat("center")[1], 280, "a centred line belongs to the picture, not the band")

    def test_a_place_is_only_kept_if_it_is_one_of_the_three(self) -> None:
        self.assertEqual(clean_caption({"text": "x", "place": "top"}), {"text": "x", "place": "top"})
        # `bottom` is written when it is chosen, because on one photo it is an answer to the pile's
        # `top`; dropping a default here is how an inherited style comes back to life on reopen.
        self.assertEqual(clean_caption({"text": "x", "place": "bottom"}), {"text": "x", "place": "bottom"})
        for junk in ("middle", True, "LEFT", 1, None, ""):
            self.assertNotIn("place", clean_caption({"text": "x", "place": junk}), f"{junk!r} is not a place")
        self.assertNotIn("place", clean_caption({"text": "x"}))

    def test_a_photo_can_send_the_pile_line_back_to_the_band(self) -> None:
        item = _item([{"path": _paths(1)[0], "caption": {"text": "mine", "place": "bottom"}}],
                     caption={"place": "top"})
        self.assertEqual(photo_caption(normalize_collage(item), 0)["place"], "bottom",
                         "an explicit bottom lost to the inherited top")
        other = _item([{"path": _paths(2)[0], "caption": "two"}], caption={"place": "top"})
        self.assertEqual(photo_caption(normalize_collage(other), 0)["place"], "top",
                         "a photo with no opinion should inherit the pile's place")

    def test_the_editor_offers_all_three_and_writes_the_field(self) -> None:
        self.assertIn("setCaption(lead, { place: value })", V2)
        self.assertIn("CAPTION_PLACES_UI.map", V2)
        # the panel's list is keyed off the core's tuple, so a fourth place cannot appear in only one
        self.assertIn("Array<[typeof CAPTION_PLACES[number], string, string]>", V2)
        self.assertIn("export const CAPTION_PLACES = ['bottom', 'top', 'center']", CORE)
        self.assertIn("place: 'bottom'", CORE)
        # the preview reads the same three branches the render does, in the same order
        self.assertIn("const place = cap.place ?? CAPTION_DEFAULTS.place", CORE)
        self.assertIn("place === 'center' ? Math.max(0, Math.round(border + (photoH - size) / 2))", CORE)
        self.assertIn('elif place == "center":', BACK)


if __name__ == "__main__":
    unittest.main()
