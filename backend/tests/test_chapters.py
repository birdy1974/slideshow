"""A6 — named slides and chapters (`backend/app/chapters.py`, mirrored in `src/chapters.ts`).

Three claims are worth testing, and each is tested in the currency it is paid in:

* the *rule* (which slides open a chapter, what it is called, where it ends) as plain data, both in
  Python and through the editor's own TypeScript, so the ruler's ticks and the exported atoms cannot
  drift apart;
* the *file*, by asking FFmpeg to mux a chapter document into a real clip and reading the chapters
  back out of the answer — including the failure mode that motivated the guards (a zero-length
  chapter is not rejected by FFmpeg, it is dropped, which silently extends the chapter before it);
* the *command*, by capturing what the renderer issues, so the chapter pass is proven to be a stream
  copy with one extra input, and a show with no flagged slide is proven to be the command it always
  was.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from app.chapters import (MIN_CHAPTER_SECONDS, TIMESCALE, chapter_at, chapter_atoms,
                          chapter_marks, ffmetadata, slide_title)
from app.config import Settings
from app.database import Database
from app.renderer import Renderer, _slide_stage_label

NODE = shutil.which("node")
FFMPEG = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")
DRIVER = Path(__file__).with_name("chapters.mjs")


def _slide(index: int, **extra) -> dict:
    item = {"id": index + 1, "type": "image", "name": f"p{index}.jpg", "path": f"/photos/Show/p{index}.jpg",
            "duration": 5.0, "transition": "Fade", "transitionTime": 1.0}
    item.update(extra)
    return item


def _timeline(count: int, duration: float = 5.0, transition: float = 1.0) -> tuple[list[float], list[float], float]:
    starts = [round(i * (duration + transition), 6) for i in range(count)]
    durations = [duration] * count
    total = starts[-1] + duration if count else 0.0
    return starts, durations, total


def _chapter_doc_has_chapters(text: str) -> bool:
    return "[CHAPTER]" in text


class RuleTest(unittest.TestCase):
    """The chapter rule, as data."""

    def test_a_show_nobody_flagged_has_no_chapters(self) -> None:
        media = [_slide(0), _slide(1)]
        starts, durations, total = _timeline(2)
        self.assertEqual(chapter_marks(media, starts, durations, total), [])
        self.assertEqual(ffmetadata([]), "")
        self.assertEqual(chapter_atoms([]), [])

    def test_the_thresholds_are_numbers_not_a_feedback_loop(self) -> None:
        # asserted as literals: a test that compares against the constant passes for any value it
        # holds, which is exactly the thing a boundary rule needs to not be
        self.assertEqual(TIMESCALE, 1000)
        self.assertEqual(MIN_CHAPTER_SECONDS, 0.25)

    def test_the_chapters_tile_the_show_with_no_gaps_and_no_overlap(self) -> None:
        media = [_slide(0, chapter=True), _slide(1), _slide(2, chapter=True), _slide(3, chapter=True)]
        starts, durations, total = _timeline(4)
        marks = chapter_marks(media, starts, durations, total)
        self.assertEqual([m["index"] for m in marks], [0, 2, 3])
        self.assertEqual([m["start"] for m in marks], [0.0, 12.0, 18.0])
        self.assertEqual([m["end"] for m in marks], [12.0, 18.0, 23.0])
        self.assertEqual(marks[0]["start"], 0.0, "the first chapter did not start at the beginning")
        self.assertEqual(sum(m["end"] - m["start"] for m in marks), total,
                         "the chapters do not add up to the length of the show")
        for before, after in zip(marks, marks[1:]):
            self.assertEqual(before["end"], after["start"])

    def test_a_flag_with_no_show_left_is_dropped(self) -> None:
        # `end` has to be after `start` or FFmpeg throws the chapter away and quietly lengthens the
        # one before it — see FfmpegChapterTest for that behaviour, observed rather than assumed
        media = [_slide(0, chapter=True), _slide(1, chapter=True)]
        marks = chapter_marks(media, [0.0, 20.0], [10.0, 0.0], 20.0)
        self.assertEqual([m["index"] for m in marks], [0])
        self.assertEqual(marks[0]["end"], 20.0)

    def test_the_timeline_can_be_shorter_than_the_storyline(self) -> None:
        # Defensive, and the shape matters: the only slide flagged is one the caller has no start
        # time for. Treated as the beginning of the show it would produce a chapter over the first
        # slide's picture; treated as past the end it produces none, which is the honest answer.
        media = [_slide(0), _slide(1), _slide(2, chapter=True, title="Nowhere")]
        marks = chapter_marks(media, [0.0, 1.0], [1.0, 1.0, 13.0], 15.0)
        self.assertEqual(marks, [], "a slide with no start time was given a chapter at 0s")

    def test_a_slide_a_hair_before_the_end_is_still_no_chapter(self) -> None:
        # rounding means a flag at the very end arrives here as 14.999s, not 15.000s: the rule is
        # therefore about the *length* a chapter would get, not about passing the finish line
        media = [_slide(0, chapter=True), _slide(1, chapter=True)]
        marks = chapter_marks(media, [0.0, 14.9995], [5.0, 0.0005], 15.0)
        self.assertEqual([m["index"] for m in marks], [0])
        self.assertEqual(marks[0]["end"], 15.0)

    def test_the_collapse_looks_back_at_the_chapter_before_it(self) -> None:
        # 10s is far from the first chapter and 0.2s from the second: comparing against the wrong
        # one of the two turns this into three chapters
        media = [_slide(0, chapter=True), _slide(1, chapter=True), _slide(2, chapter=True)]
        marks = chapter_marks(media, [0.0, 10.0, 10.2], [5.0, 5.0, 5.0], 15.0)
        self.assertEqual([m["start"] for m in marks], [0.0, 10.0])
        self.assertEqual([m["end"] for m in marks], [10.0, 15.0])

    def test_two_boundaries_this_close_are_one_boundary(self) -> None:
        media = [_slide(0, chapter=True), _slide(1, chapter=True), _slide(2, chapter=True)]
        marks = chapter_marks(media, [0.0, 0.2, 10.0], [5.0, 5.0, 5.0], 20.0)
        self.assertEqual([m["index"] for m in marks], [0, 2],
                         "two chapter starts 0.2s apart were written as two chapters")
        # and the collapse keeps the *first* name, because that is the one already on screen
        self.assertEqual(marks[0]["title"], "p0")

    def test_the_name_a_slide_answers_to(self) -> None:
        cases = [
            ({"title": "Granma's 90th", "name": "IMG_0042.jpg"}, "Granma's 90th"),
            ({"name": "IMG_0042.jpg"}, "IMG_0042"),                     # the stem, not the extension
            ({"type": "title", "text": "Welcome", "name": "Text frame"}, "Welcome"),
            ({"type": "title", "name": "Photo collage"}, "Photo collage"),
            ({"type": "collage", "text": "Reunion", "name": "Photo collage"}, "Reunion"),
            ({"type": "collage", "name": "Photo collage"}, "Photo collage"),
            ({"path": "/photos/A/birthday.mov"}, "birthday"),
            ({}, "Slide 4"),                                            # numbered, never blank
            ({"title": "   "}, "Slide 4"),                              # whitespace is not a name
            ({"title": "Arrival\nat the harbour"}, "Arrivalat the harbour"),
            ({"title": "time=12:00"}, "time-12:00"),                    # ffmetadata's field separator
        ]
        for item, expected in cases:
            # the number is pinned at 3 so two rows of this table can both fall back to it
            self.assertEqual(slide_title(item, 3), expected, f"{item} was called something else")
        self.assertEqual(slide_title({"title": "x"}), "x")
        self.assertEqual(slide_title({}), "Slide")

    def test_the_ugliest_name_a_person_can_type_still_parses(self) -> None:
        media = [_slide(0, chapter=True, title="a\x00b= c\r"), _slide(1, chapter=True, title="  ")]
        starts, durations, total = _timeline(2)
        marks = chapter_marks(media, starts, durations, total)
        # the NUL and the carriage return are gone, the `=` became a dash so it cannot read as a
        # directive, and the slide whose "name" was only whitespace is still named by its file
        self.assertEqual([m["title"] for m in marks], ["ab- c", "p1"])
        doc = ffmetadata(marks)
        self.assertIn("title=ab- c\n", doc)
        self.assertEqual(len([line for line in doc.split("\n") if line.startswith("title=")]), 2)
        self.assertNotIn("\r", doc)
        self.assertNotIn("\x00", doc)

    def test_the_total_can_be_left_out(self) -> None:
        media = [_slide(0, chapter=True), _slide(1, chapter=True)]
        marks = chapter_marks(media, [0.0, 6.0], [6.0, 4.0])
        self.assertEqual(marks[-1]["end"], 10.0)

    def test_the_atom_clock_rounds_instead_of_chopping(self) -> None:
        # 2.9995s is 2999.5ms: rounded it is 3000, chopped it is 2999, and a chapter that starts one
        # millisecond early is a chapter that starts before the cut it marks
        marks = [{"start": 1.9999, "end": 3.9995, "title": "Half"}]
        self.assertEqual(chapter_atoms(marks), [{"start": 2000, "end": 4000, "title": "Half"}])

    def test_an_atom_with_nothing_inside_it_is_refused(self) -> None:
        # `chapter_marks` cannot produce these, but the exporter takes a list, and FFmpeg's answer to
        # a zero-length chapter is to let the previous one grow (see FfmpegChapterTest)
        self.assertEqual(chapter_atoms([{"start": 4.0, "end": 4.0, "title": "Empty"},
                                        {"start": 1.0, "end": 3.0, "title": "Real"}]),
                         [{"start": 1000, "end": 3000, "title": "Real"}])

    def test_now_playing_answers_at_the_boundary(self) -> None:
        media = [_slide(0, chapter=True, title="One"), _slide(1), _slide(2, chapter=True, title="Three")]
        starts, durations, total = _timeline(3)
        marks = chapter_marks(media, starts, durations, total)
        self.assertEqual(chapter_at(marks, 0.0), "One")
        self.assertEqual(chapter_at(marks, 12.0), "Three", "the chapter that starts now was not the answer")
        self.assertEqual(chapter_at(marks, 11.999), "One")
        self.assertEqual(chapter_at(marks, 99.0), "Three")
        self.assertIsNone(chapter_at([], 1.0))

    def test_times_are_kept_to_the_millisecond_the_atoms_use(self) -> None:
        media = [_slide(0, chapter=True), _slide(1, chapter=True)]
        marks = chapter_marks(media, [0.0, 1 / 3], [5.0, 5.0], 10.0)
        self.assertEqual(marks[1]["start"], round(1 / 3, 3))
        atoms = chapter_atoms(marks)
        self.assertEqual(atoms[0]["end"], atoms[1]["start"], "the atom grid and the marks disagree")
        self.assertTrue(all(a["end"] > a["start"] for a in atoms))

    def test_a_storyline_with_junk_in_it_does_not_crash_the_export(self) -> None:
        media = [None, "not a slide", _slide(2, chapter=True)]  # type: ignore[list-item]
        starts, durations, total = _timeline(3)
        marks = chapter_marks(media, starts, durations, total)
        self.assertEqual([m["index"] for m in marks], [2])


class FfmetadataTest(unittest.TestCase):
    """The document itself: FFmpeg's parser is line-oriented and unforgiving."""

    def test_the_document_is_the_shape_the_parser_wants(self) -> None:
        media = [_slide(0, chapter=True, title="One"), _slide(1, chapter=True, title="Two")]
        starts, durations, total = _timeline(2, duration=4.0, transition=2.0)
        doc = ffmetadata(chapter_marks(media, starts, durations, total))
        self.assertTrue(doc.startswith(";FFMETADATA1\n"), doc[:40])
        self.assertIn("encoder=slideshow\n", doc)
        self.assertEqual(doc.count("[CHAPTER]"), 2)
        self.assertIn("TIMEBASE=1/1000\nSTART=0\nEND=6000\ntitle=One\n", doc)
        # the exact document, because a blank line between chapters is what keeps the parser happy
        self.assertEqual(doc, ";FFMETADATA1\nencoder=slideshow\n\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\n"
                              "END=6000\ntitle=One\n\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=6000\nEND=10000\n"
                              "title=Two\n")
        self.assertIn("TIMEBASE=1/1000\nSTART=6000\nEND=10000\ntitle=Two\n", doc)
        self.assertTrue(doc.endswith("\n"))

    def test_no_chapters_is_no_document(self) -> None:
        self.assertEqual(ffmetadata(chapter_marks([_slide(0)], [0.0], [5.0], 5.0)), "")


@unittest.skipUnless(FFMPEG, "needs a working FFmpeg to write and read a chaptered clip")
class FfmpegChapterTest(unittest.TestCase):
    """Ask FFmpeg, not ourselves, whether the chapters arrived."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _clip(self, seconds: float, colour: str = "red") -> Path:
        out = self.base / f"{colour}-{seconds}.mp4"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", f"color=c={colour}:s=64x48:r=10:d={seconds}",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", str(out)],
                       check=True, capture_output=True, timeout=300)
        return out

    def _mux(self, clip: Path, document: str) -> Path:
        meta = self.base / "chapters.txt"
        meta.write_text(document, encoding="utf-8")
        out = self.base / "chaptered.mp4"
        # the same argument shape the renderer's final pass uses
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(clip),
                        "-i", str(meta), "-map", "0:v", "-map_metadata", "1", "-c", "copy",
                        "-movflags", "+faststart", str(out)], check=True, capture_output=True, timeout=300)
        return out

    def _chapters(self, clip: Path) -> list[tuple[float, float, str]]:
        dump = subprocess.run([FFMPEG, "-hide_banner", "-i", str(clip)], capture_output=True,
                              text=True, timeout=120).stderr
        found = re.findall(r"Chapter #\d+:\d+: start ([\d.]+), end ([\d.]+)\n(?:\s+Metadata:\n\s+title\s+:\s+(.*)\n)?",
                           dump)
        return [(float(start), float(end), (title or "").strip()) for start, end, title in found]

    def test_the_file_answers_with_the_chapters_we_wrote(self) -> None:
        media = [_slide(0, chapter=True, title="Arrival"), _slide(1), _slide(2, chapter=True, title="Cake"),
                 _slide(3, chapter=True, title="Home")]
        starts, durations, total = _timeline(4, duration=4.0, transition=1.0)
        marks = chapter_marks(media, starts, durations, total)
        self.assertEqual(len(marks), 3)
        chapters = self._chapters(self._mux(self._clip(total), ffmetadata(marks)))
        self.assertEqual([title for _, _, title in chapters], ["Arrival", "Cake", "Home"])
        for (start, end, _), mark in zip(chapters, marks):
            self.assertAlmostEqual(start, mark["start"], places=2)
            self.assertAlmostEqual(end, mark["end"], places=2,
                                   msg=f"chapter end {end} was not where the ruler puts the tick {mark['end']}")

    def test_ffmpeg_moves_a_boundary_you_left_open(self) -> None:
        # Observed, not assumed, and the reason the rule is written the way it is. A document whose
        # chapters do not tile the file — one ending at 4s, an empty one at the very end — comes back
        # with the first chapter silently *grown* to 8s and a chapter that contains nothing at all.
        # FFmpeg never rejects it. So a boundary the person set would move on its own once exported,
        # which is the one thing a chapter menu cannot afford: `chapter_marks` gives every second of
        # the show to a chapter, and `chapter_atoms` refuses an atom with nothing inside it.
        clip = self._clip(8.0)
        broken = (";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=One\n"
                  "[CHAPTER]\nTIMEBASE=1/1000\nSTART=8000\nEND=8000\ntitle=Two\n")
        chapters = self._chapters(self._mux(clip, broken))
        self.assertEqual([(start, end) for start, end, _ in chapters], [(0.0, 8.0), (8.0, 8.0)],
                         "the file did not move the boundary the document set")
        # the same project through the rule: the flag at the end of the show is dropped, and the
        # chapter that stays owns every second of it
        media = [_slide(0, chapter=True, title="One"), _slide(1, chapter=True, title="Two")]
        marks = chapter_marks(media, [0.0, 8.0], [8.0, 0.0], 8.0)
        self.assertEqual([m["title"] for m in marks], ["One"])
        self.assertEqual(marks[0]["end"], 8.0)
        self.assertEqual([(start, end) for start, end, _ in self._chapters(self._mux(clip, ffmetadata(marks)))],
                         [(0.0, 8.0)], "the guarded document did not survive into the file unchanged")

    def test_a_cpu_repair_reencode_keeps_the_chapters(self) -> None:
        # `render_job` rewrites a finished file through libx264 when it does not decode. That pass
        # maps no metadata of its own, so chapters surviving is FFmpeg's default — and if that ever
        # stops being true, the repair silently ships a chapterless film from a flagged project.
        media = [_slide(0, chapter=True, title="One"), _slide(1, chapter=True, title="Two")]
        marks = chapter_marks(media, [0.0, 4.0], [4.0, 4.0], 8.0)
        chaptered = self._mux(self._clip(8.0), ffmetadata(marks))
        repaired = self.base / "repaired.mp4"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(chaptered),
                        "-map", "0:v:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(repaired)],
                       check=True, capture_output=True, timeout=600)
        self.assertEqual([title for _, _, title in self._chapters(repaired)], ["One", "Two"])
        self.assertEqual([round(start, 2) for start, _, _ in self._chapters(repaired)], [0.0, 4.0])

    def test_a_chapter_starts_where_the_picture_changes(self) -> None:
        # the acceptance claim for A6, in pixels: two slides of four seconds, a chapter on the
        # second, and the decoded frames flip colour at that chapter's start time
        # full-strength hex, not the X11 names: `color=c=green` is #008000, which is a different
        # picture than the one a person would call green on screen
        red = self._clip(4.0, "0xff0000")
        green = self._clip(4.0, "0x00ff00")
        list_file = self.base / "list.txt"
        list_file.write_text(f"file '{red}'\nfile '{green}'\n", encoding="utf-8")
        joined = self.base / "joined.mp4"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                        "-i", str(list_file), "-c", "copy", str(joined)], check=True, capture_output=True, timeout=300)
        media = [_slide(0, chapter=True, title="Red"), _slide(1, chapter=True, title="Green")]
        marks = chapter_marks(media, [0.0, 4.0], [4.0, 4.0], 8.0)
        out = self._mux(joined, ffmetadata(marks))
        chapters = self._chapters(out)
        self.assertEqual([round(s, 2) for s, _, _ in chapters], [0.0, 4.0])

        def colour_at(seconds: float) -> tuple[int, int, int]:
            raw = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", str(seconds),
                                  "-i", str(out), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                 check=True, capture_output=True, timeout=120).stdout
            return tuple(raw[:3])  # type: ignore[return-value]

        self.assertGreater(colour_at(1.0)[0], 200, "the first chapter is not showing the first slide")
        self.assertGreater(colour_at(6.0)[1], 200, "the second chapter is not showing the second slide")
        self.assertLess(colour_at(6.0)[0], 60, "the second chapter still shows the first slide")
        self.assertEqual(chapters[1][0], 4.0, "the tick and the cut are in different places")


def _node_major(binary: str) -> int:
    try:
        return int(subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=20).stdout.lstrip("v").split(".")[0])
    except Exception:  # noqa: BLE001
        return 0


@unittest.skipUnless(NODE and _node_major(NODE) >= 22, "needs Node >= 22.6 for --experimental-strip-types")
class ChapterTwinTest(unittest.TestCase):
    """`src/chapters.ts` and `backend/app/chapters.py` must not disagree, ever."""

    def _js(self, cases: list[dict]) -> list[dict]:
        result = subprocess.run([NODE, "--experimental-strip-types", "--no-warnings", str(DRIVER)],
                                input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        return json.loads(result.stdout)

    def test_the_two_engines_place_the_same_chapters(self) -> None:
        timelines = [
            ([_slide(0, chapter=True), _slide(1, chapter=True)], [0.0, 6.0], [5.0, 5.0], 12.0),
            ([_slide(0), _slide(1, chapter=True), _slide(2), _slide(3, chapter=True)],
             [0.0, 6.0, 12.0, 18.0], [5.0, 5.0, 5.0, 5.0], 24.0),
            ([_slide(0, chapter=True), _slide(1, chapter=True), _slide(2, chapter=True)],
             [0.0, 0.1, 10.0], [5.0, 5.0, 5.0], 15.0),
            ([_slide(0, chapter=True, title="a=b"), _slide(1, chapter=True, title="x\ny")],
             [0.0, 1 / 3], [1.0, 1.0], 2.0),
            ([_slide(i, chapter=True, title=f"C{i}") for i in range(12)],
             [round(i * 3.7, 6) for i in range(12)], [3.0] * 12, 43.7),
            ([_slide(0, chapter=True, type="title", text="Welcome"), _slide(1, chapter=True, name="")],
             [0.0, 4.0], [4.0, 4.0], 8.0),
            ([_slide(0, chapter=True), _slide(1, chapter=True)], [0.0, 5.0], [5.0, 0.0], 5.0),
            ([_slide(0), _slide(1), _slide(2, chapter=True, title="Nowhere")], [0.0, 1.0], [1.0, 1.0, 13.0], 15.0),
            ([_slide(0, chapter=True), _slide(1, chapter=True)], [0.0], [7.5, 7.5], 15.0),
        ]
        cases = [{"media": media, "starts": starts, "durations": durations, "total": total}
                 for media, starts, durations, total in timelines]
        got = self._js(cases)
        for case, answer in zip(cases, got):
            marks = chapter_marks(case["media"], case["starts"], case["durations"], case["total"])
            self.assertEqual(answer["marks"], marks, f"the engines disagree on {case}")
            self.assertEqual(answer["count"], len([m for m in case["media"] if m.get("chapter")]))
            self.assertEqual(answer["atoms"], chapter_atoms(marks))

    def test_the_two_engines_name_a_slide_the_same_way(self) -> None:
        items = [{"title": "x"}, {"name": "IMG_1.jpg"}, {"type": "title", "text": "Hi"},
                 {"type": "collage", "name": "Photo collage"}, {"path": "/photos/A/b.mov"}, {},
                 {"title": "a=b\nc"}, {"title": ""}, {"name": "no-extension"}]
        cases = [{"item": item, "index": i, "title": True} for i, item in enumerate(items)]
        got = self._js(cases)
        self.assertEqual([g["title"] for g in got], [slide_title(item, i) for i, item in enumerate(items)])

    def test_the_two_engines_answer_now_playing_the_same_way(self) -> None:
        media = [_slide(0, chapter=True, title="One"), _slide(1), _slide(2, chapter=True, title="Three")]
        starts, durations, total = _timeline(3)
        marks = chapter_marks(media, starts, durations, total)
        cases = [{"media": media, "starts": starts, "durations": durations, "total": total, "at": t}
                 for t in (-1.0, 0.0, 5.0, 6.0, 11.0, 12.0, 99.0)]
        got = self._js(cases)
        self.assertEqual([g["at"] for g in got], [chapter_at(marks, c["at"]) for c in cases])


class RendererChapterTest(unittest.TestCase):
    """What the exporter actually asks FFmpeg to do."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        for name in ("config", "photos", "videos", "music", "output"):
            (base / name).mkdir(parents=True, exist_ok=True)
        self.settings = Settings(base / "config", base / "photos", base / "videos", base / "music",
                                 base / "output", ffprobe_bin="/bin/false", ffmpeg_bin="/bin/false")
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            (self.settings.photos_dir / name).write_bytes(b"x" * 64)
        (self.settings.music_dir / "song.mp3").write_bytes(b"x" * 64)
        self.renderer = Renderer(Database(base / "ch.db"), self.settings)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _commands(self, media: list[dict], soundtrack: bool = False) -> tuple[list[list[str]], Path]:
        work = Path(self.settings.work_dir) / "job"
        work.mkdir(parents=True, exist_ok=True)
        project = {"id": "chapters", "project": {"name": "Chapters"}, "media": media,
                   "soundtrack": ({"tracks": [{"path": "/music/song.mp3", "name": "song.mp3"}],
                                   "policy": "Loop & trim", "volume": 100} if soundtrack
                                  else {"tracks": [], "policy": "Loop & trim", "volume": 100}),
                   "output": {"encoder": "CPU · x264", "resolution": "640x480", "frameRate": "25", "bitrate": "4M"}}
        commands: list[list[str]] = []

        def fake_run(command, cancelled, log_file, **kwargs):
            commands.append([str(part) for part in command])
            Path(command[-1]).write_bytes(b"x" * 64)

        soundtrack_file = self.settings.music_dir / "song.mp3" if soundtrack else None
        with mock.patch.object(self.renderer, "_validate_media", return_value=None), \
             mock.patch.object(self.renderer, "_run_ffmpeg", side_effect=fake_run), \
             mock.patch.object(self.renderer, "_make_soundtrack", return_value=soundtrack_file), \
             mock.patch.object(self.renderer, "_probe_duration", return_value=30.0):
            self.renderer.render(project, "render", work, threading.Event(), lambda p, s: None)
        return commands, work

    @staticmethod
    def _metadata_slot(command: list[str]) -> int:
        """Which input number the chapter document is, counting the real inputs before it.

        Walked rather than guessed: `-stream_loop` is not an input and anullsrc is, so counting
        `-i` tokens anywhere near `-map_metadata` is the only honest way to know what index the
        exporter assigned it.
        """
        inputs = 0
        for position, part in enumerate(command):
            if part != "-i":
                continue
            if str(command[position + 1]).endswith("chapters.txt"):
                return inputs
            inputs += 1
        raise AssertionError("no chapters.txt input in the final command")

    @staticmethod
    def _final(commands: list[list[str]]) -> list[str]:
        """The last command the render issued: the pass that writes the MP4.

        Picked by position rather than by shape on purpose — the join pass is also a `-c copy` with
        `+faststart`, and asserting against the wrong one would quietly test nothing.
        """
        return commands[-1]

    def test_a_show_nobody_flagged_is_muxed_exactly_as_it_was(self) -> None:
        commands, work = self._commands([_slide(0, path="/photos/a.jpg"), _slide(1, path="/photos/b.jpg")])
        final = self._final(commands)
        self.assertNotIn("-map_metadata", final, "an unflagged project gained a metadata input")
        self.assertNotIn("chapters.txt", " ".join(final))
        self.assertFalse((work / "chapters.txt").exists(), "the exporter wrote a metadata file it did not need")

    def test_flagged_slides_add_one_input_and_no_reencode(self) -> None:
        commands, work = self._commands([_slide(0, path="/photos/a.jpg", chapter=True, title="Arrival"),
                                         _slide(1, path="/photos/b.jpg"),
                                         _slide(2, path="/photos/c.jpg", chapter=True, title="Home")])
        final = self._final(commands)
        self.assertIn("-map_metadata", final)
        self.assertIn("copy", final)
        self.assertNotIn("-c:v", final[:final.index("-map_metadata")], "the video stream would be re-encoded")
        self.assertEqual(int(final[final.index("-map_metadata") + 1]), self._metadata_slot(final),
                         "the exporter claimed a metadata input that is not the chapter document")
        self.assertTrue((work / "chapters.txt").is_file())

    def test_the_chapter_times_are_the_timelines_own(self) -> None:
        # Slides of 3s, 4s and 5s with transitions of 1s and 2s. Transitions are *added* time in this
        # renderer, so the third slide begins at 3+1+4+2 = 10s. The chapters have to say 10000ms:
        # not 7000 (durations alone) and not 9000 (the previous slide's transition left out).
        media = [_slide(0, path="/photos/a.jpg", duration=3.0, transitionTime=1.0, chapter=True, title="One"),
                 _slide(1, path="/photos/b.jpg", duration=4.0, transitionTime=2.0),
                 _slide(2, path="/photos/c.jpg", duration=5.0, chapter=True, title="Two")]
        commands, work = self._commands(media)
        doc = (work / "chapters.txt").read_text(encoding="utf-8")
        self.assertIn("title=One\n", doc)
        starts = [int(line.split("=")[1]) for line in doc.split("\n") if line.startswith("START=")]
        ends = [int(line.split("=")[1]) for line in doc.split("\n") if line.startswith("END=")]
        self.assertEqual(starts, [0, 10000], f"the chapters landed at {starts}, not on the cuts")
        self.assertEqual(ends[0], starts[1], "a chapter does not hand over where the next one starts")
        self.assertEqual(ends[-1], 15000, "the last chapter did not run to the end of the show")

    def test_the_soundtrack_is_counted_before_the_metadata_input(self) -> None:
        media = [_slide(0, path="/photos/a.jpg", chapter=True), _slide(1, path="/photos/b.jpg")]
        plain = self._final(self._commands(media)[0])
        scored = self._final(self._commands(media, soundtrack=True)[0])
        self.assertEqual(int(plain[plain.index("-map_metadata") + 1]), self._metadata_slot(plain))
        self.assertEqual(int(scored[scored.index("-map_metadata") + 1]), self._metadata_slot(scored),
                         "the soundtrack input was not counted, so the chapters would attach to nothing")
        self.assertGreater(scored.count("-i"), plain.count("-i"), "no soundtrack input was added at all")


class StageLabelTest(unittest.TestCase):
    """A named slide is a slide you can find — including in the render log."""

    def test_a_named_slide_is_announced_by_that_name(self) -> None:
        label = _slide_stage_label(_slide(2, title="Cake time"), 2, 9)
        self.assertIn("3/9", label, "the slide number vanished with the name")
        self.assertIn("Cake time", label)
        self.assertIn("/photos/Show/p2.jpg", label)

    def test_an_unnamed_slide_is_announced_exactly_as_it_was(self) -> None:
        plain = _slide(2)
        self.assertEqual(_slide_stage_label(plain, 2, 9), _slide_stage_label(dict(plain, title="  "), 2, 9))
        self.assertIn("p2.jpg", _slide_stage_label(plain, 2, 9))

    def test_a_named_generated_frame_keeps_its_number_and_name(self) -> None:
        item = _slide(0, type="title", text="Welcome", name="Text frame", path="Generated frame",
                      title="Titles")
        self.assertEqual(_slide_stage_label(item, 0, 3), "1/3: Titles")


class WiringTest(unittest.TestCase):
    """A6 reaches the person: the row is editable, the ruler shows the marks, and a project nobody
    named is stored exactly as it was. This app has no component tests, so — like the A5 and A8
    features — the wiring is pinned against the source it lives in."""

    @staticmethod
    def _read(relative: str) -> str:
        return Path(__file__).resolve().parents[2].joinpath(relative).read_text(encoding="utf-8")

    def test_the_editor_asks_its_own_chapter_rule(self) -> None:
        app = self._read("src/App.tsx")
        self.assertIn("from './chapters'", app, "the editor is not using the twin rule")
        self.assertIn("chapterMarks(media, timeline.starts, timeline.durations, timeline.total)", app,
                      "the ticks are not computed from the timeline model the ruler uses")
        self.assertIn("chapter-tick", app)
        self.assertIn("SlideIdentity", app)

    def test_a_slide_nobody_named_stores_nothing(self) -> None:
        identity = self._read("src/SlideIdentity.tsx")
        # both fields are *deleted* rather than stored empty, so an untouched project keeps saving the
        # same JSON it always did (and an old project keeps loading without migration)
        self.assertIn("onPatch({ title: value.trim() ? value : undefined })", identity)
        self.assertIn("onPatch({ chapter: chaptered ? undefined : true })", identity)
        self.assertIn("{ title: undefined }", identity)

    def test_the_renderer_only_asks_for_chapters_when_there_are_some(self) -> None:
        renderer = self._read("backend/app/renderer.py")
        self.assertIn("chapters = chapter_marks(media, starts, durations, total_duration)", renderer)
        self.assertIn("if chapters:", renderer, "the metadata input is added unconditionally")
        self.assertIn('"-map_metadata"', renderer)
        # and the chapter clock is the renderer's own list, not a second accumulation
        self.assertEqual(renderer.count("starts.append("), 1,
                         "the timeline is accumulated twice — a chapter can now disagree with the cut")

    def test_the_styles_exist_for_the_row_and_the_tick(self) -> None:
        styles = self._read("src/styles.css")
        for selector in (".slide-name", ".chapter-flag", ".chapter-tick", ".overview-segment-wrap.chapter-open"):
            self.assertIn(selector, styles, f"{selector} was never styled")


if __name__ == "__main__":
    unittest.main()
