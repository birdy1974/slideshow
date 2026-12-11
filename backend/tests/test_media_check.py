"""A8 — the pre-flight: does the open project still have its files, and where did a moved one go?

Today a renamed folder or an unmounted volume is discovered *after* the person presses Render, as
a 422 from a job that had already queued. `media_report` asks the same question before that, and it
has to ask it the same way: every reference is resolved through `source_path`, the very function the
renderer opens, so a green light here cannot disagree with the render it predicts.

The other half is the relink. A moved file's new location is not guessed from its name alone — that
would offer a cousin and call it a find — but from **name + size + mtime**, FotoMagico's rule, the
evidence that a remounted volume still holds *the same file*. Which needs the project to remember
the size and time it saw when the photo was picked (`bytes` / `modified` on the item), so the tests
pin both behaviours: what a project that remembers can be told, and what one that does not can only
be offered as a list of namesakes.

The search is a single bounded walk shared by all missing names, started only when something is
actually missing: the healthy case must not touch a NAS volume at all.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from app.config import Settings
from app.diagnostics import MTIME_SLACK, WALK_BUDGET, media_report, project_references

REAL_FFMPEG = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")


def _make_settings(base: Path) -> Settings:
    for name in ("config", "photos", "videos", "music", "output"):
        (base / name).mkdir(parents=True, exist_ok=True)
    return Settings(base / "config", base / "photos", base / "videos", base / "music", base / "output",
                    ffprobe_bin="/bin/false", ffmpeg_bin="/bin/false")


def _file(path: Path, body: bytes = b"jpeg-bytes-not-really", mtime: float = 1_700_000_000.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    os.utime(path, (mtime, mtime))
    return path


def _photo(path: str, name: str = "", **kw) -> dict:
    item = {"id": 1, "name": name or Path(path).name, "path": path, "src": path, "type": "image",
            "duration": 4, "effect": "None", "transition": "Fade", "transitionTime": 1}
    item.update({"name": name or Path(path).name, **kw})
    return item


def _project(*items: dict, tracks: list[dict] | None = None) -> dict:
    return {"media": list(items), "soundtrack": {"tracks": tracks or []}}


class ReferenceWalkTest(unittest.TestCase):
    """What a project names, in render order — the same set the renderer will reach for."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.settings = _make_settings(Path(self.temp.name))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_photos_movies_and_tracks_are_all_named(self) -> None:
        refs = project_references(_project(
            _photo("/photos/A/one.jpg"),
            {**_photo("/videos/B/two.mp4"), "type": "video"},
            tracks=[{"path": "/music/three.mp3", "name": "three.mp3"}]))
        self.assertEqual([r["path"] for r in refs], ["/photos/A/one.jpg", "/videos/B/two.mp4", "/music/three.mp3"])
        self.assertEqual([r["kind"] for r in refs], ["photo", "movie", "music"])
        self.assertEqual([r["slide"] for r in refs], [1, 2, None], "the soundtrack is not a slide")

    def test_the_bare_collage_shape_counts_too(self) -> None:
        # a documented older shape: a `type: 'collage'` item carrying its photos at the top level.
        # The renderer accepts both, so a pre-flight that only reads the nested one is blind here
        bare = {"id": 8, "name": "Collage", "path": "Generated frame", "src": "", "type": "collage", "duration": 4,
                "photos": [{"path": "/photos/X/a.jpg", "name": "a.jpg"}], "layout": "stack", "animation": "drop",
                "shape": "4:3", "backgroundImage": "/photos/X/bg.jpg"}
        refs = project_references(_project(bare))
        self.assertEqual([r["path"] for r in refs], ["/photos/X/a.jpg", "/photos/X/bg.jpg"])
        self.assertEqual([r["kind"] for r in refs], ["collage photo", "background picture"])

    def test_a_collage_contributes_its_photos_and_its_background(self) -> None:
        collage = {"id": 9, "name": "Collage", "path": "Generated frame", "src": "", "type": "title",
                   "duration": 4, "effect": "None", "transition": "Fade", "transitionTime": 1,
                   "collage": {"photos": [{"path": "/photos/X/a.jpg", "name": "a.jpg"},
                                          {"path": "/photos/X/b.jpg", "name": "b.jpg"}],
                               "backgroundImage": "/photos/X/bg.jpg"}}
        refs = project_references(_project(collage))
        self.assertEqual([r["path"] for r in refs], ["/photos/X/a.jpg", "/photos/X/b.jpg", "/photos/X/bg.jpg"])
        self.assertEqual([r["kind"] for r in refs][:2], ["collage photo", "collage photo"])
        self.assertEqual([r["photo"] for r in refs], ["a.jpg", "b.jpg", "background"])

    def test_a_text_frame_names_nothing(self) -> None:
        refs = project_references(_project({"id": 3, "name": "Title", "path": "Generated frame", "type": "title",
                                            "src": "", "duration": 4, "text": "hello"}))
        self.assertEqual(refs, [], "a frame with no file was reported as one that could be missing")

    def test_the_project_can_remember_what_it_saw(self) -> None:
        # FotoMagico's rule needs the size and time, and a project only has them if the pick kept
        # them: the listing the person chose from knows both
        refs = project_references(_project(_photo("/photos/A/one.jpg", bytes=4242, modified=1234.5)))
        self.assertEqual((refs[0]["bytes"], refs[0]["modified"]), (4242.0, 1234.5))
        bare = project_references(_project(_photo("/photos/A/one.jpg")))
        self.assertEqual((bare[0]["bytes"], bare[0]["modified"]), (None, None))


class MediaReportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.settings = _make_settings(self.base)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_a_whole_project_that_is_there_is_not_searched(self) -> None:
        _file(self.base / "photos" / "A" / "one.jpg")
        _file(self.base / "music" / "three.mp3", mtime=1_600_000_000.0)
        report = media_report(self.settings, _project(_photo("/photos/A/one.jpg"),
                                                      tracks=[{"path": "/music/three.mp3", "name": "three.mp3"}]))
        self.assertEqual((report["checked"], report["missing"]), (2, 0))
        self.assertTrue(all(e["ok"] for e in report["entries"]))
        self.assertEqual(report["searched"], 0, "a healthy project walked the volumes")
        self.assertEqual(report["entries"][0]["path"], "/photos/A/one.jpg")

    def test_a_moved_volume_is_found_and_called_the_same_file(self) -> None:
        gone = _file(self.base / "photos" / "Holiday" / "beach.jpg", b"1234567890", mtime=1_700_000_000.0)
        moved = _file(self.base / "photos" / "Archive" / "2024" / "beach.jpg", b"1234567890",
                      mtime=1_700_000_000.0 + 0.5)
        gone.unlink()
        project = _project(_photo("/photos/Holiday/beach.jpg", bytes=10, modified=1_700_000_000.0))
        report = media_report(self.settings, project)
        self.assertEqual(report["missing"], 1)
        entry = report["entries"][0]
        self.assertFalse(entry["ok"])
        self.assertEqual([c["path"] for c in entry["candidates"]], ["/photos/Archive/2024/beach.jpg"])
        self.assertTrue(entry["candidates"][0]["same"],
                        f"the identical file was not offered as itself: {entry['candidates']}")
        self.assertEqual(report["recoverable"], 1)
        self.assertTrue(moved.is_file())

    def test_a_namesake_is_offered_but_not_called_the_same_file(self) -> None:
        _file(self.base / "photos" / "Elsewhere" / "beach.jpg", b"different-and-longer", mtime=1_500_000_000.0)
        _file(self.base / "videos" / "beach.jpg", b"1234567890", mtime=1_700_000_000.0)
        project = _project(_photo("/photos/Holiday/beach.jpg", bytes=10, modified=1_700_000_000.0))
        report = media_report(self.settings, project)
        candidates = report["entries"][0]["candidates"]
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["path"], "/videos/beach.jpg",
                         f"the lookalike beat the same file: {[c['path'] for c in candidates]}")
        self.assertTrue(candidates[0]["same"])
        self.assertFalse(candidates[1]["same"])

    def test_without_a_remembered_size_nothing_can_be_promised(self) -> None:
        # an old project remembers only the name, so the popup may list namesakes but must not
        # claim any of them is the file — the dates are shown instead of asserted
        _file(self.base / "photos" / "Elsewhere" / "beach.jpg", b"whatever", mtime=1_500_000_000.0)
        report = media_report(self.settings, _project(_photo("/photos/Holiday/beach.jpg")))
        candidates = report["entries"][0]["candidates"]
        self.assertEqual(len(candidates), 1)
        self.assertFalse(candidates[0]["same"])
        self.assertIn("size", candidates[0])
        self.assertIn("modified", candidates[0])

    def test_the_slack_is_two_seconds_named_as_a_number(self) -> None:
        # asserted as a literal, not derived from the constant: a test that reads MTIME_SLACK back
        # passes no matter what value the module sets, which is the whole thing it has to hold
        self.assertEqual(MTIME_SLACK, 2.0)
        _file(self.base / "photos" / "a.jpg", b"same", mtime=1_700_000_000.0)
        for drift, same in ((1.0, True), (30.0, False)):
            _file(self.base / "photos" / "Holiday" / "a.jpg", b"same", mtime=1_700_000_000.0).unlink()
            report = media_report(self.settings, _project(_photo("/photos/Holiday/a.jpg", bytes=4,
                                                                modified=1_700_000_000.0 + drift)))
            self.assertEqual(report["entries"][0]["candidates"][0]["same"], same,
                             f"a {drift}s drift was judged the other way")

    def test_the_right_size_and_the_wrong_time_is_not_the_file(self) -> None:
        # the identity claim is a conjunction, so each half is broken on its own: this namesake is
        # the exact number of bytes the project remembered, from a month earlier
        _file(self.base / "photos" / "Old" / "beach.jpg", b"1234567890", mtime=1_500_000_000.0)
        report = media_report(self.settings, _project(_photo("/photos/Holiday/beach.jpg", bytes=10,
                                                             modified=1_700_000_000.0)))
        self.assertFalse(report["entries"][0]["candidates"][0]["same"],
                         "a file from another month was promised as the photo the show was built from")

    def test_the_right_time_and_the_wrong_size_is_not_the_file(self) -> None:
        # and its twin: the same timestamp, a different file. A crop, a re-export, a rotated JPEG
        _file(self.base / "photos" / "New" / "beach.jpg", b"12345678901234", mtime=1_700_000_000.0)
        report = media_report(self.settings, _project(_photo("/photos/Holiday/beach.jpg", bytes=10,
                                                             modified=1_700_000_000.0)))
        self.assertFalse(report["entries"][0]["candidates"][0]["same"],
                         "a different number of bytes was promised as the same file")

    def test_the_byte_count_has_to_match_as_well_as_the_date(self) -> None:
        # the half of the identity rule the timestamps cannot carry: a re-export, a crop, a JPEG
        # quality change all keep a mtime and change the length. Only the size says *not that file*
        _file(self.base / "photos" / "Archive" / "beach.jpg", b"12345678901234", mtime=1_700_000_000.0)
        report = media_report(self.settings, _project(_photo("/photos/Holiday/beach.jpg", bytes=10,
                                                             modified=1_700_000_000.0)))
        c = report["entries"][0]["candidates"]
        self.assertEqual([x["path"] for x in c], ["/photos/Archive/beach.jpg"])
        self.assertFalse(c[0]["same"], "a different byte count was promised as the same file")
        # and the matching half, so the test above cannot pass because nothing is ever `same`
        _file(self.base / "photos" / "Real" / "beach.jpg", b"1234567890", mtime=1_700_000_000.0)
        both = media_report(self.settings, _project(_photo("/photos/Holiday/beach.jpg", bytes=10,
                                                           modified=1_700_000_000.0)))
        self.assertEqual(both["entries"][0]["candidates"][0]["path"], "/photos/Real/beach.jpg",
                         "the file that matched on both counts lost to one that matched on neither")
        self.assertTrue(both["entries"][0]["candidates"][0]["same"])

    def test_the_shared_tail_is_worth_something(self) -> None:
        # the usual accident: the same tree, one level deeper — the tail of the path is the evidence.
        # The lookalike is filed under A on purpose: size and date are equal, so without the tail
        # this test would still pass by alphabetical luck and prove nothing
        _file(self.base / "photos" / "Zipped" / "Holiday" / "a.jpg", b"x", mtime=1_700_000_000.0)
        _file(self.base / "photos" / "Aloft" / "a.jpg", b"x", mtime=1_700_000_000.0)
        report = media_report(self.settings, _project(_photo("/photos/Holiday/a.jpg")))
        self.assertEqual(report["entries"][0]["candidates"][0]["path"], "/photos/Zipped/Holiday/a.jpg")

    def test_two_shared_folders_is_as_much_evidence_as_twenty(self) -> None:
        # The tail is capped, and the cap has to be observable. Both files below kept `EU/Holiday`
        # and both are the size and date the project remembers; one is also under a `2024` folder.
        # Uncapped, the deeper tree wins the ranking — but a library re-organised by year is no more
        # the same file than one re-organised by continent, so past two shared names they are equal
        # evidence and the order falls to the tie-break, not the depth.
        _file(self.base / "photos" / "A" / "EU" / "Holiday" / "a.jpg", b"x", mtime=1_700_000_000.0)
        _file(self.base / "photos" / "copy" / "2024" / "EU" / "Holiday" / "a.jpg", b"x", mtime=1_700_000_000.0)
        report = media_report(self.settings, _project(_photo("/photos/2024/EU/Holiday/a.jpg", bytes=1,
                                                             modified=1_700_000_000.0)))
        self.assertEqual([c["path"] for c in report["entries"][0]["candidates"]][0],
                         "/photos/A/EU/Holiday/a.jpg",
                         "three shared folder names out-ranked two, which is depth, not evidence")

    def test_an_empty_file_is_missing_even_though_it_exists(self) -> None:
        # a half-hydrated NAS placeholder is a black frame in the finished film, which the person
        # would rather hear about before the render than after it
        _file(self.base / "photos" / "holiday.jpg", b"")
        report = media_report(self.settings, _project(_photo("/photos/holiday.jpg")))
        self.assertEqual(report["missing"], 1)
        self.assertIn("empty", report["entries"][0]["reason"])
        self.assertEqual(report["entries"][0]["candidates"], [], "nothing was lost, so nothing to relink")

    def test_a_path_outside_the_mounts_is_an_entry_not_a_crash(self) -> None:
        report = media_report(self.settings, _project(_photo("../../etc/passwd")))
        self.assertEqual(report["missing"], 1)
        self.assertFalse(report["entries"][0]["ok"])
        self.assertEqual(report["entries"][0]["candidates"], [])

    def test_an_unmounted_volume_is_said_loudly(self) -> None:
        # one moved volume is not ten missing photos: the answer is "plug it back in", and the popup
        # has to be able to tell the two stories apart
        settings = replace(self.settings, videos_dir=self.base / "gone")
        report = media_report(settings, _project({**_photo("/videos/holiday.mp4"), "type": "video"}))
        self.assertFalse(report["mounts"]["videos"]["mounted"])
        self.assertTrue(report["mounts"]["photos"]["mounted"])
        self.assertEqual(report["missing"], 1)

    def test_the_walk_is_bounded_and_says_so(self) -> None:
        for i in range(40):
            _file(self.base / "photos" / f"d{i:02d}" / "keep.txt", b"x")
        _file(self.base / "photos" / "z99" / "lost.jpg", b"x")
        report = media_report(self.settings, _project(_photo("/photos/lost.jpg")), budget=20)
        self.assertTrue(report["truncated"], "the walk pretended it had finished")
        self.assertEqual(report["entries"][0]["candidates"], [])
        # the count is the same number that stopped it, so the popup can say what it looked at
        self.assertEqual(report["searched"], 20)
        full = media_report(self.settings, _project(_photo("/photos/lost.jpg")), budget=WALK_BUDGET)
        self.assertFalse(full["truncated"])
        self.assertGreater(full["searched"], 20, "the whole search read no more than the bounded one")
        self.assertLess(full["searched"], WALK_BUDGET)
        self.assertEqual([c["path"] for c in full["entries"][0]["candidates"]], ["/photos/z99/lost.jpg"])

    def test_a_relink_that_is_accepted_makes_the_report_clean(self) -> None:
        # the round trip the popup performs: choose the candidate, write it into the item, and the
        # same question now answers "fine"
        _file(self.base / "photos" / "Archive" / "beach.jpg", b"12345", mtime=1_700_000_000.0)
        project = _project(_photo("/photos/Holiday/beach.jpg", bytes=5, modified=1_700_000_000.0))
        first = media_report(self.settings, project)
        self.assertEqual(first["missing"], 1)
        chosen = first["entries"][0]["candidates"][0]["path"]
        project["media"][0]["path"] = chosen
        project["media"][0]["src"] = chosen
        second = media_report(self.settings, project)
        self.assertEqual((second["checked"], second["missing"]), (1, 0))
        self.assertEqual(second["searched"], 0)

    def test_a_text_frame_with_a_picture_behind_it_is_not_skippped(self) -> None:
        # renderer.py opens `frameBackgroundImage` for a title slide exactly like any other file, so
        # a project whose text sits on a deleted photo has to say so before the render, not after
        refs = project_references(_project({
            "id": 4, "name": "Title", "path": "Generated frame", "type": "title", "src": "", "duration": 4,
            "text": "hello", "frameBackgroundImage": "/photos/Backdrop/sky.jpg", "bytes": 99, "modified": 12.0}))
        self.assertEqual([r["path"] for r in refs], ["/photos/Backdrop/sky.jpg"])
        self.assertEqual([r["kind"] for r in refs], ["background picture"])
        # the item's own `bytes` describes its picture file, not the backdrop behind a text frame,
        # so it must not be borrowed: this reference is matched by name and folder tail alone
        self.assertEqual((refs[0]["bytes"], refs[0]["modified"]), (None, None))
        bare = _project({"id": 4, "name": "Title", "path": "Generated frame", "type": "title", "src": "",
                         "duration": 4, "text": "hello"})
        self.assertEqual(project_references(bare), [], "a frame with no picture was still walked")

    def test_a_collage_keeping_both_pictures_names_both(self) -> None:
        item = {"id": 9, "name": "Collage", "path": "Generated frame", "src": "", "type": "title", "duration": 4,
                "frameBackgroundImage": "/photos/X/frame.jpg",
                "collage": {"photos": [{"path": "/photos/X/a.jpg", "name": "a.jpg"}],
                            "backgroundImage": "/photos/X/bg.jpg"}}
        refs = project_references(_project(item))
        self.assertEqual([r["path"] for r in refs], ["/photos/X/a.jpg", "/photos/X/bg.jpg", "/photos/X/frame.jpg"])
        self.assertEqual([r["photo"] for r in refs], ["a.jpg", "background", "frame background"])

    def test_the_report_agrees_with_the_renderer_about_the_same_path(self) -> None:
        # the pre-flight is only worth having if its verdict is the render's verdict: both go through
        # `source_path`, so a project this calls complete must be one the render can open
        from app.media import source_path

        _file(self.base / "photos" / "a.jpg")
        _file(self.base / "photos" / "b.jpg", b"")
        project = _project(_photo("/photos/a.jpg"), _photo("/photos/b.jpg"), _photo("/photos/nowhere.jpg"))
        report = media_report(self.settings, project)
        verdicts = [e["ok"] for e in report["entries"]]
        self.assertEqual(verdicts, [True, False, False])
        for entry, ok in zip(report["entries"], verdicts):
            resolved = source_path(self.settings, {"path": entry["path"], "name": Path(entry["path"]).name})
            self.assertEqual(resolved.is_file(), ok or entry["reason"].startswith("the file is empty"),
                             f"{entry['path']}: the check and the renderer disagree")

    def test_a_hidden_folder_is_not_a_finding(self) -> None:
        _file(self.base / "photos" / ".Spotlight-V100" / "beach.jpg", b"x")
        report = media_report(self.settings, _project(_photo("/photos/beach.jpg")))
        self.assertEqual(report["entries"][0]["candidates"], [])


def _ffmpeg_binary() -> str | None:
    """A real FFmpeg that can both write and read a clip (the stub in `test_diagnostics` cannot)."""
    binary = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")
    if not binary:
        return None
    try:
        out = subprocess.run([binary, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30).stdout
    except Exception:  # noqa: BLE001
        return None
    have = {line.split()[1] for line in out.splitlines() if len(line.split()) > 2}
    return binary if {"color", "scale"} <= have else None


FFMPEG = _ffmpeg_binary()


@unittest.skipUnless(FFMPEG, "needs a working FFmpeg to write and read a clip")
class RelinkIsRenderableTest(unittest.TestCase):
    """The promise of the whole feature, in one line: the path the check offers is the file.

    Everything else here asserts bookkeeping. This burns a real clip, hides it behind a moved
    folder, and asks whether decoding the *candidate* yields the same red frames the show was
    built out of — which is the only assertion that would notice a relink that resolves to a
    namesake and renders a black slide.
    """

    def test_the_offered_candidate_decodes_to_the_original_pixels(self) -> None:
        base = Path(self.temp.name)
        original = base / "photos" / "Holiday" / "clip.mp4"
        _file(original, b"placeholder")
        gone = subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x48:r=10:d=1",
                               "-pix_fmt", "yuv420p", "-y", str(original)], capture_output=True, timeout=180)
        self.assertEqual(0, gone.returncode, gone.stderr.decode(errors="replace")[-800:])
        stat = original.stat()
        moved = base / "photos" / "Archive" / "2024" / "clip.mp4"
        moved.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(original), str(moved))
        os.utime(moved, (stat.st_atime, stat.st_mtime))

        project = _project({**_photo("/photos/Holiday/clip.mp4", bytes=stat.st_size, modified=stat.st_mtime),
                            "type": "video"})
        report = media_report(self.settings, project)
        self.assertEqual(report["missing"], 1, f"the moved clip was not reported: {report['entries']}")
        candidates = report["entries"][0]["candidates"]
        self.assertEqual([c["path"] for c in candidates], ["/photos/Archive/2024/clip.mp4"])
        self.assertTrue(candidates[0]["same"], "the clip the person is watching was not offered as itself")

        def red_frames(rel: str) -> list[bytes]:
            abs_path = self.settings.photos_dir / rel[len("/photos/"):]
            self.assertEqual(abs_path.resolve(), moved.resolve(), "the candidate is not the file on disk")
            out = subprocess.run([FFMPEG, "-v", "error", "-i", str(abs_path), "-filter_complex",
                                  "format=rgb24", "-f", "rawvideo", "-"], capture_output=True, timeout=180)
            self.assertEqual(0, out.returncode, out.stderr.decode(errors="replace")[-800:])
            size = 64 * 48 * 3
            self.assertGreater(len(out.stdout), size, "the candidate decoded to nothing")
            return [out.stdout[i:i + size] for i in range(0, len(out.stdout), size)]

        frames = red_frames(candidates[0]["path"])
        first = frames[0][: 3 * 8]
        self.assertTrue(all(px[0] > 200 and px[1] < 60 and px[2] < 60 for px in
                            (first[i:i + 3] for i in range(0, len(first), 3))),
                        f"the file the check found is not the red clip: {list(first[:6])}")
        self.assertEqual(len(frames), 10, "the found clip is a different length than the one that was lost")

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.settings = _make_settings(self.base)

    def tearDown(self) -> None:
        self.temp.cleanup()


NODE = shutil.which("node")
DRIVER = Path(__file__).resolve().parent / "media_check.mjs"


def _node_major(binary: str) -> int:
    try:
        return int(subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=20).stdout.lstrip("v").split(".")[0])
    except Exception:  # noqa: BLE001
        return 0


@unittest.skipUnless(NODE and _node_major(NODE) >= 22, "needs Node >= 22.6 for --experimental-strip-types")
class ReferenceTwinTest(unittest.TestCase):
    """The browser and the backend have to count the same files, in the same order.

    `mediaCheck.ts` mirrors `diagnostics.project_references` because the popup patches an item by
    slide number and photo name — a walk that disagreed by one would relink the wrong slide, which
    is worse than not relinking anything.
    """

    def _js(self, cases: list[dict]) -> list[dict]:
        result = subprocess.run([NODE, "--experimental-strip-types", "--no-warnings", str(DRIVER)],
                                input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        return json.loads(result.stdout)

    def test_the_walk_is_identical_on_every_shape_of_project(self) -> None:
        projects = [
            _project(_photo("/photos/A/one.jpg"), {**_photo("/videos/B/two.mp4"), "type": "video"}),
            _project({"id": 3, "name": "Title", "path": "Generated frame", "type": "title", "src": "", "duration": 4,
                      "text": "hello"}),
            _project({"id": 9, "name": "Collage", "path": "Generated frame", "src": "", "type": "title", "duration": 4,
                      "collage": {"photos": [{"path": "/photos/X/a.jpg", "name": "a.jpg", "bytes": 11},
                                             {"path": "/photos/X/b.jpg", "name": "b.jpg"}],
                                  "backgroundImage": "/photos/X/bg.jpg"}}),
            _project(tracks=[{"path": "/music/three.mp3", "name": "three.mp3", "modified": 42.0}]),
            _project(_photo("/photos/holiday.jpg", bytes=4242, modified=1234.5)),
            _project({"id": 8, "name": "Collage", "path": "Generated frame", "src": "", "type": "collage",
                      "duration": 4, "photos": [{"path": "/photos/X/a.jpg", "name": "a.jpg", "bytes": 3}],
                      "layout": "stack", "animation": "drop", "shape": "4:3"}),
            # a text frame with a picture behind it, and a collage that keeps both
            _project({"id": 4, "name": "Title", "path": "Generated frame", "type": "title", "src": "", "duration": 4,
                      "frameBackgroundImage": "/photos/X/sky.jpg"}),
            _project({"id": 9, "name": "Collage", "path": "Generated frame", "src": "", "type": "title", "duration": 4,
                      "frameBackgroundImage": "/photos/X/frame.jpg",
                      "collage": {"photos": [{"path": "/photos/X/a.jpg", "name": "a.jpg", "bytes": 7}],
                                  "backgroundImage": "/photos/X/bg.jpg"}}),
        ]
        got = self._js([{"references": True, "project": p} for p in projects])
        for project, out in zip(projects, got):
            self.assertEqual(out["references"], project_references(project),
                             f"the two walks disagree about {json.dumps(project)[:160]}")

    def test_a_relink_the_editor_makes_is_one_the_backend_believes(self) -> None:
        # the round trip the popup performs, split across the two engines: the backend finds the
        # moved file, the editor writes it into the project, and the backend then says the show is
        # whole again — a patch that missed, landed on the wrong slide, or rewrote more than the
        # path stops here
        base = Path(self.temp.name)
        settings = self.settings
        _file(base / "photos" / "Holiday" / "beach.jpg", b"12345", mtime=1_700_000_000.0)
        _file(base / "photos" / "Archive" / "2024" / "beach.jpg", b"12345", mtime=1_700_000_000.0)
        _file(base / "photos" / "Holiday" / "keep.jpg", b"zz", mtime=1_700_000_000.0)
        (base / "photos" / "Holiday" / "beach.jpg").unlink()
        project = _project(_photo("/photos/Holiday/beach.jpg", bytes=5, modified=1_700_000_000.0),
                           _photo("/photos/Holiday/keep.jpg"))
        report = media_report(settings, project)
        self.assertEqual(report["missing"], 1)
        entry = report["entries"][0]
        chosen = entry["candidates"][0]
        got = self._js([{"project": project, "entry": entry, "candidate": chosen, "report": report}])[0]
        self.assertIsNotNone(got["relink"], "the editor refused a relink the backend offered")
        patched = {"media": got["relink"]["media"], "soundtrack": got["relink"]["soundtrack"]}
        after = media_report(settings, patched)
        self.assertEqual((after["checked"], after["missing"]), (2, 0),
                         f"the relinked project is still broken to the backend: {after['entries']}")
        self.assertEqual(patched["media"][1], project["media"][1], "the relink disturbed another slide")
        self.assertEqual(patched["media"][0]["name"], Path(chosen["path"]).name)
        self.assertEqual(patched["media"][0]["src"], f"url:{chosen['path']}",
                         "the stream URL was not rebuilt through the caller's own rule")
        # and what it remembered is what the file is now, so the next check has fresh evidence
        self.assertEqual((patched["media"][0]["bytes"], patched["media"][0]["modified"]),
                         (chosen["size"], chosen["modified"]))

    def test_three_writes_to_one_slide_all_landed(self) -> None:
        # a collage slide keeps three separate paths: a photo, its own backdrop, and the frame's
        # picture behind that. The popup offers them as three entries on the same slide, so the
        # editor has to be able to write each back into its own field — one wrong field and the
        # backend still calls the show broken
        base = Path(self.temp.name)
        for name in ("a", "bg", "frame"):
            _file(base / "photos" / "X" / f"{name}.jpg", b"shared", mtime=1_700_000_000.0)
            _file(base / "photos" / "Archive" / f"{name}.jpg", b"shared", mtime=1_700_000_000.0)
            (base / "photos" / "X" / f"{name}.jpg").unlink()
        project = _project({"id": 9, "name": "Collage", "path": "Generated frame", "src": "", "type": "title",
                            "duration": 4, "frameBackgroundImage": "/photos/X/frame.jpg",
                            "collage": {"photos": [{"path": "/photos/X/a.jpg", "name": "a.jpg", "bytes": 6,
                                                    "modified": 1_700_000_000.0}],
                                        "backgroundImage": "/photos/X/bg.jpg"}})
        report = media_report(self.settings, project)
        self.assertEqual(report["missing"], 3)
        for entry in report["entries"]:
            self.assertEqual([c["path"] for c in entry["candidates"]][:1], [f"/photos/Archive/{Path(entry['path']).name}"],
                             f"{entry['photo']} was offered the wrong file")
        # the popup relinks one entry at a time, against the project the previous relink produced
        for _ in range(3):
            now = media_report(self.settings, project)
            entry = now["entries"][0] if not now["entries"][0]["ok"] else next(e for e in now["entries"] if not e["ok"])
            got = self._js([{"project": project, "entry": entry, "candidate": entry["candidates"][0],
                             "report": now}])[0]
            self.assertIsNotNone(got["relink"], f"the editor refused to write {entry['photo']}")
            project = {"media": got["relink"]["media"], "soundtrack": got["relink"]["soundtrack"]}
        after = media_report(self.settings, project)
        self.assertEqual((after["checked"], after["missing"]), (3, 0),
                         f"a relink did not land where the renderer looks: {after['entries']}")
        item = project["media"][0]
        self.assertEqual(item["collage"]["photos"][0]["path"], "/photos/Archive/a.jpg")
        self.assertEqual(item["collage"]["backgroundImage"], "/photos/Archive/bg.jpg")
        self.assertEqual(item["frameBackgroundImage"], "/photos/Archive/frame.jpg")

    def test_a_stale_report_refuses_to_patch_a_slide_it_no_longer_names(self) -> None:
        # the popup can be open while the storyline changes; applying a relink whose reference has
        # since moved or been deleted would silently rewrite the wrong photo
        project = _project(_photo("/photos/Gone/x.jpg"))
        stale = {"slide": 1, "item": "x.jpg", "photo": None, "kind": "photo", "path": "/photos/Elsewhere/y.jpg",
                 "ok": False, "reason": "no file at this path", "candidates": []}
        candidate = {"path": "/photos/Elsewhere/x.jpg", "root": "photos", "name": "x.jpg",
                     "size": 1, "modified": 1.0, "same": False}
        got = self._js([{"project": project, "entry": stale, "candidate": candidate, "report": None}])[0]
        self.assertIsNone(got["relink"], "a patch was written for a path the project does not name")
        self.assertEqual(got["references"][0]["path"], "/photos/Gone/x.jpg")

    def test_the_badge_counts_the_broken_entries_and_nothing_else(self) -> None:
        report = {"entries": [{"ok": True, "candidates": []}, {"ok": False, "candidates": []},
                              {"ok": False, "candidates": [{"same": True}]}], "mounts": {}}
        got = self._js([{"project": _project(), "entry": {"slide": 9, "item": "x", "photo": None, "kind": "photo",
                                                          "path": "/photos/gone.jpg", "ok": False, "reason": "",
                                                          "candidates": []},
                         "candidate": {"path": "/photos/x.jpg", "root": "photos", "name": "x.jpg",
                                       "size": 1, "modified": 1.0, "same": True},
                         "report": report}])[0]
        self.assertEqual(got["missing"], 2, "the badge counted a healthy slide as a problem")

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.settings = _make_settings(self.base)

    def tearDown(self) -> None:
        self.temp.cleanup()


class EndpointTest(unittest.TestCase):
    """The routes themselves, called the way `test_media.py` calls the validator it tests."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.settings = _make_settings(self.base)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_the_post_answers_for_the_live_editor_state(self) -> None:
        from unittest.mock import patch

        from app.main import media_check_route

        _file(self.base / "photos" / "Holiday" / "beach.jpg", b"12345", mtime=1_700_000_000.0)
        project = _project(_photo("/photos/Holiday/beach.jpg", bytes=5, modified=1_700_000_000.0),
                           _photo("/photos/Holiday/gone.jpg"))
        with patch("app.main.settings", self.settings):
            report = media_check_route(__import__("app.main", fromlist=["MediaCheckPayload"]).MediaCheckPayload(**project))
        self.assertEqual((report["checked"], report["missing"]), (2, 1))
        self.assertEqual(report["entries"][1]["candidates"], [])

    def test_the_get_answers_for_a_stored_project(self) -> None:
        from unittest.mock import patch

        from app.main import media_check_saved

        _file(self.base / "photos" / "keep.jpg")
        with patch("app.main.settings", self.settings), patch("app.main.db.get_project",
                                                             return_value=_project(_photo("/photos/keep.jpg"))):
            report = media_check_saved(1)
        self.assertEqual((report["checked"], report["missing"]), (1, 0))
        with patch("app.main.settings", self.settings), patch("app.main.db.get_project", return_value=None):
            from fastapi import HTTPException

            with self.assertRaises(HTTPException):
                media_check_saved(404)

    def test_a_check_writes_nothing(self) -> None:
        # a pre-flight that edits the project would be the very thing people fear about tooling
        from unittest.mock import patch

        from app.main import media_check_route

        _file(self.base / "photos" / "Holiday" / "beach.jpg", b"12345")
        (self.base / "photos" / "Holiday" / "beach.jpg").unlink()
        before = sorted(str(p) for p in self.base.rglob("*"))
        project = _project(_photo("/photos/Holiday/beach.jpg", bytes=5, modified=1_700_000_000.0))
        with patch("app.main.settings", self.settings):
            media_check_route(__import__("app.main", fromlist=["MediaCheckPayload"]).MediaCheckPayload(**project))
        self.assertEqual(before, sorted(str(p) for p in self.base.rglob("*")))
        self.assertEqual(project["media"][0]["path"], "/photos/Holiday/beach.jpg",
                         "the check rewrote the caller's project")



    """A pre-flight nobody can reach is not a pre-flight (`test_diagnostics.py` pins it the same way:
    FastAPI is not installed in every environment, so the wiring is read, not called)."""

class RouteTest(unittest.TestCase):
    """A pre-flight nobody can reach is not a pre-flight. FastAPI is not installed in every
    environment, so the wiring is read here and called in `EndpointTest`."""

    def test_both_verbs_are_wired_to_the_report(self) -> None:
        main = Path(__file__).resolve().parents[1].joinpath("app/main.py").read_text(encoding="utf-8")
        self.assertIn('@app.post("/api/media/check")', main)
        self.assertIn('@app.get("/api/media/check")', main)
        self.assertIn("media_report(settings, payload.model_dump(mode=\"json\"))", main)
        self.assertIn("from .diagnostics import diagnose, media_report", main)

    def test_the_editor_asks_it(self) -> None:
        src = (Path(__file__).resolve().parents[2] / "src" / "mediaCheck.ts").read_text(encoding="utf-8")
        self.assertIn("fetch('/api/media/check'", src)


if __name__ == "__main__":
    unittest.main()
