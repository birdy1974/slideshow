"""B8 — the marker studio's rules, in the engine the render reads.

``src/beatStudio.ts`` is the twin of this file, and ``backend/tests/beats_studio.mjs`` runs the
TypeScript under node so the two can be compared marker for marker (``tests/test_beat_studio.py`` does the
comparing). The studio is the first thing that lets a person write into ``spec.beats``, which both
engines have read verbatim since the beat work shipped: ``next_beat()`` snaps an arrival to it,
``beat_punches()`` finds the punches inside a window, and ``renderer.detect_beats()`` fills it from
the music. So this file decides the marker list and nothing here re-decides it later — the render
reads what the studio wrote, which is the only way a marker you can see is a marker you get.

Two lists, because the engine reads one:

``beats``
    the markers that are **active**, in seconds from the start of the slide's own content (the same
    clock ``at`` / ``until`` are written on, i.e. after the lead-in).
``beatsOff``
    the markers the person switched off (stored camelCase, like every other key inside a collage
    spec; the accessor below is ``beats_off`` because this module is Python). They stay in the project so the strip can show them and
    switch them back on; the engines never see them.
"""
from __future__ import annotations

from typing import Any, Iterable

MAX_MARKERS = 1200
MARKER_EPS = 0.001
# A marker is not worth fighting for: below this the strip's clicks cannot tell them apart.
MIN_SPACING = 0.05


def _round3(value: float) -> float:
    return round(value, 3)


def clean_markers(values: Iterable[Any]) -> list[float]:
    """Merge, order, drop duplicates, clamp to what the engine will accept."""
    out: list[float] = []
    for value in (values if isinstance(values, (list, tuple)) else []):
        if isinstance(value, bool):
            continue
        try:
            v = float(value)
        except (TypeError, ValueError):
            continue
        if v != v or v in (float("inf"), float("-inf")):
            continue
        out.append(_round3(max(0.0, min(600.0, v))))
    out.sort()
    dedup = [v for i, v in enumerate(out) if i == 0 or v - out[i - 1] > MARKER_EPS]
    return dedup[:MAX_MARKERS]


def marker_sets(beats: Any, off: Any) -> tuple[list[float], list[float]]:
    """The two lists as the engine sees them: active first, and nothing that is also switched off.
    An off marker that reappears in ``beats`` (a hand-edited project, a merge of two lists) loses."""
    active = clean_markers(beats)
    inactive = [b for b in clean_markers(off) if not any(abs(b - a) <= MARKER_EPS for a in active)]
    return active, inactive


def nearest_index(marks: list[float], t: float) -> int:
    """The nearest marker to ``t``, or -1 when the list is empty."""
    best, best_gap = -1, float("inf")
    for i, b in enumerate(marks):
        gap = abs(b - t)
        if gap < best_gap:
            best, best_gap = i, gap
    return best


def add(beats: Any, off: Any, t: float, within: float = MIN_SPACING) -> tuple[list[float], list[float]]:
    """Add a marker at ``t`` — or, when the click lands within ``within`` of one that was switched
    off, switch that one back on instead of stacking a second marker on top of it."""
    try:
        v = float(t)
    except (TypeError, ValueError):
        return marker_sets(beats, off)
    if v != v or v < 0:
        return marker_sets(beats, off)
    time = _round3(min(600.0, v))
    on, quiet = marker_sets(beats, off)
    revived = next((b for b in quiet if abs(b - time) <= within), None)
    if revived is not None:
        return marker_sets(on + [revived], [b for b in quiet if b != revived])
    return marker_sets(on + [time], quiet)


def remove(beats: Any, off: Any, t: float, within: float = MIN_SPACING) -> tuple[list[float], list[float]]:
    """Take a marker out of the running without forgetting it: the studio's ✕ removes, the dot hides."""
    on, quiet = marker_sets(beats, off)
    try:
        want = float(t)
    except (TypeError, ValueError):
        return on, quiet
    i = nearest_index(on, want)
    if i < 0 or abs(on[i] - want) > within:
        return on, quiet
    return marker_sets([b for k, b in enumerate(on) if k != i], quiet)


def toggle(beats: Any, off: Any, t: float, within: float = MIN_SPACING) -> tuple[list[float], list[float]]:
    """Switch the marker nearest ``t`` between on and off."""
    on, quiet = marker_sets(beats, off)
    try:
        time = float(t)
    except (TypeError, ValueError):
        return on, quiet
    if time != time:
        return on, quiet
    hits = [i for i, b in enumerate(on) if abs(b - time) <= within]
    if hits:
        i = hits[0]
        return marker_sets([b for k, b in enumerate(on) if k != i], quiet + [on[i]])
    quiet_hits = [i for i, b in enumerate(quiet) if abs(b - time) <= within]
    if quiet_hits:
        i = quiet_hits[0]
        return marker_sets(on + [quiet[i]], [b for k, b in enumerate(quiet) if k != i])
    return on, quiet


def shift(beats: Any, off: Any, delta: float) -> tuple[list[float], list[float]]:
    """⌥-drag: move the whole set by ``delta``. A marker pushed off the front of the slide is
    dropped, not wrapped, because a negative beat would snap an arrival backwards to a moment before
    the slide exists."""
    try:
        d = float(delta)
    except (TypeError, ValueError):
        return marker_sets(beats, off)
    if d != d or d == 0:
        return marker_sets(beats, off)
    on, quiet = marker_sets(beats, off)
    return marker_sets([b + d for b in on if b + d >= 0.0], [b + d for b in quiet if b + d >= 0.0])


def beat_spacing(beats: Any) -> float | None:
    """One beat's length, from the markers: the median gap, which is the only answer that survives a
    person adding, hiding or offsetting markers by hand. ``None`` says there is no grid to read yet."""
    marks = clean_markers(beats)
    if len(marks) < 3:
        return None
    gaps = sorted(marks[i] - marks[i - 1] for i in range(1, len(marks)))
    mid = _round3(gaps[len(gaps) // 2])
    return mid if mid > MARKER_EPS else None


def bpm_from(beats: Any) -> float | None:
    """The tempo the markers imply."""
    gap = beat_spacing(beats)
    return None if gap is None else _round3(60.0 / gap)


def tap_run(taps: Any, now: Any, *, stale: float = 3.0, min_beat: float = 0.08,
            max_beat: float = 2.0) -> tuple[list[float], float | None]:
    """One tap of ``M``. A tap more than ``stale`` seconds after the last one starts a fresh run, and
    the beat is the median gap of the taps that still count — the same statistic :func:`beat_spacing`
    reads off the placed markers, so tapping and placing agree. Until three taps exist there is no gap
    to take a median of, and the answer is ``None``: one tap is a position, not a tempo. ``min_beat``
    / ``max_beat`` bound what counts as a tempo at all (30–750 BPM)."""
    try:
        moment = _round3(float(now))
    except (TypeError, ValueError):
        return [float("nan")], None
    kept = [float(t) for t in (taps if isinstance(taps, (list, tuple)) else []) if isinstance(t, (int, float)) and not isinstance(t, bool)]
    if moment != moment or moment < 0:
        return kept, beat_spacing(kept)
    if kept and moment - kept[-1] > stale:
        kept = []
    nxt = kept + [moment]
    gap = beat_spacing(nxt)
    return nxt, None if gap is None or gap < min_beat or gap > max_beat else gap


def fill(beats: Any, off: Any, *, from_s: float, beat: float, every: int, count: int,
         until: float) -> tuple[list[float], list[float]]:
    """Fill the grid: ``count`` markers every ``every`` beats from ``from_s`` (the offset the person put
    the first marker at). ``beat`` is one beat's length, so ``every: 4`` is one bar of four-four —
    named for the multiple rather than the bar, because the grid is measured in beats on both sides. ``until`` is the slide's own length, so a fill cannot invent timing the film
    never shows, and a marker the person already placed is not duplicated by the ``>MARKER_EPS`` in
    :func:`clean_markers`."""
    on, quiet = marker_sets(beats, off)
    try:
        start, step_len, limit = float(from_s), float(beat), float(until)
        per = max(1, int(round(float(every))))
        how_many = min(MAX_MARKERS, max(0, int(round(float(count)))))
    except (TypeError, ValueError):
        return on, quiet
    if start != start or step_len != step_len or limit != limit or start < 0 or step_len <= 0:
        return on, quiet
    step = step_len * per
    added = []
    for k in range(how_many):
        t = _round3(start + step * k)
        if t > limit:
            break
        added.append(t)
    return marker_sets(on + added, quiet)


def markers_for_spec(beats: Any, off: Any) -> dict[str, Any]:
    """The studio's one write: both lists, in the shape the project file stores — ``beatsOff``
    camelCase, because every key inside a collage spec is, on both sides. No ``beatsOff`` key at all
    when nothing is switched off, so a project the studio never touched is stored exactly as it was
    before the feature existed."""
    on, quiet = marker_sets(beats, off)
    return {"beats": on, "beatsOff": quiet} if quiet else {"beats": on}
