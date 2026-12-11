"""A6 — the two things a long show needs: a name per slide, and chapters in the exported file.

FotoMagico's storyboard is a list of *named* slides, and a slide you can name is a slide you can
find again; flagging one as a chapter start puts a real chapter atom in the MP4, so a 40-minute
family show can be skipped through in any player. Nothing here is a new kind of data: two optional
fields on a slide (`title`, `chapter`), read the same way by the editor's ruler ticks
(`src/chapters.ts`) and by the exporter.

The chapter times come from the renderer's own accumulated timeline, never from a re-derivation —
a chapter boundary that disagrees with where the picture actually changes is worse than no chapter.
The exporter writes an ``;FFMETADATA1`` file and muxes it in with ``-c copy``, so a chaptered render
costs one extra stream copy of an already-encoded video, no re-encode.

Why milliseconds: FFmpeg's ffmetadata wants integer ``START``/``END`` in a stated ``TIMEBASE``, and
1/1000 is the coarsest scale that still lands a boundary on the right side of a 25 fps frame
(40 ms) — see :func:`chapter_atoms`, which refuses a boundary that would collapse onto its
neighbour rather than silently writing a zero-length chapter a player will drop or, worse, hang on.
"""
from __future__ import annotations

from typing import Any

#: The ffmetadata timebase denominator (seconds per unit). 1000 = milliseconds.
TIMESCALE = 1000

#: Two chapter starts closer together than this collapse into one. A player that shows a chapter
#: for a third of a frame is a player that shows no chapter at all.
MIN_CHAPTER_SECONDS = 0.25


def slide_title(item: dict[str, Any] | None, index: int | None = None) -> str:
    """The name a slide answers to: the person's own, or the file's, or its number.

    `title` is the field A6 adds and the only one a person types; `name` is the filename (or
    "Photo collage" for a generated frame), which is a fine fallback for a photo and a poor one for
    a chapter in a menu. A title frame's caption is the next best thing, because that is what the
    slide looks like.
    """
    item = item or {}
    own = _clean(str(item.get("title") or ""))
    if own:
        return own
    kind = str(item.get("type") or "")
    if kind in ("title", "collage"):
        caption = _clean(str(item.get("text") or ""))
        if caption:
            return caption
    stem = _clean(str(item.get("name") or ""))
    if stem:
        return stem.split("/")[-1].rsplit(".", 1)[0] or stem
    path = _clean(str(item.get("path") or ""))
    if path:
        return path.split("/")[-1].rsplit(".", 1)[0] or path
    return f"Slide {int(index) + 1}" if index is not None else "Slide"


def chapter_marks(media: list[dict[str, Any]], starts: list[float], durations: list[float],
                  total: float | None = None) -> list[dict[str, Any]]:
    """Where the chapters are, in the output file's own seconds.

    `starts` / `durations` must be the lists the renderer used to place its segments — this function
    deliberately does not compute them, because a second derivation of the timeline is a second
    thing that can be wrong. A chapter runs to the next chapter's start, and the last one to the end
    of the show, so the marks tile the timeline: no gaps, no overlaps, and the sum of the lengths is
    the show.

    A flagged slide at or past the end of the show is dropped rather than written as an empty
    chapter, and so is one that lands within :data:`MIN_CHAPTER_SECONDS` of the chapter before it.
    """
    end_of_show = float(total) if total is not None else sum(float(d) for d in durations)
    marks: list[dict[str, Any]] = []
    for index, item in enumerate(media):
        if not isinstance(item, dict) or not item.get("chapter"):
            continue
        start = round(float(starts[index]) if index < len(starts) else end_of_show, 3)
        if end_of_show - start < MIN_CHAPTER_SECONDS - 1e-6:
            # a chapter needs something to contain: a flag this close to the end of the show would be
            # a millisecond-long chapter, and FFmpeg's answer to that is to let the previous chapter
            # grow (observed in tests) — so the boundary the person set would move on its own
            continue
        if marks and start - float(marks[-1]["start"]) < MIN_CHAPTER_SECONDS:
            continue  # two boundaries this close are one boundary
        marks.append({"index": index, "start": start, "title": slide_title(item, index)})
    for position, mark in enumerate(marks):
        mark["end"] = marks[position + 1]["start"] if position + 1 < len(marks) else round(end_of_show, 3)
    return marks


def chapter_at(marks: list[dict[str, Any]], seconds: float) -> str | None:
    """The title of the chapter a moment falls in — the player's "now playing".

    Linear on purpose: a show has a handful of chapters, and the alternative (bisect) has to be
    kept in step with a JavaScript `for` loop in the twin, which is a worse trade than the scan.
    """
    hit: str | None = None
    for mark in marks:
        if float(seconds) >= float(mark["start"]) - 1e-6:
            hit = str(mark["title"])
    return hit


def chapter_atoms(marks: list[dict[str, Any]]) -> list[dict[str, int | str]]:
    """The same marks in ffmetadata units, and empty if any would be zero-length."""
    atoms: list[dict[str, int | str]] = []
    for mark in marks:
        start = int(round(float(mark["start"]) * TIMESCALE))
        end = int(round(float(mark["end"]) * TIMESCALE))
        if end <= start:
            continue
        atoms.append({"start": start, "end": end, "title": str(mark["title"])})
    return atoms


def ffmetadata(marks: list[dict[str, Any]], encoder: str = "slideshow") -> str:
    """The ``;FFMETADATA1`` document for `-map_metadata`.

    ffmetadata has no quoting for chapter titles: a newline or a stray ``=`` in the middle of a line
    is a parse error, and a title that survives into the file looking like a directive is worse. The
    control characters and the field separator are what the format cannot hold, so they are removed
    rather than escaped (`\\=` renders as a literal backslash in some builds).
    """
    atoms = chapter_atoms(marks)
    if not atoms:
        return ""
    lines = [";FFMETADATA1", f"encoder={encoder}"]
    for atom in atoms:
        lines += ["", "[CHAPTER]", "TIMEBASE=1/1000", f"START={atom['start']}", f"END={atom['end']}",
                  f"title={atom['title']}"]
    return "\n".join(lines) + "\n"


def _clean(value: str) -> str:
    """Strip what the metadata format cannot carry, and the surrounding whitespace."""
    return "".join(ch for ch in value if ch >= " " and ch != "\x7f").replace("=", "-").strip()
