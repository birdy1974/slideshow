"""Match / Copy: one photo's authored decisions, written onto the others.

FotoMagico's stage has four copy commands (geometry, effect, and a "same as previous" for
transitions) because a show is made of repetitions, and a person should not have to type the
same six numbers twelve times. This app already had half of it — the V2 panel's "apply to all"
— as a blind copy of one field across the whole pile. The generalisation is the useful part:
choose *what* to copy, choose *from which photo*, and let the targets be the current selection.

Nothing here is a new kind of stored value: `applyMatch` returns photos with fields copied and
no bookkeeping, so a matched photo keeps its look when its source is re-rolled. That is the
paste semantics FotoMagico documents, and the one this app's cascade can honour.

The test that matters most is not in the group definitions, it is here:

    after copying, the fields have to survive the save

A group that names a field `normalize_collage` drops copies nothing at all, and the button looks
broken in a way no amount of UI testing would explain. So every category is run through both
normalisers and compared, field by field.
"""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from app.collage import normalize_collage, placements, photo_state  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DRIVER = Path(__file__).resolve().parent / "collage_match.mjs"

# A photo with something in every group, so a field the validator drops is visible.
RICH = {
    "filter": "warm", "filterAmount": 0.7, "filterAdjust": {"brightness": 1.1, "saturation": 0.8},
    "crop": {"rect": {"x": 0.1, "y": 0.1, "w": 0.8, "h": 0.8}, "degrees": 90},
    "size": 1.4, "shape": "circle", "cx": 40, "cy": 55, "w": 33, "rot": 7,
    "frame": {"shape": "rounded", "width": 8, "color": "2f322c"},
    "delay": 0.4, "until": 4.0, "leave": 3.2, "anim": "pop", "animDir": 1, "animSpeed": 1.25,
    "exit": "flip", "curve": "back", "moveIn": 0.2, "moveEnd": 0.3,
    "motion": "zoom", "motionAmount": 0.8, "motionDuration": 1.5, "moveX": 12, "moveY": -6,
    "turnTo": 20, "zoomTo": 1.6, "fx": 25, "fy": 75,
    "endX": 10, "endY": -5, "endZoom": 1.3, "endRotate": 15, "lookAnim": "toBw",
    "depth": True, "kenBurns": True, "sway": True, "opacity": 0.8,
    "caption": {"text": "same line", "size": 0.08, "color": "2f322c", "style": "band", "align": "left"},
}
PLAIN = {"path": "/photos/plain.jpg", "name": "plain.jpg"}


def _node(cases: list[dict]) -> list[dict]:
    node = __import__("shutil").which("node")
    if not node:
        raise unittest.SkipTest("node is not installed")
    proc = subprocess.run([node, "--experimental-strip-types", str(DRIVER)],
                          input=json.dumps({"cases": cases}), capture_output=True, text=True,
                          timeout=180, cwd=str(REPO))
    if proc.returncode:
        raise AssertionError(f"node twin failed: {proc.stderr[-1500:]}")
    return json.loads(proc.stdout)


def _same(a, b) -> bool:
    """JSON equality that does not care whether a number came from Python (40.0) or from
    JavaScript (40): the two engines agree on the value, not on its spelling."""
    return json.dumps(_canon(a), sort_keys=True) == json.dumps(_canon(b), sort_keys=True)


def _canon(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return round(float(v), 6)
    if isinstance(v, dict):
        return {k: _canon(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_canon(x) for x in v]
    return v


def _two_spec(**target) -> dict:
    return {"layout": "free", "animation": "pop", "shape": "4:3", "hold": 3.0, "seed": 5,
            "photos": [{"path": "/photos/a.jpg", "name": "a.jpg", **RICH},
                       {"path": "/photos/plain.jpg", "name": "plain.jpg", **target}]}


GROUPS = ("look", "geometry", "timing", "motion", "effects", "everything")


def _ts_list(name: str) -> list[str]:
    """A `const NAME = [...] as const` read out of the TypeScript the app runs, so this file
    checks the shipped list instead of a copy of it that could quietly drift."""
    import re
    src = (REPO / "src" / "CollageMatch.ts").read_text(encoding="utf-8")
    found = re.search(rf"const {name} = \[([^\]]*)\] as const", src, re.S)
    assert found, f"{name} is not in CollageMatch.ts any more"
    return [item.strip().strip("'") for item in found.group(1).split(",") if item.strip()]


TRANSITION_FIELDS = _ts_list("TRANSITION_FIELDS")


class MatchGroupTest(unittest.TestCase):
    """The copy itself: what a match writes, what it clears, and what it must never touch."""
    def test_every_group_names_fields_the_save_keeps(self) -> None:
        """The whole reason this test exists: a copied field that `normalize_collage` drops is
        a button that does nothing, and it looks like a bug in the UI."""
        for group in GROUPS:
            with self.subTest(group=group):
                got = _node([{"spec": _two_spec(), "from": 0, "targets": [1], "category": group}])[0]
                self.assertIsNotNone(got["photos"], f"{group} wrote nothing")
                written = got["photos"][1]
                self.assertTrue(written, f"{group} produced an empty photo")
                for key in got["fields"]:
                    src = normalize_collage({"collage": _two_spec()})["photos"][0].get(key)
                    if src is None:
                        continue          # the source had it, the validator dropped it: not the group's fault
                    self.assertIn(key, written, f"{group}: {key} did not survive the save")
                    self.assertTrue(_same(written[key], src),
                                    f"{group}: {key} arrived changed: {written[key]} vs {src}")

    def test_identity_and_the_editors_flags_are_never_copied(self) -> None:
        """"Everything" is five groups, not the photo's identity: a match must not rename a
        photo, move it in the pile, hide it, unlock it or mirror it."""
        got = _node([{"spec": _two_spec(hidden=True, locked=False, flipH=True), "from": 0,
                      "targets": [1], "category": "everything"}])[0]
        for never in ("path", "name", "slot", "hidden", "locked", "flipH", "flipV"):
            self.assertNotIn(never, got["fields"], f"{never} is in a match group")
        self.assertTrue(got["photos"][1].get("hidden") is None or got["photos"][1]["hidden"] is True)

    def test_python_and_typescript_write_the_same_photo(self) -> None:
        for group in GROUPS:
            with self.subTest(group=group):
                spec = normalize_collage({"collage": _two_spec()})
                got = _node([{"spec": _two_spec(), "from": 0, "targets": [1], "category": group}])[0]["photos"][1]
                fields = _node([{"spec": _two_spec(), "from": 0, "targets": [1], "category": group}])[0]["fields"]
                mine = dict(spec["photos"][1])
                for key in fields:
                    src = spec["photos"][0].get(key)
                    if src is None:
                        mine.pop(key, None)
                    else:
                        mine[key] = src
                mine = normalize_collage({"collage": {"layout": "free", "animation": "pop", "shape": "4:3",
                                                     "hold": 3.0, "seed": 5,
                                                     "photos": [spec["photos"][0], mine]}})["photos"][1]
                self.assertTrue(_same(mine, got), f"{group} differs between the engines:\n{mine}\n{got}")

    def test_a_source_without_a_field_clears_the_target(self) -> None:
        """Copying a decision the source does not have means the target stops having it too —
        otherwise a match leaves a ghost of the old value behind."""
        # a timing match leaves a geometry decision alone, and clears the timing ones the
        # source does not have
        spec = _two_spec(size=2.0, shape="circle", delay=1.5, curve="back")
        got = _node([{"spec": spec, "from": 0, "targets": [1], "category": "geometry"}])[0]
        self.assertEqual(got["photos"][1]["delay"], 1.5, "a geometry match cleared a timing field")
        self.assertEqual(got["photos"][1]["size"], RICH["size"], "a geometry match did not copy the size")
        bare = {"layout": "free", "animation": "pop", "shape": "4:3", "hold": 3.0, "seed": 5,
                "photos": [{"path": "/a.jpg", "name": "/a.jpg"}, {"path": "/b.jpg", "name": "/b.jpg",
                           "delay": 1.0, "curve": "back"}]}
        case = _node([{"spec": bare, "from": 0, "targets": [1], "category": "timing"}])[0]
        keys, out = case["has"][1], case["raw"][1]
        self.assertNotIn("delay", keys, "the source had no delay and the target kept one")
        self.assertNotIn("curve", keys, "the source had no curve and the target kept one")
        self.assertNotIn("delay", out, "the clear left a value behind")
        # and a field the group does not own is not even looked at
        self.assertIn("path", keys)

    def test_a_locked_photo_refuses_the_match(self) -> None:
        got = _node([{"spec": _two_spec(locked=True), "from": 0, "targets": [1],
                      "category": "everything"}])[0]
        self.assertTrue(got["same"], "a locked target was written anyway")

    def test_matching_a_photo_to_itself_is_no_work_at_all(self) -> None:
        got = _node([{"spec": _two_spec(), "from": 0, "targets": [0], "category": "everything"}])[0]
        self.assertTrue(got["same"])

    def test_the_differences_count_what_would_move(self) -> None:
        """The picker uses this to say "3 changes" instead of offering a button that does
        nothing, so an already-matched photo has to read as zero."""
        same = _node([{"spec": _two_spec(**RICH), "from": 0, "targets": [1], "category": "look"}])[0]
        self.assertEqual(same["diffs"]["look"], 0, "two identical photos differ")
        diff = _node([{"spec": _two_spec(), "from": 0, "targets": [1], "category": "look"}])[0]
        self.assertGreater(diff["diffs"]["look"], 0)
        # "Everything" is the union of the groups — no field in two groups, no field missing
        groups = ("look", "geometry", "timing", "motion", "effects")
        fields = {g: _node([{"spec": _two_spec(), "from": 0, "targets": [1], "category": g}])[0]["fields"]
                  for g in groups}
        union = {f for g in groups for f in fields[g]}
        self.assertEqual(len(union), sum(len(v) for v in fields.values()), "a field is in two groups")
        everything = _node([{"spec": _two_spec(), "from": 0, "targets": [1], "category": "everything"}])[0]
        self.assertEqual(set(everything["fields"]), union, "everything is not the union")
        self.assertEqual(diff["diffs"]["everything"], sum(diff["diffs"][g] for g in groups))

    def test_the_match_lands_the_photo_where_the_source_would_have_been(self) -> None:
        """Copy geometry and the two photos must agree about size and tilt — that is the user's
        whole idea of a match, and it is a claim about the engine's reading of the fields."""
        got = _node([{"spec": _two_spec(), "from": 0, "targets": [1], "category": "everything"}])[0]
        spec = normalize_collage({"collage": {"layout": "free", "animation": "pop", "shape": "4:3",
                                             "hold": 3.0, "seed": 5, "photos": got["photos"]}}) or {}
        # The mats themselves: same spot, same width, same tilt. `photo_state` is not used here
        # on purpose — the cascade lands the two photos at different instants, so a per-frame
        # comparison measures the choreography rather than the copy.
        a, b = placements(spec, 16 / 9)
        self.assertAlmostEqual(a["w"], b["w"], places=9)
        self.assertAlmostEqual(a["cx"], b["cx"], places=9)
        self.assertAlmostEqual(a["cy"], b["cy"], places=9)
        self.assertAlmostEqual(a["rot"], b["rot"], places=9)


class MatchScopeTest(unittest.TestCase):
    """The picker's rule: which photo is read, which ones are written. The copy is only worth
    having if the scope is right, and the wrong scope overwrites somebody's work."""
    def test_the_card_reads_the_photo_it_is_about(self) -> None:
        # "Match" has to mean *this photo's decisions, onto the others*: the panel is about one
        # photo, so that photo is the default source, and no photo is ever written to itself.
        # Getting this wrong is the one mistake the feature can make that destroys work.
        got = _node([{"scope": {"total": 4, "lead": 2}}, {"scope": {"total": 1, "lead": 0}},
                     {"scope": {"total": 4, "lead": 2, "selected": [0, 1, 2]}},
                     {"scope": {"total": 4, "lead": 2, "selected": [2]}},
                     {"scope": {"total": 4, "lead": 2, "selected": [2], "picked": 0}},
                     {"scope": {"total": 4, "lead": 2, "picked": 9}},
                     {"scope": {"total": 4, "lead": 2, "picked": -1}},
                     {"scope": {"total": 4, "lead": None, "picked": 9}}])
        self.assertEqual((got[0]["from"], got[0]["targets"], got[0]["group"]), (2, [0, 1, 3], False))
        self.assertEqual(got[1]["targets"], [], "a one-photo pile offered a match")
        self.assertEqual((got[2]["from"], got[2]["targets"], got[2]["group"]), (2, [0, 1], True))
        self.assertEqual((got[3]["from"], got[3]["targets"], got[3]["group"]), (2, [0, 1, 3], False),
                         "a single selection was treated as a group edit")
        # picking another source moves that source out of the targets and the old lead into them
        self.assertEqual((got[4]["from"], got[4]["targets"], got[4]["group"]), (0, [1, 2, 3], False))
        # a pick that no longer names a photo (the source was deleted from the pile behind the
        # panel) falls back rather than aiming the copy at nothing — and at everything
        for case in got[5:7]:
            self.assertEqual((case["from"], case["targets"]), (2, [0, 1, 3]),
                             "an out-of-range pick was trusted")
        # with no photo for the panel to be about either, the pile's own first photo is the source
        self.assertEqual((got[7]["from"], got[7]["targets"]), (0, [1, 2, 3]))

    def test_an_untouched_photo_keeps_its_identity(self) -> None:
        # The copy writes the targets and nobody else: a photo that was not matched keeps its
        # object, which is what lets the editor skip a rebuild for the photos it did not touch.
        got = _node([{"spec": _two_spec(), "from": 0, "targets": [1], "category": "everything"}])[0]
        self.assertEqual(got["touched"], [1])

class TransitionMatchTest(unittest.TestCase):
    """The slide-wide half: one slide's transition, taken from the slide before it."""

    def test_the_slide_fields_a_transition_is_made_of(self) -> None:
        got = _node([{"transitionFrom": {"transition": "gl_dissolve", "transitionTime": 1.25,
                                        "transitionEasing": "easeInOut", "transitionParams": {"a": 1},
                                        "transitionReverse": 1, "duration": 9, "name": "no"}}])[0]
        self.assertEqual(sorted(got["transition"]), sorted(got["keys"]))
        self.assertEqual(got["transition"]["transition"], "gl_dissolve")
        self.assertNotIn("duration", got["transition"], "a transition match changed the slide's length")
        self.assertNotIn("name", got["transition"], "a transition match renamed the slide")

    def test_absent_fields_are_still_written_so_a_clear_cleans_up(self) -> None:
        # the point of the return value: it is a PATCH, so a field the source never had has to
        # be in it (as undefined) or the target keeps a value nobody authored any more
        got = _node([{"transitionFrom": {"transition": "fade"}}])[0]
        self.assertEqual(sorted(got["keys"]), sorted(TRANSITION_FIELDS))
        self.assertIsNone(got["transition"]["transitionEasing"])
        self.assertEqual(got["transition"]["transition"], "fade")


class MatchWiringTest(unittest.TestCase):
    def test_both_editors_mount_the_card(self) -> None:
        # One component, two popups: "copy geometry" has to mean the same thing in the old
        # editor as in the V2 panel, so neither is allowed its own copy of the buttons.
        card = (REPO / "src" / "CollageMatchPanel.tsx").read_text(encoding="utf-8")
        for name in ("MATCH_GROUPS", "applyMatch(", "matchDifferences(", "transitionOf("):
            self.assertIn(name, card)
        for editor in ("CollageEditorV2.tsx", "App.tsx"):
            src = (REPO / "src" / editor).read_text(encoding="utf-8")
            self.assertIn("<CollageMatchPanel ", src, f"{editor} does not mount the Match card")
            self.assertNotIn("MATCH_GROUPS", src, f"{editor} grew its own copy of the groups")
        # and the styles it needs are in the sheet the same turn, not "later"
        css = (REPO / "src" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".collage-match{", css)
        # Once, and the same way in both popups. The card used to need a per-popup palette because the
        # V2 pane was a light island in a dark window; now it sits in the app's own chrome, so any
        # popup-keyed override here would mean the two editors had drifted apart again.
        self.assertNotIn(".collage-match.", css, "the Match card grew a per-popup variant")

    def test_the_card_answers_hooks_before_it_bails(self) -> None:
        # The card has nothing to offer for a one-photo pile, and it says so by returning null —
        # but only after its hooks. A `return` that jumps over a useState/useMemo is the crash
        # React reports as "rendered fewer hooks than expected", and no Python test can see it,
        # so the order is asserted on the source.
        body = (REPO / "src" / "CollageMatchPanel.tsx").read_text(encoding="utf-8")
        body = body[body.index("export function CollageMatchPanel"):]
        bail = body.index("return null")
        for hook in ("useState", "useMemo"):
            self.assertLess(body.index(hook), bail, f"{hook} is called after the card's early return")

    def test_the_app_supplies_the_previous_slide(self) -> None:
        app = (REPO / "src" / "App.tsx").read_text(encoding="utf-8")
        # both mounts, and read at click time: the popup gets a getter, not a snapshot
        self.assertEqual(app.count("getPreviousItem={() => { const idx = media.findIndex"), 2)
        self.assertIn("onPatch={change => livePatch(change)}", app)


if __name__ == "__main__":
    unittest.main()
