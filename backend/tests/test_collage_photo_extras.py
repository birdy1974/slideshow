"""The per-photo extras, in the render's own words: `opacity`, `flipH`/`flipV`, `hidden`.

Four fields a photo can carry that the shipped editor never offered. Each one has to reach
the MP4 through a filter that actually exists, because the alternative — a slider the
preview honours and the render ignores — is the class of bug this file was written to catch.
The graph text is the fact to assert: a filter nothing evaluates is not a feature.

`hidden` is the sharpest of the four. It is not a look, it is a decision about the slide: a
photo nobody can see must not hold the frame open, must not be composited, and must not
move when its neighbours are edited as a group.
"""
from __future__ import annotations

import unittest

from app.collage import (OPACITY_MAX, OPACITY_MIN, base_duration, collage_duration, collage_graph,
                         entrance_length, exit_start, normalize_collage, photo_hidden, photo_locked,
                         photo_mirror, photo_opacity, photo_window, placements)

W, H, FPS = 640, 360, 25


def _item(photos: list[dict], **extra) -> dict:
    spec = {
        "layout": "grid", "animation": "drop", "exit": "sweep", "shape": "4:3",
        "seed": 1, "hold": 1.5, "frame": {"shape": "none", "shadow": False}, "photos": photos,
    }
    spec.update(extra)
    return {"collage": spec}


def _graph(item: dict) -> tuple[str, dict]:
    spec = normalize_collage(item)
    assert spec is not None
    lines, _last = collage_graph(item, W, H, FPS, collage_duration(spec), 0, 1, "cb")
    return "".join(lines), spec


class OpacityTest(unittest.TestCase):
    def test_a_dim_photo_carries_its_alpha_multiplier(self) -> None:
        graph, _spec = _graph(_item([{"path": "/a.jpg", "opacity": 0.45}, {"path": "/b.jpg"}]))
        self.assertIn("format=rgba,colorchannelmixer=aa=0.45", graph,
                      "the render never dims the photo the person slid, or it dims the colour "
                      "instead of the alpha")
        self.assertEqual(graph.count("colorchannelmixer=aa=0.45"), 1,
                         "one multiplier per photo, not one per filter branch")

    def test_a_dim_photo_with_a_shadow_dims_its_shadow_too(self) -> None:
        """The other branch of the sprite chain: with a frame shadow the photo is split into
        a picture and a silhouette, so the multiplier belongs *before* the split — a solid
        shadow under a half-visible photo is a shadow nobody photographed."""
        item = _item([{"path": "/a.jpg", "opacity": 0.45, "flipV": True}],
                     frame={"shape": "rounded", "radius": 20, "shadow": True, "width": 6})
        graph, _ = _graph(item)
        self.assertIn("vflip", graph, "the mirror has to reach this branch as well")
        self.assertIn("colorchannelmixer=aa=0.45", graph, "the shadow branch lost the multiplier")
        head = graph[:graph.index(",split=")] if ",split=" in graph else graph
        self.assertIn("colorchannelmixer=aa=0.45", head,
                      "the multiplier landed after the split, so the shadow stayed solid")

    def test_an_opaque_photo_writes_no_filter_at_all(self) -> None:
        """A default is not a setting: an untouched slide must produce the same graph it did
        before this field existed, byte for byte."""
        plain, _ = _graph(_item([{"path": "/a.jpg", "opacity": 1.0}, {"path": "/b.jpg", "opacity": "junk"}]))
        self.assertNotIn("colorchannelmixer", plain,  # shadow is off here, so nothing needs an alpha filter
                         "an opaque photo grew an alpha filter it does not need")

    def test_the_number_is_clamped_and_junk_is_opaque(self) -> None:
        spec = normalize_collage(_item([
            {"path": "/a.jpg", "opacity": 0},        # a photo cannot be slid to nothing: that is `hidden`
            {"path": "/b.jpg", "opacity": 7},        # and it cannot be slid past solid
            {"path": "/c.jpg", "opacity": "0.5s"},   # junk is not a percentage
            {"path": "/d.jpg", "opacity": True},     # nor is a checkbox
            {"path": "/e.jpg", "opacity": None},
        ]))
        assert spec is not None
        self.assertEqual([photo_opacity(spec, i) for i in range(5)],
                         [OPACITY_MIN, OPACITY_MAX, 1.0, 1.0, 1.0])
        self.assertEqual(spec["photos"][0]["opacity"], OPACITY_MIN)
        for key in ("opacity",):
            self.assertNotIn(key, spec["photos"][1], "a solid photo stores nothing")
            self.assertNotIn(key, spec["photos"][2], "a junk photo stores nothing")
            self.assertNotIn(key, spec["photos"][3], "a boolean is not a percentage")
            self.assertNotIn(key, spec["photos"][4])

    def test_the_preview_dims_the_same_amount(self) -> None:
        """One number, both engines: the state's alpha at rest is the multiplier."""
        item = _item([{"path": "/a.jpg", "opacity": 0.45, "anim": "none"}, {"path": "/b.jpg", "anim": "none"}])
        spec = normalize_collage(item)
        assert spec is not None
        # 'none' means on screen from frame one with alpha 1, so the extra is the whole answer
        from app.collage import photo_state
        self.assertAlmostEqual(photo_state(spec, 0, 1.0)["alpha"], 0.45, places=6)
        self.assertAlmostEqual(photo_state(spec, 1, 1.0)["alpha"], 1.0, places=6)


class MirrorTest(unittest.TestCase):
    def test_the_picture_flips_and_the_mat_does_not(self) -> None:
        graph, _ = _graph(_item([{"path": "/a.jpg", "flipH": True}, {"path": "/b.jpg", "flipV": True},
                                {"path": "/c.jpg", "flipH": True, "flipV": True}]))
        self.assertIn("hflip", graph)
        self.assertIn("vflip", graph)
        self.assertIn("hflip,vflip", graph, "a photo asked for both gets both")
        # the mirror sits before the scale, so the frame, the pad and the shape mask are
        # built around the flipped picture rather than flipped with it
        self.assertLess(graph.index("hflip"), graph.index("scale="), "the mirror came after the mat was built")

    def test_a_mirror_is_a_negated_transform_in_the_preview(self) -> None:
        from app.collage import photo_state
        spec = normalize_collage(_item([
            {"path": "/a.jpg", "anim": "none", "flipH": True},
            {"path": "/b.jpg", "anim": "none", "flipV": True},
            {"path": "/c.jpg", "anim": "none"},
        ]))
        assert spec is not None
        flat = photo_state(spec, 2, 1.0)
        self.assertAlmostEqual(photo_state(spec, 0, 1.0)["scaleX"], -flat["scaleX"], places=6,
                              msg="a flop is scaleX negated")
        v = photo_state(spec, 1, 1.0)
        self.assertAlmostEqual(v["scaleX"], -flat["scaleX"], places=6)
        self.assertAlmostEqual(v["rot"], flat["rot"] + 180.0, places=6,
                              msg="rotate(180)·scaleX(-1) is exactly scaleY(-1)")
        self.assertEqual(photo_mirror(spec, 2), (False, False))

    def test_only_true_mirrors_are_stored(self) -> None:
        spec = normalize_collage(_item([{"path": "/a.jpg", "flipH": "yes", "flipV": 1},
                                       {"path": "/b.jpg", "flipH": False}]))
        assert spec is not None
        self.assertNotIn("flipH", spec["photos"][0], "a truthy string is not the checkbox")
        self.assertNotIn("flipV", spec["photos"][0])
        self.assertNotIn("flipH", spec["photos"][1], "off is the default and stores nothing")


class HiddenTest(unittest.TestCase):
    def test_a_switched_off_photo_is_never_composited(self) -> None:
        graph, _ = _graph(_item([{"path": "/a.jpg", "hidden": True, "anim": "none"},
                                {"path": "/b.jpg", "anim": "none"}]))
        hidden_overlays = [line for line in graph.split(";") if "lv0_" in line and "overlay=" in line]
        self.assertTrue(hidden_overlays, "the hidden photo emitted no overlay to check")
        for line in hidden_overlays:
            self.assertIn("enable='lt(t,0)'", line, f"a hidden photo is still being shown: {line[:160]}")
        shown = [line for line in graph.split(";") if "lv1_" in line and "overlay=" in line]
        self.assertTrue(shown and all("lt(t,0)" not in line for line in shown),
                        "the visible photo must not be refused by its neighbour")

    def test_a_hidden_photo_does_not_hold_the_slide_open(self) -> None:
        photos = [{"path": "/a.jpg", "delay": 0.4}, {"path": "/b.jpg", "delay": 0.4, "hidden": True}]
        spec = normalize_collage(_item(photos, exit="none"))
        assert spec is not None
        shown = normalize_collage(_item([{"path": "/a.jpg", "delay": 0.4},
                                        {"path": "/b.jpg", "delay": 0.4}], exit="none"))
        assert shown is not None
        self.assertAlmostEqual(collage_duration(spec), round(photo_window(spec, 0)["gone"], 2), places=6,
                               msg="with the second photo off, the slide ends when the first one does")
        self.assertLess(collage_duration(spec), collage_duration(shown),
                        "…and it is shorter than the pile that shows both")
        self.assertEqual(photo_hidden(spec, 0), False)
        self.assertEqual(photo_hidden(spec, 1), True)

    def test_the_slot_and_the_order_survive(self) -> None:
        """Hide is not delete: the layout keeps the gap, so un-hiding puts the photo back
        where it was rather than shuffling every neighbour."""
        base = normalize_collage(_item([{"path": f"/{c}.jpg"} for c in "abcd"]))
        hidden = normalize_collage(_item([{"path": f"/{c}.jpg", "hidden": k == 1} for k, c in enumerate("abcd")]))
        assert base is not None and hidden is not None
        a = placements(base, W / H)
        b = placements(hidden, W / H)
        self.assertEqual(len(a), len(b), "a hidden photo left the layout")
        for i in (0, 2, 3):
            self.assertAlmostEqual(a[i]["cx"], b[i]["cx"], places=6)
            self.assertAlmostEqual(a[i]["cy"], b[i]["cy"], places=6)
        self.assertAlmostEqual(entrance_length(hidden, 1), entrance_length(base, 1), places=6)
        self.assertAlmostEqual(exit_start(hidden, 1, 0.0), exit_start(base, 1, 0.0), places=6,
                              msg="its timing is still its own, so un-hiding needs no retime")

    def test_every_photo_off_is_a_slide_of_background(self) -> None:
        spec = normalize_collage(_item([{"path": "/a.jpg", "hidden": True}, {"path": "/b.jpg", "hidden": True}],
                                      hold=2.0, exit="sweep"))
        assert spec is not None
        from app.collage import last_photo_gone
        self.assertEqual(last_photo_gone(spec), 0.0)
        self.assertGreaterEqual(collage_duration(spec), 0.0)
        self.assertEqual(base_duration(spec), 2.0, "only the hold is left to show")
        graph, _ = _graph({"collage": spec})
        self.assertNotIn("colorchannelmixer=aa=0.45", graph)

    def test_locked_is_editor_state_the_render_ignores(self) -> None:
        """The lock has to survive a save and must not change a pixel."""
        plain = _item([{"path": "/a.jpg"}])
        locked = _item([{"path": "/a.jpg", "locked": True, "hidden": False}])
        spec = normalize_collage(locked)
        assert spec is not None
        self.assertTrue(photo_locked(spec, 0))
        self.assertEqual(_graph(plain)[0], _graph(locked)[0],
                         "a lock changed the graph; it is a handle on the editor, not a look")


if __name__ == "__main__":
    unittest.main()
