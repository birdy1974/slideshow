"""The collage engines must agree: src/collageCore.ts (editor preview) and
backend/app/collage.py (the FFmpeg render) turn the same collage spec into
the same placements and the same per-photo motion, value for value.

Python writes the cases (specs x aspects x times), Node evaluates the TS twin
on them (tests/collage_twin.mjs), and this test compares every number with a
tolerance far below anything visible on screen.
"""
from __future__ import annotations

import json
import re
import unittest
import subprocess
import sys
from pathlib import Path


from app.collage_reveal import REVEALS, REVEAL_LENGTH  # noqa: E402
from app.collage import (BRIDGE, GEOM, LOOK_ENTRANCE, base_duration,  # noqa: E402
                         entrance_length, exit_fly_length)
from app.collage import (
    COLLAGE_TEMPLATES,
    ENTRANCE_LENGTH,
    MAX_COLLAGE_PHOTOS,
    base_duration,
    camera_filter,
    camera_state,
    camera_supersample,
    exit_mode,
    exit_offset,
    exit_schedule_mode,
    exit_total,
    base_duration,
    photo_anim,
    photo_look_anim,
    photo_look_state,
    photo_motion,
    photo_motion_duration,
    photo_move,
    photo_turn_to,
    motion_spin,
    beat_punches,
    free_from_displayed,
    bg_blur_radius,
    collage_duration,
    collage_graph,
    collage_template,
    hash01,
    ladder_buckets,
    mat_height,
    mat_line,
    normalize_collage,
    photo_frame,
    photo_delay,
    photo_size,
    photo_start,
    photo_window,
    last_photo_gone,
    quantise_seconds,
    photo_at,
    photo_until,
    exit_start,
    push_depth,
    arrangement_slots,
    exit_fly_length,
    photo_state,
    pin_anchor,
    placements,
)



def _ae(got, want, tol: float = 1e-9) -> bool:
    """Approximate equality for scalars or flat sequences — a plain-stdlib
    stand-in for pytest's approx, so these tests run under unittest
    discovery (the CI harness) with no pytest dependency."""
    if isinstance(want, (list, tuple)):
        return len(got) == len(want) and all(
            abs(float(g) - float(w)) <= tol for g, w in zip(got, want))
    return abs(float(got) - float(want)) <= tol

DRIVER = Path(__file__).resolve().parent / "collage_twin.mjs"
TOL = 1e-9


def _run_node(cases: dict) -> list:
    proc = subprocess.run(
        ["node", "--experimental-strip-types", str(DRIVER)],
        input=json.dumps(cases), capture_output=True, text=True, timeout=120,
        cwd=Path(__file__).resolve().parent,
    )
    if proc.returncode != 0:
        raise AssertionError(f"collage twin driver failed:\n{proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


_CSS_FILTER = re.compile(r"(brightness|saturate|hue-rotate|invert)\(([^)]*)\)")


def _css_filter_parts(value: str) -> list[tuple[str, float]]:
    """The preview's CSS filter string as (name, number) pairs, in the order
    the browser will apply them."""
    out: list[tuple[str, float]] = []
    for name, arg in _CSS_FILTER.findall(value or ""):
        out.append((name, float(arg.strip().removesuffix("deg"))))
    return out


def _spec(layout: str, animation: str, shape: str, count: int, seed: int,
          delays: list | None = None, hold: float | None = None, sizes: list | None = None,
          depth: bool = False, beat_sync: bool = False, beats: list | None = None,
          exit: str | None = None, camera: str | None = None,
          template: str | None = None, frame: dict | None = None, frames: list | None = None) -> dict:
    photos = []
    for k in range(count):
        p = {"path": f"/photos/p{k}.jpg", "name": f"p{k}.jpg"}
        if delays is not None and k < len(delays) and delays[k] is not None:
            p["delay"] = delays[k]
        if sizes is not None and k < len(sizes) and sizes[k] is not None:
            p["size"] = sizes[k]
        if frames is not None and k < len(frames) and frames[k] is not None:
            p["frame"] = frames[k]
        photos.append(p)
    spec = {"photos": photos, "layout": layout, "animation": animation, "shape": shape, "seed": seed}
    if template is not None:
        spec["template"] = template
    if frame is not None:
        spec["frame"] = frame
    if hold is not None:
        spec["hold"] = hold
    if depth:
        spec["depth"] = True
    if exit is not None:
        spec["exit"] = exit
    if camera is not None:
        spec["camera"] = camera
    if beat_sync:
        spec["beatSync"] = True
        if beats is not None:
            spec["beats"] = beats
    return spec


def _cases() -> list[dict]:
    cases = []
    times = [0.0, 0.15, 0.31, 0.5, 0.7, 1.0, 1.37, 2.0, 3.5]
    idx = 0
    for layout in ("stack", "grid", "scatter", "filmstrip", "fan", "masonry"):
        for animation in ("drop", "pop", "swing", "flip", "none"):
            for shape in ("4:3", "square", "3:4"):
                for count, seed in ((1, 1), (3, 7), (6, 42), (10, 2026)):
                    idx += 1
                    hold = [None, 2, 0.5, 4.25][idx % 4]
                    cases.append({
                        "id": f"{layout}-{animation}-{shape}-n{count}",
                        "spec": _spec(layout, animation, shape, count, seed, hold=hold),
                        "aspect": 16 / 9,
                        "leadIn": 0.5 if idx % 2 else 0.0,
                        "times": times,
                        "hashArgs": [seed, count, 29],
                        "matW": 34,
                    })
    # portrait and square frames too — the layout maths is aspect-aware
    for aspect in (4 / 3, 1.0, 9 / 16):
        cases.append({
            "id": f"stack-drop-4:3-n5-a{aspect:.3f}",
            "spec": _spec("stack", "drop", "4:3", 5, 3),
            "aspect": aspect, "leadIn": 0.0, "times": times, "hashArgs": [3, 5, 11], "matW": 30,
        })
    # explicit per-photo delays: the appearance rhythm the user sets, and the
    # slide duration that follows from it
    cases.append({
        "id": "timed-stack-drop",
        "spec": _spec("stack", "drop", "4:3", 5, 9, delays=[0.2, 1.0, 0.4, 2.5, 0.1], hold=3),
        "aspect": 16 / 9, "leadIn": 0.7, "times": [0.0, 0.3, 1.4, 4.2, 6.6, 8.8],
        "hashArgs": [9, 5, 11], "matW": 34,
    })
    cases.append({
        "id": "timed-mixed-defaults",
        "spec": _spec("grid", "pop", "square", 4, 5, delays=[None, 0.8, None, 0.05], hold=0),
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.15, 1.2, 1.8, 2.6],
        "hashArgs": [5, 4, 11], "matW": 30,
    })
    cases.append({
        "id": "timed-swing-hold",
        "spec": _spec("scatter", "swing", "3:4", 3, 2, delays=[0.5, 0.5, 0.5], hold=1.5),
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.6, 1.5, 3.0, 4.5],
        "hashArgs": [2, 3, 11], "matW": 30,
    })
    # per-photo sizes: bigger photos overlap their neighbours (junk values
    # must fall back to 1 identically in both engines)
    cases.append({
        "id": "sized-scatter-drop",
        "spec": _spec("scatter", "drop", "4:3", 6, 77, sizes=[1.2, 0.6, None, 1.5, 0.5, True]),
        "aspect": 16 / 9, "leadIn": 0.3, "times": [0.0, 0.5, 1.3, 2.8],
        "hashArgs": [77, 6, 29], "matW": 34,
    })
    cases.append({
        "id": "sized-stack-grid",
        "spec": _spec("grid", "pop", "square", 4, 8, sizes=[0.5, 3.0, 1.0, "1.25"], hold=1),
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.4, 1.6],
        "hashArgs": [8, 4, 29], "matW": 30,
    })
    # depth push-back: earlier photos shrink and dim as later ones land
    # (and swing/none ignore the flag — nothing to push)
    for anim in ("drop", "pop", "swing", "none"):
        cases.append({
            "id": f"depth-{anim}",
            "spec": _spec("stack", anim, "4:3", 5, 4, delays=[0.1, 0.6, 0.2, 0.9, 0.3], hold=2, depth=True),
            "aspect": 16 / 9, "leadIn": 0.5,
            "times": [0.0, 0.3, 0.75, 1.3, 1.9, 2.7, 4.4],
            "hashArgs": [4, 5, 11], "matW": 34,
        })
    cases.append({
        "id": "depth-pop-sized",
        "spec": _spec("fan", "pop", "square", 6, 11, delays=[0.4, 0.4, 0.4, 0.4, 0.4, 0.4], sizes=[1.5, 0.6, 1, 1.2, 0.8, 1], hold=1, depth=True),
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.6, 1.4, 2.2, 3.1],
        "hashArgs": [11, 6, 11], "matW": 30,
    })
    # beat sync: nominal starts roll forward to the next stored beat; several
    # photos may share a beat, and a beat list that runs out keeps nominal
    for layout in ("honeycomb", "zigzag", "arc", "photowall", "booth", "silhouette", "cube"):
        cases.append({
            "id": f"{layout}-none-4:3-n6",
            "spec": _spec(layout, "none", "4:3", 6, 11),
            "aspect": 16 / 9, "leadIn": 0.0, "times": times, "hashArgs": [11, 6, 29], "matW": 28,
        })
    for animation in ("fade", "slide", "rise", "tumble", "zoom", "fold", "glitch", "ink", "brush"):
        cases.append({
            "id": f"grid-{animation}-4:3-n4",
            "spec": _spec("grid", animation, "4:3", 4, 5, hold=2),
            "aspect": 16 / 9, "leadIn": 0.3, "times": times, "hashArgs": [5, 4, 11], "matW": 30,
        })
    kb = _spec("grid", "drop", "4:3", 4, 8, delays=[0.2, 0.4, 0.4, 0.4], hold=3)
    kb["kenBurns"] = True
    kb["sway"] = True
    cases.append({
        "id": "kenburns-sway",
        "spec": kb,
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.4, 1.2, 2.5, 4.0, 6.0],
        "hashArgs": [8, 4, 11], "matW": 30,
    })
    cases.append({
        "id": "beats-drop",
        "spec": _spec("masonry", "drop", "4:3", 4, 5, delays=[0.15, 0.2, 2.0, 0.1], hold=1.5, beat_sync=True, beats=[0.4, 0.8, 1.6, 2.4, 3.2]),
        "aspect": 16 / 9, "leadIn": 0.25,
        "times": [0.0, 0.4, 0.8, 1.65, 2.45, 3.3, 4.5],
        "hashArgs": [5, 4, 11], "matW": 30,
    })
    cases.append({
        "id": "beats-shared-and-exhausted",
        "spec": _spec("filmstrip", "pop", "square", 5, 3, delays=[0.1, 0.2, 0.15, 0.3, 0.2], hold=1, beat_sync=True, beats=[0.5, 1.0]),
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.55, 1.05, 1.8],
        "hashArgs": [3, 5, 11], "matW": 30,
    })
    cases.append({
        "id": "beats-ignored-without-flag",
        "spec": _spec("grid", "drop", "4:3", 3, 6, delays=[0.15, 0.2, 0.2], hold=1, beat_sync=False, beats=[1.0, 2.0, 3.0]),
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.5, 1.05],
        "hashArgs": [6, 3, 11], "matW": 30,
    })
    # exits: the photos leave after the hold — every entrance × every exit
    # every mode in the list the chips build from, so a mode cannot be added to
    # the UI and left out of a validator again (see test_collage_normalize.py)
    for exit_mode_name in ("sweep", "deal", "shuffle", "fade"):
        for animation in ("drop", "pop", "none", "flip"):
            cases.append({
                "id": f"exit-{exit_mode_name}-{animation}",
                "spec": _spec("stack", animation, "4:3", 5, 9, delays=[0.15, 0.5, 0.4, 0.7, 0.3], hold=2,
                              exit=exit_mode_name),
                "aspect": 16 / 9, "leadIn": 0.5,
                "times": [0.0, 0.8, 2.5, 4.2, 4.6, 5.0, 5.6, 6.2, 7.0],
                "hashArgs": [9, 5, 71], "matW": 34,
            })
    # sweep direction depends on the placement → exercise other aspects
    cases.append({
        "id": "exit-sweep-portrait",
        "spec": _spec("fan", "drop", "3:4", 4, 3, delays=[0.2, 0.3, 0.2, 0.3], hold=1, exit="sweep"),
        "aspect": 9 / 16, "leadIn": 0.0, "times": [0.0, 1.5, 3.0, 3.6, 4.2],
        "hashArgs": [3, 4, 71], "matW": 30,
    })
    # arrangement slots: photos moved to other spots of the layout, sizes stay with the photo
    slotted = _spec("grid", "drop", "4:3", 4, 4, delays=[0.15, 0.3, 0.3, 0.3], hold=1.5, exit="sweep")
    for i, slot in enumerate([3, 1, 0, 2]):
        slotted["photos"][i]["slot"] = slot
    slotted["photos"][1]["size"] = 1.5
    cases.append({
        "id": "arrangement-slots-exit-slow",
        "spec": {**slotted, "exitSpeed": 0.5},
        "aspect": 16 / 9, "leadIn": 0.2, "times": [0.0, 0.8, 1.6, 2.4, 3.2, 4.0],
        "hashArgs": [4, 4, 37], "matW": 30,
    })
    # exit speed fast on a deal exit
    cases.append({
        "id": "exit-deal-fast",
        "spec": {**_spec("stack", "pop", "3:4", 3, 6, delays=[0.2, 0.2, 0.25], hold=1, exit="deal"), "exitSpeed": 2.5},
        "aspect": 9 / 16, "leadIn": 0.0, "times": [0.0, 0.5, 1.2, 1.8, 2.3],
        "hashArgs": [6, 3, 71], "matW": 30,
    })
    # Per-photo lanes: one photo enters, moves or leaves on its own while the
    # rest of the collage keeps the shared choreography.
    mixed_in = _spec("grid", "fade", "4:3", 4, 11, delays=[0.2, 0.25, 0.25, 0.25], hold=1.5)
    mixed_in["photos"][1]["anim"] = "swing"       # hangs from a pin, 2 s entrance
    mixed_in["photos"][2]["anim"] = "tumble"
    mixed_in["photos"][3]["anim"] = "none"        # already there from frame one
    cases.append({
        "id": "lanes-mixed-entrance",
        "spec": mixed_in,
        "aspect": 16 / 9, "leadIn": 0.4,
        "times": [0.0, 0.4, 0.9, 1.4, 2.0, 2.6, 3.4, 4.4],
        "hashArgs": [11, 4, 29], "matW": 30,
    })
    mixed_out = _spec("stack", "drop", "4:3", 4, 9, delays=[0.2, 0.3, 0.3, 0.3], hold=2, exit="sweep")
    mixed_out["photos"][0]["exit"] = "none"       # stays on screen to the end
    mixed_out["photos"][2]["exit"] = "deal"       # leaves its own way, earlier
    cases.append({
        "id": "lanes-mixed-exit",
        "spec": mixed_out,
        "aspect": 16 / 9, "leadIn": 0.5,
        "times": [0.0, 1.0, 3.0, 3.9, 4.2, 4.5, 4.9, 5.4],
        "hashArgs": [9, 4, 71], "matW": 34,
    })
    # A departure that *names* an arrival: the mirrored curve, its alpha ramp and its
    # mask have to be the same number in the editor's engine as in the render's, for
    # every kind of animation that can leave — a mask reveal, a mover, a bridged name
    # and the photo's own entrance. The times below are computed from the same two
    # helpers so they cannot drift out of the exit window when the lengths change.
    mirror_out = _spec("grid", "drop", "4:3", 4, 31, delays=[0.2, 0.3, 0.3, 0.3], hold=1.2,
                       exit="iris")
    mirror_out["photos"][1]["exit"] = "rise"
    mirror_out["photos"][2]["exit"] = "slideleft"
    mirror_out["photos"][3]["exit"] = "reverse"
    mirror_out["photos"][2]["animSpeed"] = 1.5      # the mirrored exit ignores it; the arrival does not
    m_spec = normalize_collage({"collage": mirror_out})
    m_base, m_dur = base_duration(m_spec), collage_duration(m_spec)
    m_span = m_dur - m_base
    cases.append({
        "id": "lanes-mirror-exit",
        "spec": mirror_out,
        "aspect": 16 / 9, "leadIn": 0.25,
        "times": [0.0, m_base - 0.05, m_base + 0.001, m_base + m_span * 0.25,
                  m_base + m_span * 0.5, m_base + m_span * 0.75, m_base + m_span * 0.99, m_dur],
        "hashArgs": [31, 4, 61], "matW": 30,
    })
    # No collage exit at all, but one photo leaves on its own: the schedule
    # falls back to that photo's mode so the stagger is still defined.
    solo_out = _spec("scatter", "pop", "square", 3, 5, delays=[0.25, 0.3, 0.3], hold=1.75)
    solo_out["photos"][1]["exit"] = "shuffle"
    cases.append({
        "id": "lanes-exit-override-only",
        "spec": solo_out,
        "aspect": 1.0, "leadIn": 0.0, "times": [0.0, 0.9, 2.4, 2.9, 3.4],
        "hashArgs": [5, 3, 73], "matW": 30,
    })
    # The while lane: every motion, at different strengths, on one collage.
    moving = _spec("grid", "pop", "4:3", 5, 21, delays=[0.2, 0.2, 0.2, 0.2, 0.2], hold=2.5)
    for i, (mo, amt) in enumerate([("drift", None), ("float", 1.75), ("orbit", 0.5),
                                   ("shake", 2.0), ("sway", 1.25)]):
        moving["photos"][i]["motion"] = mo
        if amt is not None:
            moving["photos"][i]["motionAmount"] = amt
    cases.append({
        "id": "lanes-motions",
        "spec": moving,
        "aspect": 16 / 9, "leadIn": 0.25,
        "times": [0.0, 0.6, 1.2, 1.6, 2.2, 3.0, 4.1, 5.5],
        "hashArgs": [21, 5, 81], "matW": 30,
    })
    # Motions stack with the collage-wide Ken Burns, sway and depth push.
    stacked = _spec("masonry", "drop", "3:4", 4, 33, delays=[0.3, 0.3, 0.3, 0.3], hold=2, depth=True)
    stacked["kenBurns"] = True
    stacked["sway"] = True
    stacked["photos"][0]["motion"] = "float"
    stacked["photos"][1]["motion"] = "orbit"
    stacked["photos"][1]["motionAmount"] = 0.75
    stacked["photos"][2]["motion"] = "shake"
    stacked["photos"][3]["anim"] = "swing"
    stacked["photos"][3]["motion"] = "sway"
    cases.append({
        "id": "lanes-motions-stacked",
        "spec": stacked,
        "aspect": 4 / 3, "leadIn": 0.0,
        "times": [0.0, 0.55, 1.1, 1.9, 2.8, 4.0, 5.2],
        "hashArgs": [33, 4, 83], "matW": 26,
    })
    # A motion plus an exit plus a per-photo entrance: the three lanes at once.
    all_three = _spec("fan", "fade", "4:3", 3, 8, delays=[0.2, 0.4, 0.4], hold=1.5, exit="deal")
    all_three["photos"][0]["anim"] = "tumble"
    all_three["photos"][0]["motion"] = "drift"
    all_three["photos"][1]["exit"] = "sweep"
    all_three["photos"][1]["motion"] = "shake"
    all_three["photos"][2]["exit"] = "none"
    all_three["photos"][2]["motion"] = "sway"
    all_three["photos"][2]["motionAmount"] = 0.4
    cases.append({
        "id": "lanes-all-three",
        "spec": all_three,
        "aspect": 16 / 9, "leadIn": 0.3,
        "times": [0.0, 0.7, 1.5, 2.3, 3.1, 3.8, 4.6],
        "hashArgs": [8, 3, 85], "matW": 30,
    })
    # Junk in the new fields has to be dropped or clamped the same way on both
    # sides: an unknown entrance inherits, an unknown motion does nothing, and
    # a silly strength lands on the clamp.
    junk = _spec("grid", "drop", "4:3", 3, 4, delays=[0.2, 0.2, 0.2], hold=1.5, exit="sweep")
    junk["photos"][0].update({"anim": "nope", "motion": "spin", "motionAmount": 99, "exit": "explode"})
    junk["photos"][1].update({"anim": None, "motion": "float", "motionAmount": 0.0})
    junk["photos"][2].update({"motion": "orbit", "motionAmount": -3, "exit": "none"})
    cases.append({
        "id": "lanes-junk-overrides",
        "spec": junk,
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.8, 1.6, 2.4, 3.2],
        "hashArgs": [4, 3, 81], "matW": 30,
    })
    # The scale motions: they ride the size ladder, so the twin's scale at
    # every moment is what the render has to hold. 'beat' reads the stored
    # beat times in the slide's own hold clock.
    scaling = _spec("grid", "pop", "4:3", 4, 17, delays=[0.2, 0.2, 0.2, 0.2], hold=3)
    scaling["beats"] = [0.6, 1.1, 1.6, 2.1, 2.6, 3.1, 3.6]
    scaling["photos"][0]["motion"] = "breathe"
    scaling["photos"][1]["motion"] = "pulse"
    scaling["photos"][1]["motionAmount"] = 1.5
    scaling["photos"][2]["motion"] = "beat"
    scaling["photos"][3]["motion"] = "beat"
    scaling["photos"][3]["motionAmount"] = 0.5
    cases.append({
        "id": "lanes-scale-motions",
        "spec": scaling,
        "aspect": 16 / 9, "leadIn": 0.5,
        "times": [0.0, 0.7, 1.15, 1.7, 2.4, 3.3, 4.6],
        "hashArgs": [17, 4, 83], "matW": 30,
        "punchWindow": [0.5, 4.5],
    })
    # The animated looks: one drains to black & white, one blooms into colour,
    # one flickers as it lands.
    looked = _spec("scatter", "drop", "4:3", 3, 29, delays=[0.25, 0.3, 0.3], hold=2.5)
    looked["photos"][0]["lookAnim"] = "toBw"
    looked["photos"][1]["lookAnim"] = "toColor"
    looked["photos"][2]["lookAnim"] = "flicker"
    cases.append({
        "id": "lanes-looks",
        "spec": looked,
        "aspect": 16 / 9, "leadIn": 0.0,
        "times": [0.0, 0.2, 0.55, 0.9, 1.6, 2.6, 3.9],
        "hashArgs": [29, 3, 87], "matW": 30,
    })
    # A long, fast track: more beats than one photo may carry, so both engines
    # have to thin the list to the same subset.
    thinned = _spec("stack", "fade", "4:3", 2, 12, delays=[0.2, 0.2], hold=6)
    thinned["beats"] = [round(0.25 + k * 0.18, 3) for k in range(60)]
    thinned["photos"][1]["motion"] = "beat"
    cases.append({
        "id": "lanes-beat-thinning",
        "spec": thinned,
        "aspect": 16 / 9, "leadIn": 0.25,
        "times": [0.0, 1.0, 2.5, 4.0, 5.5, 6.6],
        "hashArgs": [12, 2, 81], "matW": 34,
        "punchWindow": [0.4, 6.6],
    })
    # Everything at once: a scaling motion, an animated look, Ken Burns, the
    # depth push and its own entrance — all additive on one photo.
    piled = _spec("masonry", "drop", "3:4", 3, 41, delays=[0.3, 0.3, 0.3], hold=2.5, depth=True)
    piled["kenBurns"] = True
    piled["photos"][0]["motion"] = "breathe"
    piled["photos"][0]["lookAnim"] = "toBw"
    piled["photos"][1]["anim"] = "swing"
    piled["photos"][1]["motion"] = "pulse"
    piled["photos"][1]["lookAnim"] = "flicker"
    piled["photos"][2]["lookAnim"] = "toColor"
    piled["photos"][2]["exit"] = "none"
    cases.append({
        "id": "lanes-scale-look-stacked",
        "spec": piled,
        "aspect": 4 / 3, "leadIn": 0.0,
        "times": [0.0, 0.4, 1.0, 1.8, 2.9, 4.2, 5.4],
        "hashArgs": [41, 3, 89], "matW": 26,
    })
    # Junk in the look lane has to be dropped the same way on both sides.
    junk_look = _spec("grid", "pop", "4:3", 2, 6, delays=[0.2, 0.2], hold=1.5)
    junk_look["photos"][0]["lookAnim"] = "sepia"
    junk_look["photos"][0]["motion"] = "breathe"
    junk_look["photos"][1]["lookAnim"] = "toBw"
    junk_look["photos"][1]["motion"] = "nope"
    cases.append({
        "id": "lanes-look-junk",
        "spec": junk_look,
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.6, 1.2, 2.0],
        "hashArgs": [6, 2, 87], "matW": 30,
    })
    # A motion with a target the user picked: where it travels to, what angle
    # it turns to, and how long each of them takes.
    targeted = _spec("free", "fade", "4:3", 4, 23, delays=[0.2, 0.25, 0.3, 0.35], hold=3)
    targeted["photos"][0].update({"motion": "move", "moveX": 18, "moveY": -9, "motionDuration": 1.4})
    targeted["photos"][1].update({"motion": "turn", "turnTo": -40, "motionDuration": 1})
    targeted["photos"][2].update({"motion": "spin", "motionAmount": 1.5})
    targeted["photos"][3].update({"motion": "move", "moveX": 900, "moveY": -900,
                                  "turnTo": 720, "motionDuration": 99})
    cases.append({
        "id": "lanes-target-motions",
        "spec": targeted,
        "aspect": 16 / 9, "leadIn": 0.5,
        "times": [0.0, 0.9, 1.5, 2.2, 3.1, 4.4, 5.9],
        "hashArgs": [23, 4, 81], "matW": 28,
    })
    # A duration on a LOOPING motion: it plays for that long and settles back to
    # rest, so it cannot freeze mid-bob.
    timed = _spec("scatter", "pop", "16:9", 3, 31, delays=[0.2, 0.2, 0.2], hold=4)
    timed["photos"][0].update({"motion": "float", "motionDuration": 1.2})
    timed["photos"][1].update({"motion": "pulse", "motionDuration": 0.8, "motionAmount": 2})
    timed["photos"][2].update({"motion": "orbit", "motionDuration": 6})
    timed["beats"] = [0.4, 0.9, 1.4, 1.9, 2.4, 2.9, 3.4, 3.9]
    cases.append({
        "id": "lanes-motion-duration",
        "spec": timed,
        "aspect": 16 / 9, "leadIn": 0.25,
        "times": [0.0, 0.7, 1.3, 1.9, 2.6, 3.4, 4.9, 6.2],
        "hashArgs": [31, 3, 83], "matW": 24,
        "punchWindow": [0.5, 6.0],
    })
    # The colour-flipping looks: a hard negative that develops out, and a slow
    # turn of the colour wheel.
    flipped = _spec("grid", "swing", "square", 3, 37, delays=[0.2, 0.3, 0.4], hold=2)
    flipped["photos"][0]["lookAnim"] = "invert"
    flipped["photos"][1]["lookAnim"] = "hueFlip"
    flipped["photos"][2].update({"lookAnim": "invert", "anim": "none"})
    cases.append({
        "id": "lanes-flip-looks",
        "spec": flipped,
        "aspect": 1, "leadIn": 0.0,
        "times": [0.0, 0.3, 0.9, 1.5, 2.4, 3.6, 5.0],
        "hashArgs": [37, 3, 87], "matW": 30,
    })
    # A fade-out exit: it spends its whole fly fading where it stands, while its
    # neighbours sweep out and one stays to the end.
    fading = _spec("stack", "drop", "3:4", 3, 43, delays=[0.25, 0.25, 0.25], hold=2)
    fading["photos"][0]["exit"] = "fade"
    fading["photos"][1]["exit"] = "sweep"
    fading["photos"][2]["exit"] = "none"
    cases.append({
        "id": "lanes-exit-fade",
        "spec": fading,
        "aspect": 16 / 9, "leadIn": 0.5,
        "times": [0.0, 1.2, 2.6, 3.2, 3.7, 4.3, 5.1],
        "hashArgs": [43, 3, 71], "matW": 26,
    })
    # A whole collage that fades out, at half speed and in reverse order.
    fading_all = _spec("masonry", "fade", "4:3", 4, 51, delays=[0.2, 0.2, 0.2, 0.2], hold=1.5)
    fading_all["exit"] = "fade"
    fading_all["exitSpeed"] = 0.5
    fading_all["exitReverse"] = True
    cases.append({
        "id": "lanes-exit-fade-all",
        "spec": fading_all,
        "aspect": 4 / 3, "leadIn": 0.0,
        "times": [0.0, 0.8, 1.6, 2.2, 2.9, 3.6],
        "hashArgs": [51, 4, 73], "matW": 22,
    })
    # Junk in the new fields has to be dropped or clamped the same way.
    junk_target = _spec("grid", "pop", "4:3", 2, 8, delays=[0.2, 0.2], hold=1.5)
    junk_target["photos"][0].update({"motion": "move", "moveX": "far", "moveY": None,
                                     "motionDuration": -3, "turnTo": True})
    junk_target["photos"][1].update({"motion": "teleport", "turnTo": "45",
                                     "motionDuration": "2", "lookAnim": "negative"})
    cases.append({
        "id": "lanes-target-junk",
        "spec": junk_target,
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.5, 1.1, 2.0],
        "hashArgs": [8, 2, 81], "matW": 30,
    })
    # virtual cameras over the composed scene
    for camera in ("pan", "zoom", "telescope", "droste"):
        cases.append({
            "id": f"camera-{camera}",
            "spec": _spec("masonry", "pop", "4:3", 5, 5, delays=[0.15, 0.4, 0.3, 0.5, 0.2], hold=2, camera=camera),
            "aspect": 16 / 9, "leadIn": 0.5,
            "times": [0.0, 0.6, 1.7, 3.0, 4.4, 5.8, 7.0],
            "hashArgs": [5, 5, 11], "matW": 30, "camera": camera,
        })
    cases.append({
        "id": "camera-zoom-exit",
        "spec": _spec("grid", "drop", "square", 3, 2, delays=[0.15, 0.3, 0.3], hold=1.5, camera="zoom", exit="deal"),
        "aspect": 16 / 9, "leadIn": 0.25, "times": [0.0, 1.0, 2.5, 3.4, 4.0, 4.6],
        "hashArgs": [2, 3, 11], "matW": 30, "camera": "zoom",
    })
    # per-photo shape overrides: each mat follows its own shape while the
    # collage-wide shape stays the default for the rest. 'native' has no
    # measured ratios in the twin, so both engines fall back to 4:3 for it.
    per_shape = _spec("masonry", "drop", "16:9", 4, 9, delays=[0.2, 0.2, 0.2, 0.2], hold=1)
    per_shape["photos"][0]["shape"] = "9:16"
    per_shape["photos"][1]["shape"] = "square"
    per_shape["photos"][2]["shape"] = "native"
    cases.append({
        "id": "per-photo-shapes-masonry",
        "spec": per_shape,
        "aspect": 16 / 9, "leadIn": 0.0, "times": times, "hashArgs": [9, 4, 41], "matW": 30,
    })
    per_shape_wall = _spec("photowall", "pop", "4:3", 5, 4, delays=[0.15, 0.15, 0.15, 0.15, 0.15], hold=1)
    per_shape_wall["photos"][0]["shape"] = "3:4"
    per_shape_wall["photos"][3]["shape"] = "16:9"
    cases.append({
        "id": "per-photo-shapes-photowall",
        "spec": per_shape_wall,
        "aspect": 16 / 9, "leadIn": 0.0, "times": times, "hashArgs": [4, 5, 11], "matW": 30,
    })
    single_native = _spec("masonry", "none", "4:3", 1, 1)
    single_native["photos"][0]["shape"] = "native"
    cases.append({
        "id": "per-photo-shapes-single-native",
        "spec": single_native,
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 0.5, 1.0], "hashArgs": [1, 1, 41], "matW": 30,
    })
    # reversed exit order: the last (top) photo leaves first
    for mode in ("sweep", "deal", "shuffle", "fade"):
        rev = _spec("stack", "drop", "4:3", 4, 6, delays=[0.2, 0.2, 0.2, 0.2], hold=1, exit=mode)
        rev["exitReverse"] = True
        cases.append({
            "id": f"exit-reverse-{mode}",
            "spec": rev,
            "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 1.5, 2.0, 2.4, 2.8, 3.4],
            "hashArgs": [6, 4, 71], "matW": 30,
        })
    # entrance speed as a parameter: the multiplier has to reach every part of an
    # arrival at once — the sweep, the alpha ramp, a pendulum measured in raw
    # seconds, and the size ladder's sampling window. Half and double of it, on
    # the collage and on one photo inside it, because a speed that only scaled the
    # preview would be a slider that lies about the MP4.
    for mult in (2.0, 0.5):
        for kind in ("drop", "swing", "pop", "brush", "wipeUp", "mosaicOut", "cube", "boomerang", "sling"):
            base = _spec("stack", kind, "4:3", 3, 5, delays=[0.0, 0.3, 0.6], hold=1)
            length = base and {"drop": 0.55, "swing": 2.0, "pop": 0.5, "brush": 0.5,
                              "wipeUp": 0.5, "mosaicOut": 0.75, "cube": 0.5,
                              "boomerang": 0.7, "sling": 0.55}[kind] / mult
            times = [0.0] + [round(length * f, 3) for f in (0.25, 0.5, 0.8)] + [length, length + 0.3, 2.6]
            cases.append({"id": f"speed{mult}-{kind}", "spec": {**base, "animSpeed": mult},
                          "aspect": 16 / 9, "leadIn": 0.0, "times": times,
                          "hashArgs": [2, 9, 3], "matW": 30})
        mixed = _spec("stack", "drop", "4:3", 4, 11, delays=[0.0, 0.3, 0.6, 0.9], hold=1)
        mixed["photos"] = [dict(x, animSpeed=(2.0 if k % 2 else None)) for k, x in enumerate(mixed["photos"])]
        mixed["photos"][1]["anim"] = "iris"
        mixed["photos"][2]["anim"] = "thread"
        cases.append({"id": f"speed{mult}-per-photo", "spec": {**mixed, "animSpeed": 1.5},
                      "aspect": 16 / 9, "leadIn": 0.0,
                      "times": [0.0, 0.15, 0.3, 0.55, 0.9, 1.4, 2.2, 3.1], "hashArgs": [4, 2, 6], "matW": 30})
    # mirrored exits: every arrival gets a departure by playing its own curves
    # backwards, so the states across the exit window are the ones to compare —
    # including the mask progress, which closes instead of fading, and a photo
    # that reverses while its neighbours sweep out.
    for kind in ("drop", "pop", "fade", "none", "wipeUp", "mosaicOut", "cube", "unfold", "spiral", "swing"):
        base = _spec("stack", kind, "4:3", 3, 5, delays=[0.0, 0.3, 0.6], hold=1.5, exit="reverse")
        te0 = base_duration(base)
        fly = exit_fly_length(base, 0)
        times = [0.0, te0 - 0.2, te0] + [round(te0 + fly * f, 3) for f in (0.2, 0.45, 0.7, 0.95)] + [te0 + fly, te0 + fly + 0.2]
        cases.append({"id": f"exit-reverse-{kind}", "spec": base, "aspect": 16 / 9, "leadIn": 0.0,
                      "times": times, "hashArgs": [3, 7, 2], "matW": 30})
    mixed = _spec("stack", "drop", "4:3", 4, 8, delays=[0.0, 0.25, 0.5, 0.75], hold=1.5, exit="sweep")
    mixed["photos"][1]["exit"] = "reverse"
    mixed["photos"][1]["anim"] = "clock"
    mixed["photos"][3]["exit"] = "reverse"
    mixed["photos"][3]["anim"] = "book"
    te0m = base_duration(mixed)
    cases.append({"id": "exit-reverse-mixed", "spec": mixed, "aspect": 16 / 9, "leadIn": 0.0,
                  "times": [0.0, te0m - 0.1, te0m, round(te0m + 0.15, 3), round(te0m + 0.3, 3),
                            round(te0m + 0.45, 3), round(te0m + 0.6, 3), te0m + 0.75],
                  "hashArgs": [5, 5, 5], "matW": 30})
    # the look-based entrances: eight ids that arrive as colour rather than as
    # motion. `photo_look_state` is the single place the preview's CSS string and
    # the render's hue/eq/negate chain read from, so these cases are the whole
    # parity proof for the family — and one of them also carries a "while" look,
    # because the two lanes have to multiply and add rather than fight.
    for kind in LOOK_ENTRANCE:
        length = LOOK_ENTRANCE[kind]["length"]
        times = [0.0] + [round(length * f, 3) for f in (0.2, 0.5, 0.8, 0.99)] + [length, length + 0.35, 2.4]
        base = _spec("stack", kind, "4:3", 3, 5, delays=[0.0, 0.3, 0.6], hold=1)
        cases.append({"id": f"look-{kind}", "spec": base, "aspect": 16 / 9, "leadIn": 0.0,
                      "times": times, "hashArgs": [9, 2, 4], "matW": 30})
    both = _spec("stack", "develop", "4:3", 3, 4, delays=[0.0, 0.3, 0.6], hold=1)
    both["lookAnim"] = "flicker"
    both["photos"][1]["lookAnim"] = "toColor"
    both["photos"][2]["lookAnim"] = "invert"
    cases.append({"id": "look-entrance-plus-while", "spec": both, "aspect": 16 / 9, "leadIn": 0.0,
                  "times": [0.0, 0.12, 0.3, 0.5, 0.75, 1.1, 1.6, 2.2], "hashArgs": [6, 6, 6], "matW": 30})
    # the paper family: twelve geometry entrances, compared at the moments a
    # hinge, a bow and an overshoot actually differ — the first frame (a size of
    # zero would show up here), the middle of the sweep, the settle, and at rest.
    for kind in GEOM:
        length = GEOM[kind]["length"]
        times = [0.0] + [round(length * f, 3) for f in (0.2, 0.45, 0.7, 0.95)] + [length, length + 0.4, 2.6]
        cases.append({"id": f"geom-{kind}", "spec": _spec("stack", kind, "4:3", 3, 5,
                                                           delays=[0.0, 0.3, 0.6], hold=1),
                      "aspect": 16 / 9, "leadIn": 0.0, "times": times,
                      "hashArgs": [7, 3, 4], "matW": 30})
        # depth push-back multiplies the scale of these too, so one row is
        # checked with it on: that is where a forgotten `push` would hide.
        deep = {**_spec("stack", kind, "4:3", 3, 5, delays=[0.0, 0.3, 0.6], hold=1), "depth": True}
        cases.append({"id": f"geom-{kind}-depth", "spec": deep, "aspect": 16 / 9, "leadIn": 0.0,
                      "times": times, "hashArgs": [7, 3, 4], "matW": 30})
    # the transition bridge: 41 names from FFmpeg's own `xfade` list, each of
    # which resolves to one animation this app already draws. The names are what a
    # spec stores, so the two engines have to resolve them to the same entrance,
    # the same length and the same state — a bridge that meant one thing to the
    # preview and another to the MP4 would be invisible in every other test.
    for name in BRIDGE:
        length = entrance_length({"animation": name, "photos": [{}]}, 0)
        times = [0.0, round(length * 0.35, 3), round(length * 0.8, 3), length, length + 0.5, 2.9]
        cases.append({"id": f"bridge-{name}",
                      "spec": _spec("stack", name, "4:3", 3, 4, delays=[0.0, 0.25, 0.5], hold=1),
                      "aspect": 16 / 9, "leadIn": 0.0, "times": times,
                      "hashArgs": [5, 4, 3], "matW": 30})
    # per-photo mask reveals: the sweep's progress is the one number the render's
    # mask ladder and the preview's CSS mask both sample, so every kind is
    # compared across its own entrance — and again mirrored, because `animDir`
    # flips the geometry on both sides of that sample.
    for kind in REVEALS:
        length = REVEAL_LENGTH[kind]
        times = [0.0] + [round(length * f, 3) for f in (0.15, 0.35, 0.5, 0.65, 0.85)] + [length, length + 0.35, 2.6]
        base = _spec("stack", kind, "4:3", 3, 5, delays=[0.0, 0.3, 0.6], hold=1)
        cases.append({"id": f"reveal-{kind}", "spec": base, "aspect": 16 / 9, "leadIn": 0.0,
                      "times": times, "hashArgs": [2, 3, 5], "matW": 30})
        cases.append({"id": f"reveal-{kind}-mirrored", "spec": {**base, "animDir": 1}, "aspect": 16 / 9,
                      "leadIn": 0.0, "times": times, "hashArgs": [2, 3, 5], "matW": 30})
    one_each = _spec("stack", "wipeUp", "4:3", 4, 7, delays=[0.0, 0.25, 0.5, 0.75], hold=1)
    one_each["photos"] = [dict(p, anim=REVEALS[k], animDir=k % 2) for k, p in enumerate(one_each["photos"])]
    cases.append({"id": "reveal-one-of-each", "spec": one_each, "aspect": 16 / 9, "leadIn": 0.0,
                  "times": [0.0, 0.2, 0.45, 0.7, 1.1, 1.6, 2.4], "hashArgs": [4, 4, 9], "matW": 30})
    # the editor's track→slide beat mapping, evaluated in the TS twin
    for i, mb in enumerate([
        {"beats": [0.0, 0.5, 1.0, 1.5, 2.0], "trackStart": 0.0, "trimStart": 0.0, "trimEnd": 0.0, "holdStart": 1.25},
        {"beats": [10.0, 10.5, 11.0, 11.5], "trackStart": 12.0, "trimStart": 10.0, "trimEnd": 11.4, "holdStart": 5.0},
        {"beats": [0.2, 3.0, "x", True, 7.5], "trackStart": 2.0, "trimStart": 0.5, "trimEnd": 0.0, "holdStart": 1.0},
    ]):
        cases.append({
            "id": f"map-beats-{i}",
            "spec": _spec("stack", "drop", "4:3", 1, 1),
            "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0], "hashArgs": [1, 1, 11], "matW": 30,
            "mapBeats": mb,
        })
    # templates: every slot table, with mats scaled down to fit their slot
    # boxes for tall (polaroid / portrait) and flat (16:9, no frame) mats,
    # fewer photos than slots, exactly the slots, and extra photos piled on
    # with the seeded offsets — on wide and portrait frames
    template_ids = [t["id"] for t in COLLAGE_TEMPLATES]
    frames = [None, {"shape": "none"}, {"shape": "polaroid", "width": 6},
              {"shape": "rounded", "width": 2.5, "radius": 20}, {"shape": "circle", "width": 0}]
    for ti, tid in enumerate(template_ids):
        for shape in ("4:3", "square", "3:4", "16:9", "9:16"):
            slots = len(collage_template(tid)["slots"])
            for count in (max(1, slots - 1), slots, slots + 3):
                fr = frames[(ti + count) % len(frames)]
                aspect = (16 / 9, 9 / 16, 1.0)[(ti + slots) % 3] if count == slots else 16 / 9
                cases.append({
                    "id": f"template-{tid}-{shape}-n{count}-a{aspect:.3f}",
                    "spec": _spec("template", "drop", shape, count, 5 + ti, template=tid, frame=fr, hold=1),
                    "aspect": aspect, "leadIn": 0.0, "times": [0.0, 0.4, 1.3], "hashArgs": [5 + ti, count, 29], "matW": 30,
                })
    # per-photo frames and sizes inside a template: each mat fits its own frame,
    # the size multiplier still applies on top
    cases.append({
        "id": "template-quad-mixed-frames",
        "spec": _spec("template", "pop", "4:3", 4, 12, template="quad", frame={"shape": "polaroid"},
                      frames=[{"shape": "none"}, None, {"shape": "circle", "width": 4}, {"shape": "polaroid", "width": 10}],
                      sizes=[1.3, None, 0.6, "1.1"]),
        "aspect": 16 / 9, "leadIn": 0.2, "times": [0.0, 0.5, 1.5], "hashArgs": [12, 4, 29], "matW": 30,
    })
    cases.append({
        "id": "template-hero-random-sizes",
        "spec": {**_spec("template", "drop", "3:4", 7, 3, template="hero-row", frame={"shape": "rounded", "width": 3}),
                 "randomSize": True, "randomSizeMin": 0.6, "randomSizeMax": 1.4},
        "aspect": 4 / 3, "leadIn": 0.0, "times": [0.0, 0.7, 2.0], "hashArgs": [3, 7, 29], "matW": 30,
    })
    cases.append({
        "id": "template-unknown-id-falls-back",
        "spec": _spec("template", "none", "square", 3, 4, template="no-such-template"),
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0, 1.0], "hashArgs": [4, 3, 29], "matW": 30,
    })
    # Free arrangement: stored centres / tilts / own widths, the size
    # multiplier and random sizes on top, junk and missing fields.
    free = _spec("free", "pop", "4:3", 6, 9, sizes=[None, 1.3, None, 0.6, None, None])
    for p, extra in zip(free["photos"], [
        {"cx": 20, "cy": 30, "rot": -8, "w": 18},
        {"cx": 70, "cy": 25, "rot": 5},
        {"cx": 50, "cy": 60, "w": 55.5},
        {"cx": "junk", "cy": None, "rot": True, "w": "nope"},
        {"w": -3},
        {"cx": 120, "cy": -5, "w": 400},
    ]):
        p.update(extra)
    cases.append({
        "id": "free-own-widths",
        "spec": free, "aspect": 16 / 9, "leadIn": 0.25, "times": [0.0, 0.5, 1.2, 3.0],
        "hashArgs": [9, 6, 29], "matW": 30,
    })
    cases.append({
        "id": "free-random-sizes",
        "spec": {**_spec("free", "drop", "square", 4, 11, delays=[0.2, 0.2, 0.2, 0.2]), "randomSize": True, "randomSizeMin": 0.6, "randomSizeMax": 1.4},
        "aspect": 4 / 3, "leadIn": 0.0, "times": [0.0, 0.6, 2.0], "hashArgs": [11, 4, 29], "matW": 30,
    })
    cases.append({
        "id": "random-size-editor-actions",
        "spec": {**_spec("grid", "none", "4:3", 6, 23, sizes=[None, 0.8, None, None, None, None]),
                 "randomSize": True, "randomSizeMin": 0.55, "randomSizeMax": 1.45},
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0], "hashArgs": [23, 6, 29], "matW": 30,
        "sizeActions": {"index": 1, "value": 2.75, "target": 1.8},
        "freeDrag": {"cx": 50, "cy": 40, "dx": 20, "dy": -10, "width": 400, "height": 200},
        "includeFrameClips": True,
    })
    # Per-photo windows written by the timing lane: `at` and `until` are the only
    # per-photo times a person can author, and both engines have to agree on what
    # they mean — an exact arrival that beat-snapping must not move, a departure
    # read back over the exit fly, a photo with `until` but no exit that simply
    # stops being composited, and a neighbour with neither field that is not
    # affected by any of it. The times bracket the authored edges, computed from
    # the same helpers, so they cannot drift out of the window.
    windowed = _spec("grid", "drop", "4:3", 4, 17, delays=[0.4, 0.4, 0.4, 0.4], hold=1.5, exit="sweep")
    windowed["photos"][1]["at"] = 1.75
    windowed["photos"][1]["until"] = 3.9
    windowed["photos"][2]["at"] = 0.0
    windowed["photos"][2]["exit"] = "none"
    windowed["photos"][2]["until"] = 2.25
    windowed["photos"][3]["at"] = 3.0
    windowed["photos"][3]["until"] = 3.05   # shorter than its own entrance + fly
    windowed["beatSync"] = True
    windowed["beats"] = [1.8, 2.4, 3.1, 4.0, 4.8]
    w_spec = normalize_collage({"collage": windowed})
    w_from, w_to = photo_start(w_spec, 1, 0.0), exit_start(w_spec, 1, 0.0) + exit_fly_length(w_spec, 1)
    w_cut = exit_start(w_spec, 2, 0.0)
    w_tiny = exit_start(w_spec, 3, 0.0) + exit_fly_length(w_spec, 3)
    cases.append({
        "id": "lanes-authored-window",
        "spec": windowed,
        "aspect": 16 / 9, "leadIn": 0.25,
        "times": [0.0, round(w_from - 0.04, 3), w_from, round((w_from + w_to) / 2, 3),
                  round(w_to - 0.04, 3), w_to, w_cut, round(w_cut + 0.04, 3),
                  round(w_tiny - 0.04, 3), w_tiny, round(w_tiny + 0.04, 3)],
        "hashArgs": [17, 4, 61], "matW": 30,
    })
    # Four boundaries per photo: `at → land → leave → until` as the lane writes them.
    # A stretched arrival (`land` well past the animation's own length), a squeezed one
    # (`land` that asks for less than any window can give, so it floors), a departure whose
    # fly is the span between `leave` and `until`, a cut (`exit none`) that closes on
    # `leave` alone, and a photo whose `land` sits before its `at` — an order neither
    # engine can honour, so neither may keep it. Every time brackets an edge computed from
    # the same helpers, so the samples cannot drift out of the windows they test.
    four = _spec("grid", "drop", "4:3", 5, 31, delays=[0.4, 0.4, 0.4, 0.4, 0.4], hold=1.5, exit="sweep")
    four["photos"][1]["at"] = 1.2
    four["photos"][1]["land"] = 3.1          # arrival stretched to 1.9 s (drop's own: 0.55)
    four["photos"][1]["leave"] = 4.4
    four["photos"][1]["until"] = 5.2         # …and the fly is exactly that 0.8 s span
    four["photos"][2]["at"] = 0.6
    four["photos"][2]["land"] = 0.62         # a window dragged shut: the floor speaks
    four["photos"][3]["exit"] = "none"
    four["photos"][3]["leave"] = 2.0         # a cut: `leave` is where the photo stops
    four["photos"][3]["until"] = 2.4
    four["photos"][4]["at"] = 2.5
    four["photos"][4]["land"] = 1.0          # not after its own start: dropped by both
    four["photos"][4]["until"] = 3.4
    four["photos"][4]["leave"] = 4.0         # not before its stop: dropped by both
    f_spec = normalize_collage({"collage": four})
    f_edges: list[float] = [0.0]
    for i in range(5):
        for key in ("start", "land", "leave", "gone"):
            f_edges.append(round(photo_window(f_spec, i)[key], 3))
    cases.append({
        "id": "lanes-four-boundaries",
        "spec": four,
        "aspect": 16 / 9, "leadIn": 0.3,
        "times": sorted({round(v + d, 3) for v in f_edges for d in (-0.04, 0.0, 0.04)}),
        "hashArgs": [31, 5, 61], "matW": 30,
    })
    # Per-photo extras: opacity dims the composited result, a mirror rides the transform,
    # and a switched-off photo is not composited at all — so the state, the overlay window
    # and the slide's own length all have to answer for it identically in both engines. The
    # times straddle every photo's window because a hidden photo must vanish at the same
    # frame the render refuses to composite.
    extras = _spec("grid", "drop", "4:3", 4, 13, delays=[0.4, 0.4, 0.4, 0.4], hold=1.5, exit="sweep")
    extras["photos"][0]["opacity"] = 0.45
    extras["photos"][1]["flipH"] = True
    extras["photos"][1]["opacity"] = 0.8
    extras["photos"][2]["flipV"] = True
    extras["photos"][3]["hidden"] = True
    extras["photos"][3]["until"] = 2.4
    e_spec = normalize_collage({"collage": extras})
    e_times = sorted({round(photo_window(e_spec, i)[k] + d, 3)
                      for i in range(4) for k in ("start", "land", "leave", "gone") for d in (-0.04, 0.04)})
    cases.append({
        "id": "per-photo-extras",
        "spec": extras,
        "aspect": 16 / 9, "leadIn": 0.0, "times": [0.0] + e_times,
        "hashArgs": [13, 4, 61], "matW": 30,
    })
    return cases


class CollageTwinTest(unittest.TestCase):
    """Collage maths and generated filter graphs, mirrored in collageCore.ts.

    Plain unittest style so `python -m unittest discover` (the CI harness)
    collects them; pytest runs them just the same.
    """

    def test_collage_twin_engines_agree(self):
        node = _run_node({"cases": _cases()})
        cases = _cases()
        assert len(node) == len(cases)
        for case, got in zip(cases, node):
            spec = case["spec"]
            aspect, lead_in = case["aspect"], case["leadIn"]
            where = case["id"]
            # hash + mat height + anchor + starts + derived duration
            assert abs(got["hash"] - hash01(*case["hashArgs"])) < TOL, where
            assert abs(got["matHeight"] - mat_height(case["matW"], spec["shape"], aspect)) < TOL, where
            assert got["pin"] == pin_anchor(spec), where
            n_photos = len(spec["photos"])
            lanes = got["lanes"]
            # Enter lane: which entrance each photo performs, and whether it
            # hangs from a pin because of it.
            assert lanes["anim"] == [photo_anim(spec, i) for i in range(n_photos)], where
            assert lanes["pin"] == [pin_anchor(spec, i) for i in range(n_photos)], where
            # While lane: the motion id and its clamped strength.
            py_motion = [photo_motion(spec, i) for i in range(n_photos)]
            assert len(lanes["motion"]) == n_photos, where
            for a, (mid, amt) in zip(lanes["motion"], py_motion):
                assert a["id"] == mid, f"{where} motion: {a} != {(mid, amt)}"
                assert abs(a["amount"] - amt) < TOL, f"{where} motion amount: {a} != {(mid, amt)}"
            # A motion's own duration and target, and the headroom they imply.
            # The four boundaries of every photo's window, on the slide's own clock.
            # A timing bar is only worth building if both engines answer this the same way.
            assert len(got["window"]) == n_photos, where
            for i, win in enumerate(got["window"]):
                py_win = photo_window(spec, i, lead_in)
                for key in ("start", "land", "leave", "gone"):
                    assert abs(win[key] - py_win[key]) < TOL, f"{where} photo {i} window {key}: {win} != {py_win}"
            assert abs(got["gone"] - last_photo_gone(spec, lead_in)) < TOL, f"{where} last photo gone"
            assert [[round(v, 6) for v in row] for row in got["quantised"]] == [
                [round(quantise_seconds(v, fps), 6) for fps in (24, 25, 30, 60)] for v in (2.04, 0.333, 5.9)
            ], f"{where} frame-rate quantisation"
            for i in range(n_photos):
                assert abs(lanes["motionDuration"][i] - photo_motion_duration(spec, i)) < TOL, (
                    f"{where} photo {i} motion duration")
                ts_move = lanes["move"][i]
                py_move = photo_move(spec, i)
                assert abs(ts_move["x"] - py_move[0]) < TOL, f"{where} photo {i} moveX"
                assert abs(ts_move["y"] - py_move[1]) < TOL, f"{where} photo {i} moveY"
                assert abs(lanes["turnTo"][i] - photo_turn_to(spec, i)) < TOL, (
                    f"{where} photo {i} turn target")
                assert abs(lanes["motionSpin"][i] - motion_spin(spec, i)) < TOL, (
                    f"{where} photo {i} motion headroom")
            # Animated look: which one, and what it does to the colour at
            # every sampled time (the preview's CSS filter and the render's
            # hue/eq/negate chain are all driven by these numbers).
            assert lanes["look"] == [photo_look_anim(spec, i) for i in range(n_photos)], where
            for ti, t in enumerate(case["times"]):
                for i in range(n_photos):
                    py_look = photo_look_state(spec, i, t, lead_in)
                    ts_look = lanes["lookState"][ti][i]
                    for key in ("sat", "bright", "inv", "hue"):
                        assert abs(ts_look[key] - py_look[key]) < TOL, (
                            f"{where} t={t} photo {i} look {key}: "
                            f"{ts_look[key]} != {py_look[key]}")
            # The preview's own colour path. The FFmpeg tests tie the twin's
            # numbers to real pixels; this ties the CSS filter string the preview
            # paints to the same numbers — parts, values AND order, because CSS
            # applies its filters left to right just as FFmpeg applies its chain
            # (dim, colour wheel, saturation, brightness, flip). Together they
            # are the two halves of "the MP4 is what the preview shows".
            for ti, t in enumerate(case["times"]):
                for i in range(n_photos):
                    st = photo_state(spec, i, t, lead_in, aspect)
                    look = photo_look_state(spec, i, t, lead_in)
                    want: list[tuple[str, float]] = []
                    if st["dim"] > 0.004:
                        want.append(("brightness", 1 - st["dim"]))
                    if abs(look["hue"]) > 0.2:
                        want.append(("hue-rotate", look["hue"]))
                    if abs(look["sat"] - 1) > 0.002:
                        want.append(("saturate", look["sat"]))
                    if abs(look["bright"] - 1) > 0.002:
                        want.append(("brightness", look["bright"]))
                    if look["inv"] > 0.5:
                        want.append(("invert", 1.0))
                    got_css = _css_filter_parts(lanes["filters"][ti][i])
                    assert [g[0] for g in got_css] == [w[0] for w in want], (
                        f"{where} t={t} photo {i} CSS filter: "
                        f"{got_css} != {want}")
                    for (got_name, got_v), (_, want_v) in zip(got_css, want):
                        # the string is written with 2-3 decimals
                        assert abs(got_v - want_v) < 6e-3, (
                            f"{where} t={t} photo {i} {got_name}: "
                            f"{got_v} != {want_v}")
            if case.get("punchWindow"):
                py_punch = beat_punches(spec, *case["punchWindow"])
                assert len(lanes["punches"]) == len(py_punch), (
                    f"{where} punches: {lanes['punches']} != {py_punch}")
                for a, b in zip(lanes["punches"], py_punch):
                    assert abs(a - b) < TOL, f"{where} punches: {a} != {b}"
            # Exit lane: who leaves, in which order, when, and for how long.
            assert lanes["exit"] == [exit_mode(spec, i) for i in range(n_photos)], where
            assert lanes["schedule"] == exit_schedule_mode(spec), where
            for key, fn in (("exitOffset", exit_offset), ("exitFly", exit_fly_length)):
                want = [fn(spec, i) for i in range(n_photos)]
                assert len(lanes[key]) == n_photos, where
                for a, b in zip(lanes[key], want):
                    assert abs(a - b) < TOL, f"{where} {key}: {a} != {b}"
            assert abs(lanes["exitTotal"] - exit_total(spec)) < TOL, (
                f"{where} exitTotal: {lanes['exitTotal']} != {exit_total(spec)}")
            assert abs(lanes["base"] - base_duration(spec)) < TOL, (
                f"{where} baseDuration: {lanes['base']} != {base_duration(spec)}")
            py_starts = [photo_start(spec, i, lead_in) for i in range(n_photos)]
            for a, b in zip(got["start"], py_starts):
                assert abs(a - b) < TOL, where
            assert abs(got["duration"] - collage_duration(spec)) < TOL, f"{where} duration: {got['duration']} != {collage_duration(spec)}"
            # placements
            py_pls = placements(spec, aspect)
            assert len(got["placements"]) == len(py_pls) == len(spec["photos"]), where
            for a, b in zip(got["placements"], py_pls):
                for key in ("cx", "cy", "w", "rot"):
                    assert abs(a[key] - b[key]) < TOL, f"{where} {key}: {a[key]} != {b[key]}"
            # Free seeded from what this arrangement shows, and its placements
            py_seed = free_from_displayed(spec, aspect, False)
            assert len(got["freeSeed"]) == len(py_seed) == len(spec["photos"]), where
            for a, b in zip(got["freeSeed"], py_seed):
                for key in ("cx", "cy", "w", "rot"):
                    va, vb = a.get(key), b.get(key)
                    if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and not isinstance(va, bool) and not isinstance(vb, bool):
                        assert abs(va - vb) < TOL, f"{where} seed {key}: {va} != {vb}"
                    else:  # a Free spec is passed through untouched, junk included
                        assert va == vb, f"{where} seed {key}: {va!r} vs {vb!r}"
            py_seed_pls = placements({**spec, "layout": "free", "photos": py_seed}, aspect)
            for a, b in zip(got["freeSeedPlacements"], py_seed_pls):
                for key in ("cx", "cy", "w", "rot"):
                    assert abs(a[key] - b[key]) < TOL, f"{where} seeded free {key}: {a[key]} != {b[key]}"
            # animation states at every sampled time
            for ti, t in enumerate(case["times"]):
                for i in range(len(spec["photos"])):
                    py = photo_state(spec, i, t, lead_in, aspect)
                    ts = got["states"][ti][i]
                    for key in ("dx", "dy", "rot", "scale", "scaleX", "alpha", "dim", "revealP", "revealDir"):
                        # A photo with no mask reveal has no reveal fields at all:
                        # missing and 0.0 are the same answer, and both engines say
                        # "nothing to mask" that way.
                        a, b = ts.get(key, 0.0), py.get(key, 0.0)
                        assert abs(a - b) < TOL, f"{where} t={t} photo {i} {key}: {a} != {b}"
                    assert ts.get("revealKind") == py.get("revealKind"), \
                        f"{where} t={t} photo {i} reveal kind: {ts.get('revealKind')} != {py.get('revealKind')}"
            # virtual camera: same window, same clamps
            if case.get("camera"):
                for ti, t in enumerate(case["times"]):
                    py = camera_state(spec, t, lead_in, aspect)
                    ts = got["camera"]["states"][ti]
                    for key in ("z", "cx", "cy"):
                        assert abs(ts[key] - py[key]) < TOL, f"{where} t={t} camera {key}: {ts[key]} != {py[key]}"
            # slideLocalBeats (editor-only helper): expected values computed here
            if case.get("mapBeats"):
                mb = case["mapBeats"]
                # hand-computed: local = trackStart + (b - trimStart) - holdStart,
                # beats outside the kept region or before the hold are dropped
                expect = {
                    0: [0.25, 0.75],                                     # beats at/before 1.25-1.0 fall before the hold
                    1: [7.0, 7.5, 8.0],                                  # 11.5 is past trimEnd 11.4
                    2: [3.5, 8.0],                                       # 0.2 < trimStart 0.5; junk skipped
                }[int(case["id"].rsplit("-", 1)[1])]
                assert _ae(got["mapBeats"], expect, TOL), f"{where} mapBeats: {got['mapBeats']} != {expect}"


    def test_exit_speed_scales_the_whole_exit(self):
        base = _spec("grid", "drop", "4:3", 4, 1, delays=[0.15, 0.3, 0.3, 0.3], hold=2, exit="deal")
        fast = {**base, "exitSpeed": 2.0}
        slow = {**base, "exitSpeed": 0.5}
        assert _ae(exit_fly_length(fast), exit_fly_length(base) / 2)
        assert _ae(exit_fly_length(slow), exit_fly_length(base) * 2)
        assert _ae(exit_total(fast), exit_total(base) / 2)
        assert _ae(exit_offset(slow, 0), exit_offset(base, 0) * 2)
        # junk or out-of-range speeds fall back / clamp (range 0.05..2)
        assert _ae(exit_fly_length({**base, "exitSpeed": "fast"}), exit_fly_length(base))
        assert _ae(exit_fly_length({**base, "exitSpeed": 99}), exit_fly_length(base) / 2)
        assert _ae(exit_fly_length({**base, "exitSpeed": 0.001}), exit_fly_length(base) * 20)

    def test_arrangement_slots_fall_back_to_list_order(self):
        spec = _spec("grid", "drop", "4:3", 4, 1)
        spec["photos"][0]["slot"] = 2
        spec["photos"][1]["slot"] = 2          # duplicate: loses its slot
        spec["photos"][2]["slot"] = 9          # out of range
        assert arrangement_slots(spec) == [2, 0, 1, 3]
        assert arrangement_slots(_spec("grid", "drop", "4:3", 3, 1)) == [0, 1, 2]

    def test_untouched_collage_keeps_the_legacy_stagger(self):
        """A spec saved before per-photo timing existed must animate exactly as it
        did: 0.15 s + stagger · i with stagger = min(0.32, 2.4/(n-1))."""
        for n in range(1, 13):
            spec = _spec("stack", "drop", "4:3", n, 1)
            stagger = min(0.32, 2.4 / (n - 1)) if n > 1 else 0.0
            for i in range(n):
                assert abs(photo_start(spec, i, 0.0) - (0.15 + stagger * i)) < TOL, (n, i)
                assert abs(photo_start(spec, i, 0.4) - (0.4 + 0.15 + stagger * i)) < TOL, (n, i)


    def test_duration_follows_the_photo_timings(self):
        # Σ delays = 0.2+1.0+0.4+2.5+0.1 → last photo starts at 4.2 s
        spec = _spec("stack", "drop", "4:3", 5, 9, delays=[0.2, 1.0, 0.4, 2.5, 0.1], hold=3)
        assert abs(photo_start(spec, 4, 0.0) - 4.2) < TOL
        assert abs(collage_duration(spec) - 7.75) < TOL
        # pop entrance is 0.5 s, swing settles over 2 s
        assert abs(collage_duration(_spec("grid", "pop", "square", 1, 1, delays=[0.15], hold=1)) - 1.65) < TOL
        assert abs(collage_duration(_spec("grid", "swing", "square", 1, 1, delays=[0.15], hold=1)) - 3.15) < TOL
        # 'none': every photo is on screen from frame one, so just the hold
        assert abs(collage_duration(_spec("grid", "none", "square", 5, 1, delays=[3, 3, 3, 3, 3], hold=2.5)) - 2.5) < TOL
        # missing hold defaults to 2 s
        assert abs(collage_duration(_spec("stack", "drop", "4:3", 1, 1)) - 2.7) < TOL
        # an empty collage has no timing to derive
        assert collage_duration({"photos": [], "layout": "stack", "animation": "drop", "shape": "4:3", "seed": 1}) == 0.0


    def test_delay_junk_falls_back_to_defaults(self):
        spec = {"photos": [{"path": "/photos/a.jpg"}, {"path": "/photos/b.jpg", "delay": True},
                           {"path": "/photos/c.jpg", "delay": ""}, {"path": "/photos/d.jpg", "delay": "0.7"},
                           {"path": "/photos/e.jpg", "delay": 99}],
                "layout": "stack", "animation": "drop", "shape": "4:3", "seed": 1}
        assert photo_delay(spec, 0) == 0.15                      # default
        assert photo_delay(spec, 1) == 0.32                      # True → default stagger (n=5 → 2.4/4 → 0.32)
        assert photo_delay(spec, 2) == 0.32                      # "" → default
        assert abs(photo_delay(spec, 3) - 0.7) < TOL             # numeric string accepted
        assert photo_delay(spec, 4) == 30.0                      # clamped


    def test_photo_size_junk_falls_back_to_one(self):
        spec = {"photos": [{"path": "/photos/a.jpg"}, {"path": "/photos/b.jpg", "size": True},
                           {"path": "/photos/c.jpg", "size": ""}, {"path": "/photos/d.jpg", "size": "0.8"},
                           {"path": "/photos/e.jpg", "size": 9}, {"path": "/photos/f.jpg", "size": 0.1}],
                "layout": "stack", "animation": "drop", "shape": "4:3", "seed": 1}
        assert photo_size(spec, 0) == 1.0                       # default
        assert photo_size(spec, 1) == 1.0                       # True → default
        assert photo_size(spec, 2) == 1.0                       # "" → default
        assert abs(photo_size(spec, 3) - 0.8) < TOL             # numeric string accepted
        assert photo_size(spec, 4) == 3.0                       # clamped high at 300%
        assert photo_size(spec, 5) == 0.5                       # clamped low


    def test_photo_size_scales_the_mat_width(self):
        base = placements(_spec("grid", "none", "4:3", 3, 5), 16 / 9)
        sized = placements(_spec("grid", "none", "4:3", 3, 5, sizes=[3.0, 0.5, None]), 16 / 9)
        assert abs(sized[0]["w"] - base[0]["w"] * 3.0) < TOL
        assert abs(sized[1]["w"] - base[1]["w"] * 0.5) < TOL
        assert abs(sized[2]["w"] - base[2]["w"]) < TOL
        # size never moves the centre — only the mat grows around it
        for a, b in zip(base, sized):
            assert abs(a["cx"] - b["cx"]) < TOL and abs(a["cy"] - b["cy"]) < TOL


    def test_random_sizes_are_seeded_and_override_only_the_selected_photo(self):
        case = next(case for case in _cases() if case["id"] == "random-size-editor-actions")
        spec = case["spec"]
        sizes = [photo_size(spec, i) for i in range(len(spec["photos"]))]
        assert all(0.55 <= size <= 1.45 for size in sizes)
        assert len({round(size, 5) for size in sizes}) > 1, sizes
        assert sizes == [photo_size(spec, i) for i in range(len(spec["photos"]))], "the same seed is repeatable"
        changed_seed = {**spec, "seed": spec["seed"] + 1}
        assert sizes != [photo_size(changed_seed, i) for i in range(len(spec["photos"]))]

        got = _run_node({"cases": [case]})[0]
        assert got["sizeActions"]["one"] == [None, 2.75, None, None, None, None], "editing one photo must not freeze random sizes on its neighbours"
        average = sum(sizes) / len(sizes)
        ratio = case["sizeActions"]["target"] / average
        expected_all = [round(max(0.5, min(3.0, size * ratio)) * 1000) / 1000 for size in sizes]
        assert _ae(got["sizeActions"]["all"], expected_all, 1e-9)
        assert any(abs(a - b) > 0.01 for a, b in zip(expected_all, [case["sizeActions"]["target"]] * len(sizes))), "scale all preserves relative differences"


    def test_free_drag_preserves_grab_offset_and_clamps_to_the_stage(self):
        case = next(case for case in _cases() if case["id"] == "random-size-editor-actions")
        clamp_case = {**case, "id": "free-drag-clamped",
                      "freeDrag": {"cx": 98, "cy": 3, "dx": 1000, "dy": -1000, "width": 400, "height": 200}}
        normal, clamped = [entry["freeDrag"] for entry in _run_node({"cases": [case, clamp_case]})]
        assert _ae([normal["cx"], normal["cy"]], [55, 35], TOL)
        assert _ae([clamped["cx"], clamped["cy"]], [100, 0], TOL)


    def test_frame_clip_paths_scale_with_the_photo_mats(self):
        case = next(case for case in _cases() if case["id"] == "random-size-editor-actions")
        got = _run_node({"cases": [case]})[0]
        clips = dict(got["frameClips"])
        self.assertEqual(15, len(clips))
        for shape in ("heart", "cloud", "arch"):
            self.assertTrue(clips[shape].startswith("polygon("), (shape, clips[shape]))
            self.assertIn("%", clips[shape])
            self.assertNotIn("path(", clips[shape])
        for shape, clip in clips.items():
            if clip is not None:
                self.assertIn("%", clip, shape)


    def test_bg_blur_mapping(self):
        assert bg_blur_radius(0) == 1
        assert bg_blur_radius(0.5) == 16
        assert bg_blur_radius(1.0) == 30
        assert bg_blur_radius(None) == 1
        assert bg_blur_radius(7) == 30                           # out-of-range clamps


    def test_placements_are_sane(self):
        for layout in ("stack", "grid", "scatter", "filmstrip", "fan", "masonry"):
            spec = _spec(layout, "drop", "4:3", 9, 5)
            for pl in placements(spec, 16 / 9):
                assert 4 <= pl["cx"] <= 96 and 8 <= pl["cy"] <= 92, (layout, pl)
                assert 10 <= pl["w"] <= 45, (layout, pl)    # 9 polaroids in 3 rows of a 16:9 frame are ~15 % wide
                assert abs(pl["rot"]) <= 32, (layout, pl)                            # fan spokes + seed offset


    def test_free_seeded_from_an_arrangement_shows_the_same_picture(self):
        """Dropping a chip on the preview turns the arrangement into Free
        without moving or resizing the other photos: the seeded Free spec
        places every mat exactly where the source arrangement showed it, the
        size multiplier still applies on top, and the stored own width is
        clamped like any other input."""
        aspect = 16 / 9
        for layout, template in (("grid", None), ("masonry", None), ("template", "hero-row"), ("photowall", None), ("filmstrip", None), ("fan", None)):
            spec = {**_spec(layout, "pop", "3:4", 7, 5, sizes=[None, 1.4, None, 0.55, None, None, None], template=template), "frame": {"shape": "polaroid"}}
            shown = placements(spec, aspect)
            seeded = {**spec, "layout": "free", "photos": free_from_displayed(spec, aspect, False)}
            for i, (a, b) in enumerate(zip(placements(seeded, aspect), shown)):
                for key in ("cx", "cy", "w", "rot"):
                    assert abs(a[key] - b[key]) < TOL, f"{layout} photo {i} {key}: {a[key]} != {b[key]}"
            # the own width is stored before the multiplier, so changing the
            # multiplier afterwards still scales the mat
            grown = {**seeded, "photos": [{**p, "size": 1.0} if i == 1 else p for i, p in enumerate(seeded["photos"])]}
            assert abs(placements(grown, aspect)[1]["w"] - shown[1]["w"] / 1.4) < TOL, layout
        # random sizes: the seed removes the randomness from the stored width, not the result
        spec = {**_spec("scatter", "drop", "4:3", 5, 3), "randomSize": True, "randomSizeMin": 0.6, "randomSizeMax": 1.4}
        shown = placements(spec, aspect)
        seeded = {**spec, "layout": "free", "photos": free_from_displayed(spec, aspect, False)}
        for a, b in zip(placements(seeded, aspect), shown):
            assert abs(a["w"] - b["w"]) < TOL
        # keep_stored: previously stored free values win, missing ones come from the picture
        spec = _spec("grid", "drop", "4:3", 3, 1)
        spec["photos"][0].update({"cx": 11, "cy": 12, "rot": 3, "w": 20})
        kept = free_from_displayed(spec, aspect, True)
        assert (kept[0]["cx"], kept[0]["cy"], kept[0]["rot"], kept[0]["w"]) == (11, 12, 3, 20)
        assert abs(kept[1]["cx"] - placements(spec, aspect)[1]["cx"]) < TOL
        # a Free spec is returned as is
        assert free_from_displayed(seeded, aspect, False) == seeded["photos"]
        # normalisation keeps and clamps the own width, drops junk
        item = normalize_collage({"type": "collage", "collage": {"layout": "free", "photos": [
            {"path": "/a.jpg", "w": 30.5}, {"path": "/b.jpg", "w": 900}, {"path": "/c.jpg", "w": "x"}, {"path": "/d.jpg", "w": 0}]}})
        ws = [p.get("w") for p in item["photos"]]
        assert ws == [30.5, 100.0, None, None], ws

    def test_fitted_layouts_keep_their_rows_apart(self):
        """Cell-based layouts size mats with the real mat height (photo + frame
        + caption strip, times W/H), so rows never overlap and nothing leaves
        the frame — for any photo shape, frame style and frame aspect.
        Filmstrip frames overlap on purpose *within* a row; masonry's seeded
        size variety may let neighbouring columns touch by a hair."""
        def rect(pl, line):
            h = line[0] * pl["w"] + line[1]
            return (pl["cx"] - pl["w"] / 2, pl["cx"] + pl["w"] / 2, pl["cy"] - h / 2, pl["cy"] + h / 2)

        for layout in ("grid", "filmstrip", "masonry", "honeycomb", "zigzag", "photowall"):
            for shape in ("4:3", "square", "3:4", "16:9", "9:16"):
                for frame in (None, {"shape": "none"}, {"shape": "circle", "width": 3}):
                    for aspect in (16 / 9, 1.0, 9 / 16):
                        for n in range(1, MAX_COLLAGE_PHOTOS + 1):
                            spec = _spec(layout, "drop", shape, n, 5, frame=frame)
                            line = mat_line(shape, photo_frame(spec, None), aspect)
                            pls = placements(spec, aspect)
                            rects = [rect(pl, line) for pl in pls]
                            where = (layout, shape, frame, round(aspect, 3), n)
                            for r in rects:
                                assert r[0] >= -1e-6 and r[1] <= 100 + 1e-6 and r[2] >= -1e-6 and r[3] <= 100 + 1e-6, (where, r)
                            for i in range(n):
                                for j in range(i + 1, n):
                                    a, b = rects[i], rects[j]
                                    ox = min(a[1], b[1]) - max(a[0], b[0])
                                    oy = min(a[3], b[3]) - max(a[2], b[2])
                                    if ox <= 1e-6 or oy <= 1e-6:
                                        continue
                                    same_row = abs(pls[i]["cy"] - pls[j]["cy"]) < 1e-6
                                    if layout == "filmstrip" and same_row:
                                        continue
                                    if layout == "masonry" and min(ox, oy) < 0.25:
                                        continue
                                    raise AssertionError(f"{where}: photos {i} and {j} overlap by {ox:.2f} x {oy:.2f}: {a} {b}")

    def test_normalize_collage(self):
        assert normalize_collage({"collage": None}) is None
        assert normalize_collage({}) is None
        assert normalize_collage({"collage": {"photos": []}}) is None
        # nested shape (a title frame carrying photos)
        spec = normalize_collage({"collage": {
            "photos": [{"path": "/photos/a.jpg"}, {"path": "/photos/a.jpg"}, "junk",
                       {"path": ""}, {"path": "/photos/b.jpg", "name": "b.jpg"}],
            "layout": "nonsense", "animation": "nonsense", "shape": "nonsense", "seed": "x",
        }})
        assert spec is not None
        assert [p["path"] for p in spec["photos"]] == ["/photos/a.jpg", "/photos/b.jpg"]
        assert spec["layout"] == "stack" and spec["animation"] == "drop"
        assert spec["shape"] == "4:3" and spec["seed"] == 1
        many = normalize_collage({"collage": {"photos": [{"path": f"/photos/{k}.jpg"} for k in range(30)]}})
        assert many is not None and len(many["photos"]) == MAX_COLLAGE_PHOTOS
        # documented top-level shape: type 'collage' carries its fields directly
        top = normalize_collage({"type": "collage", "photos": [{"path": "/photos/c.jpg"}],
                                 "layout": "grid", "animation": "swing", "shape": "square", "seed": 12})
        assert top is not None
        assert top["photos"] == [{"path": "/photos/c.jpg", "name": ""}]
        assert (top["layout"], top["animation"], top["shape"], top["seed"]) == ("grid", "swing", "square", 12)
        # a collage item with no photos is not a collage
        assert normalize_collage({"type": "collage", "photos": []}) is None
        # timing + background fields survive and are sanitised
        timed = normalize_collage({"collage": {
            "photos": [{"path": "/photos/a.jpg", "delay": 0.5}, {"path": "/photos/b.jpg", "delay": -3},
                       {"path": "/photos/c.jpg", "delay": "junk"}],
            "hold": 999, "backgroundImage": "", "backgroundBlur": 1.4}})
        assert timed is not None
        assert timed["photos"][0]["delay"] == 0.5
        assert timed["photos"][1]["delay"] == 0.0
        assert "delay" not in timed["photos"][2]
        assert timed["hold"] == 120
        assert "backgroundImage" not in timed
        assert timed["backgroundBlur"] == 1.0
        bg = normalize_collage({"collage": {"photos": [{"path": "/photos/a.jpg"}],
                                            "backgroundImage": "/photos/bg.jpg", "backgroundBlur": 0.3, "hold": 2.5}})
        assert bg is not None
        assert bg["backgroundImage"] == "/photos/bg.jpg"
        assert abs(bg["backgroundBlur"] - 0.3) < TOL
        assert abs(bg["hold"] - 2.5) < TOL
        # per-photo size: sanitised, clamped, junk dropped
        sized = normalize_collage({"collage": {"photos": [
            {"path": "/photos/a.jpg", "size": 1.25}, {"path": "/photos/b.jpg", "size": 4},
            {"path": "/photos/c.jpg", "size": True}, {"path": "/photos/d.jpg", "size": "0.6"}]}})
        assert sized is not None
        assert abs(sized["photos"][0]["size"] - 1.25) < TOL
        assert sized["photos"][1]["size"] == 3.0
        assert "size" not in sized["photos"][2]
        assert abs(sized["photos"][3]["size"] - 0.6) < TOL
        # the three new layouts are accepted, junk still falls back to stack
        for layout in ("filmstrip", "fan", "masonry", "honeycomb", "zigzag", "arc", "photowall",
                       "booth", "silhouette", "cube"):
            assert normalize_collage({"collage": {"photos": [{"path": "/photos/a.jpg"}], "layout": layout}})["layout"] == layout
        assert normalize_collage({"collage": {"photos": [{"path": "/photos/a.jpg"}], "layout": "spiral"}})["layout"] == "stack"
        for anim in ("fade", "slide", "rise", "tumble", "zoom", "fold", "glitch", "ink", "brush"):
            assert normalize_collage({"collage": {"photos": [{"path": "/photos/a.jpg"}], "animation": anim}})["animation"] == anim
        framed = normalize_collage({"collage": {"photos": [{"path": "/photos/a.jpg", "frame": {"shape": "heart", "width": 5, "color": "#ff00aa"}}],
                                                "frame": {"shape": "circle", "width": 2, "color": "#112233"},
                                                "gap": 3, "kenBurns": True, "sway": True, "stickers": "tape"}})
        assert framed["frame"]["shape"] == "circle" and framed["frame"]["width"] == 2
        assert framed["photos"][0]["frame"]["shape"] == "heart"
        assert framed["gap"] == 3 and framed["kenBurns"] is True and framed["sway"] is True
        assert framed["stickers"] == "tape"
        # beat sync + beats: strict flags, sanitised list (clamped, sorted, deduped)
        b = normalize_collage({"collage": {"photos": [{"path": "/photos/a.jpg"}],
                                           "beatSync": True, "depth": True,
                                           "beats": [3, 1.0001, 1, "x", True, -5, 700, 2.0001]}})
        assert b["beatSync"] is True and b["depth"] is True
        assert b["beats"] == [0.0, 1.0, 2.0, 3.0, 600.0]            # 2.0001 rounds to 2.0 first
        loose = normalize_collage({"collage": {"photos": [{"path": "/photos/a.jpg"}],
                                               "beatSync": "yes", "depth": 1, "beats": [1]}})
        assert "beatSync" not in loose and "depth" not in loose
        assert loose["beats"] == [1.0]        # the list is data — kept even with the flag off


    def test_filmstrip_is_a_band_of_overlapping_frames(self):
        # up to 5 photos: one centred row, all mats equally wide and overlapping
        pls = placements(_spec("filmstrip", "none", "4:3", 5, 1), 16 / 9)
        assert all(abs(p["cy"] - 50) < TOL and abs(p["rot"]) <= 4 for p in pls)
        assert len({round(p["w"], 6) for p in pls}) == 1
        for a, b in zip(pls, pls[1:]):
            assert b["cx"] - a["cx"] < a["w"]                       # neighbours overlap
        assert pls[0]["cx"] > 4 and pls[-1]["cx"] < 96              # inside the frame
        # beyond 5: two rows
        assert len({round(p["cy"], 6) for p in placements(_spec("filmstrip", "none", "4:3", 7, 1), 16 / 9)}) == 2
        # portrait frames shrink the mats to keep the band inside
        for aspect in (4 / 3, 1.0, 9 / 16):
            for p in placements(_spec("filmstrip", "none", "3:4", 6, 1), aspect):
                assert 10 <= p["cx"] <= 90 and 12 <= p["cy"] <= 88, (aspect, p)


    def test_fan_radiates_from_below_the_frame(self):
        for n in (2, 3, 6, 12):
            pls = placements(_spec("fan", "none", "4:3", n, 1), 16 / 9)
            # tilts follow the spoke angles; a seeded offset can rotate the whole fan
            for p in pls:
                assert -32 <= p["rot"] <= 32
                assert 8 < p["cx"] < 92
                assert p["cy"] < 96                                  # above the pivot
            # the middle card is the most upright
            mid = pls[(n - 1) // 2]
            assert abs(mid["rot"]) <= max(abs(p["rot"]) for p in pls) + TOL
        # a single photo is simply centred and upright
        solo = placements(_spec("fan", "none", "4:3", 1, 1), 16 / 9)[0]
        assert abs(solo["cx"] - 50) < TOL and abs(solo["rot"]) < TOL


    def test_masonry_stacks_columns_with_varied_sizes(self):
        for n, shape in ((4, "4:3"), (9, "4:3"), (12, "3:4"), (12, "square")):
            spec = _spec("masonry", "none", shape, n, 5)
            pls = placements(spec, 16 / 9)
            for p in pls:
                assert 4 <= p["cx"] <= 96 and 10 <= p["cy"] <= 90, (n, shape, p)
            # seeded size variety (a plain grid this is not)
            assert len({round(p["w"], 4) for p in pls}) > 1
            # the stack must fit the frame: the deepest column stays inside
            k = 0.91 / (1.0 if shape == "square" else (0.75 if shape == "3:4" else 4 / 3)) + 0.25
            cols = {}
            for p in pls:
                cols.setdefault(round(p["cx"], 3), []).append(p)
            for cx, group in cols.items():
                deepest = max(p["cy"] + p["w"] * k / (16 / 9) / 2 for p in group)
                assert deepest <= 88.5, (n, shape, cx, deepest)
        # two photos: side-by-side columns
        two = placements(_spec("masonry", "none", "4:3", 2, 9), 16 / 9)
        assert abs(two[0]["cy"] - two[1]["cy"]) < 5 and abs(two[0]["cx"] - two[1]["cx"]) > 20


    def test_beat_sync_snaps_arrivals_to_the_next_beat(self):
        spec = _spec("grid", "drop", "4:3", 4, 1, delays=[0.15, 0.2, 0.3, 0.2], beat_sync=True,
                     beats=[0.4, 0.8, 1.6, 2.4])
        # nominal starts 0.15/0.35/0.65/0.85 → snapped 0.4/0.4/0.8/1.6
        assert [round(photo_start(spec, i), 6) for i in range(4)] == [0.4, 0.4, 0.8, 1.6]
        # lead-in shifts everything (the beats are in the hold clock)
        assert [round(photo_start(spec, i, 0.5), 6) for i in range(4)] == [0.9, 0.9, 1.3, 2.1]
        # a beat exactly at the nominal time is kept (no roll-forward)
        exact = _spec("grid", "drop", "4:3", 1, 1, delays=[0.4], beat_sync=True, beats=[0.4, 1.0])
        assert abs(photo_start(exact, 0) - 0.4) < TOL
        # beat list exhausted → later photos fall back to nominal timing
        tail = _spec("grid", "drop", "4:3", 2, 1, delays=[0.1, 0.1], beat_sync=True, beats=[0.15])
        assert abs(photo_start(tail, 0) - 0.15) < TOL and abs(photo_start(tail, 1) - 0.2) < TOL
        # junk in the list is ignored, not fatal
        junk = _spec("grid", "drop", "4:3", 2, 1, delays=[0.1, 0.1], beat_sync=True,
                     beats=["x", True, 0.3, None])
        assert abs(photo_start(junk, 0) - 0.3) < TOL
        # without the flag the beats sit unused
        off = _spec("grid", "drop", "4:3", 2, 1, delays=[0.1, 0.1], beat_sync=False, beats=[5.0])
        assert abs(photo_start(off, 0) - 0.1) < TOL and abs(photo_start(off, 1) - 0.2) < TOL
        # the derived duration follows the snapped start
        assert abs(collage_duration(spec) - (1.6 + 0.55 + 2)) < TOL     # hold defaults to 2


    def test_depth_push_back_shrinks_and_dims_the_pile(self):
        spec = _spec("stack", "drop", "4:3", 4, 1, delays=[0.1, 1.0, 1.0, 1.0], depth=True)
        # photo 0 lands at 0.1 and is alone until photo 1 starts at 1.1: no push yet
        assert push_depth(spec, 0, 1.0) == 0.0
        assert photo_state(spec, 0, 1.0)["scale"] == 1.0
        assert photo_state(spec, 0, 1.0)["dim"] == 0.0
        # photo 1's entrance is 40% through at 1.1+0.22 — the push starts there
        # and eases over 0.35 s (smoothstep: 0.5 at the window's midpoint)
        assert push_depth(spec, 0, 1.32) == 0.0                          # push begins
        assert abs(push_depth(spec, 0, 1.495) - 0.5) < 0.02              # mid-push
        done = photo_state(spec, 0, 1.7)                                 # push 1 complete (window ends 1.67)
        assert abs(done["scale"] - (1 - 0.06)) < TOL and abs(done["dim"] - 0.11) < TOL
        # all three later photos landed → push capped at 4 (only 3 here)
        late = photo_state(spec, 0, 9.9)
        assert abs(late["scale"] - (1 - 0.06 * 3)) < TOL and abs(late["dim"] - 0.11 * 3) < TOL
        # the last photo is never pushed
        assert push_depth(spec, 3, 9.9) == 0.0
        # a big pile caps at 4 pushes
        pile = _spec("stack", "drop", "4:3", 12, 1, depth=True)
        assert abs(push_depth(pile, 0, 999.0) - 4.0) < TOL
        # swing and none have no arrivals to react to — the flag is inert
        for anim in ("swing", "none"):
            inert = _spec("stack", anim, "4:3", 5, 1, depth=True)
            assert push_depth(inert, 0, 99.0) == 0.0
            assert photo_state(inert, 0, 99.0)["scale"] == 1.0
        # pop multiplies its spring by the push-back
        pop = _spec("stack", "pop", "4:3", 3, 1, delays=[0.05, 1.0, 1.0], depth=True)
        settled = photo_state(pop, 0, 2.0)     # between photo 1's push and photo 2's
        assert abs(settled["scale"] - (1 - 0.06)) < TOL and abs(settled["dim"] - 0.11) < TOL


    def test_exit_math_and_derived_duration(self):
        spec = _spec("stack", "drop", "4:3", 4, 1, delays=[0.15, 0.3, 0.3, 0.3], hold=2)
        assert exit_mode(spec) == "none" and exit_total(spec) == 0.0
        assert abs(collage_duration(spec) - base_duration(spec)) < TOL
        for mode, total in (("sweep", 0.45 + 0.05 * 3), ("shuffle", 0.4 + 0.1 * 3),
                            ("deal", 0.32 + 0.22 * 3)):
            exited = _spec("stack", "drop", "4:3", 4, 1, delays=[0.15, 0.3, 0.3, 0.3], hold=2, exit=mode)
            assert exit_mode(exited) == mode
            assert abs(exit_total(exited) - total) < TOL, mode
            assert abs(collage_duration(exited) - (base_duration(exited) + total)) < TOL, mode
        # deal clears the pile top-first: photo n-1 leaves immediately, photo 0 last
        deal = _spec("stack", "drop", "4:3", 4, 1, exit="deal")
        assert [exit_offset(deal, i) for i in range(4)] == [0.66, 0.44, 0.22, 0.0]
        sweep = _spec("stack", "drop", "4:3", 4, 1, exit="sweep")
        assert _ae([exit_offset(sweep, i) for i in range(4)], [0.0, 0.05, 0.1, 0.15])
        # 'none' entrance: the exit still applies after the plain hold
        plain = _spec("grid", "none", "4:3", 3, 1, hold=2, exit="sweep")
        assert abs(collage_duration(plain) - (2 + 0.45 + 0.05 * 2)) < TOL


    def test_exit_state_curves(self):
        # sweep: a photo right of centre flies right, a centred one flies up
        spec = _spec("grid", "none", "4:3", 2, 1, hold=1, exit="sweep")
        base = base_duration(spec)                      # 'none' → 1 s hold
        mid = photo_state(spec, 0, base + 0.3)          # grid photo 0 sits left of centre
        assert mid["dx"] < 0 and mid["dy"] == 0.0, mid  # flies left
        late = photo_state(spec, 0, base + 0.4)         # inside the final fade quarter
        assert 0 < late["alpha"] < 1
        gone = photo_state(spec, 0, base + 0.5)
        assert gone["alpha"] == 0.0 and abs(gone["dx"]) > 60
        before = photo_state(spec, 0, base - 0.01)
        assert before["dx"] == 0.0 and before["alpha"] == 1.0
        # deal: the arc dy is -6*sin(pi*qe), spin +25 deg, and photo n-1 leaves first
        deal = _spec("stack", "none", "4:3", 3, 1, hold=1, exit="deal")
        b = base_duration(deal)
        last_mid = photo_state(deal, 2, b + 0.16)       # half through its 0.32 s fly
        assert abs(last_mid["dy"] - (-6.0)) < TOL       # sin(pi/2) = 1
        assert abs(last_mid["rot"] - 12.5) < TOL
        first_not_started = photo_state(deal, 0, b + 0.16)
        assert first_not_started["dx"] == 0.0 and first_not_started["alpha"] == 1.0
        # shuffle: seeded directions are deterministic
        sh = _spec("scatter", "none", "4:3", 4, 7, hold=1, exit="shuffle")
        b = base_duration(sh)
        a = photo_state(sh, 1, b + 0.2)["dx"]
        again = photo_state(sh, 1, b + 0.2)["dx"]
        assert a == again


    def test_flip_entrance_opens_edge_on(self):
        spec = _spec("grid", "flip", "4:3", 2, 1, delays=[0.1, 0.3])
        start = photo_start(spec, 0, 0.0)
        edge = photo_state(spec, 0, start)
        assert abs(edge["scaleX"] - 0.04) < TOL and edge["alpha"] == 0.0
        mid = photo_state(spec, 0, start + 0.225)       # halfway through the 0.45 s flip
        assert 0.04 < mid["scaleX"] < 1.2 and abs(mid["rot"]) > 0   # outBack may overshoot
        settled = photo_state(spec, 0, start + 0.45)
        assert abs(settled["scaleX"] - 1.0) < 1e-6 and abs(settled["rot"]) < TOL
        # depth push-back applies to flip too (uniform shrink + dim)
        deep = _spec("grid", "flip", "4:3", 3, 1, delays=[0.05, 1.0, 1.0], depth=True)
        pushed = photo_state(deep, 0, 2.6)
        assert abs(pushed["scale"] - (1 - 0.06 * 2)) < TOL and abs(pushed["dim"] - 0.11 * 2) < TOL  # two later photos


    def test_camera_state_windows_stay_inside_the_frame(self):
        ident = camera_state(_spec("stack", "drop", "4:3", 3, 1), 1.0)
        assert (ident["z"], ident["cx"], ident["cy"]) == (1.0, 50.0, 50.0)
        # pan: a slight zoom drifting across, y fixed
        pan = _spec("grid", "pop", "4:3", 4, 1, hold=2, camera="pan")
        d = collage_duration(pan)
        for t, cx in ((0.0, 54.0), (d / 2, 50.0), (d, 46.0)):
            st = camera_state(pan, t)
            assert abs(st["cx"] - cx) < TOL and abs(st["cy"] - 50) < TOL and abs(st["z"] - 1.09) < TOL
        # zoom family: centres on the LAST photo's anchor, clamped inside the frame
        for mode in ("zoom", "telescope", "droste"):
            spec = _spec("masonry", "drop", "4:3", 5, 5, hold=2, camera=mode)
            d = collage_duration(spec)
            zs = []
            for k in range(21):
                st = camera_state(spec, d * k / 20)
                half = 50 / st["z"]
                assert half - 1e-9 <= st["cx"] <= 100 - half + 1e-9, (mode, st)
                assert half - 1e-9 <= st["cy"] <= 100 - half + 1e-9, (mode, st)
                zs.append(st["z"])
            assert all(b >= a for a, b in zip(zs, zs[1:]))     # monotonic zoom in
            assert zs[0] == 1.0 and zs[-1] > 1.3, (mode, zs[-1])
        # lead-in shifts the clock, not the curve
        spec = _spec("grid", "pop", "4:3", 4, 1, hold=2, camera="zoom")
        d = collage_duration(spec)
        assert abs(camera_state(spec, 0.5 + d / 2, 0.5)["z"] - camera_state(spec, d / 2)["z"]) < TOL


    def test_graph_builds_for_every_animation(self):
        for animation in ("drop", "pop", "swing", "none", "fade", "slide", "zoom", "fold", "glitch", "ink"):
            for layout in ("stack", "grid", "scatter"):
                item = {"collage": _spec(layout, animation, "square", 4, 9)}
                built = collage_graph(item, 1280, 720, 25.0, 3.0, 0.5, 1, "cb")
                assert built is not None, (animation, layout)
                lines, last = built
                assert last == "o3"
                graph = "".join(lines)
                assert "[cb][lv0_0]overlay=" in graph
                # every photo input is referenced, and every photo's ladder
                # chains into the single composition chain that ends at o3
                for k in (1, 2, 3, 4):
                    assert f"[{k}:v]scale=" in graph
                assert graph.count("]overlay=x='") >= 4   # one per photo, more when laddered
                assert "[o3]" in lines[-1]


    def test_graph_overlays_are_centre_anchored(self):
        """FFmpeg's overlay x/y is the overlaid sprite's TOP-LEFT corner, so the
        expressions must subtract half the canvas — the same translate(-50%, …)
        the DOM preview applies. Placing the anchor there instead (the Phase-1
        bug) shifts every photo down-right by half its sprite and pushes large
        mats off-screen."""
        import re
        # grid => rot 0, single photo => cx 50 %, cy 50 % (640/360 at 1280x720)
        for anim in ("none", "swing"):
            item = {"collage": _spec("grid", anim, "4:3", 1, 5)}
            lines, _ = collage_graph(item, 1280, 720, 25.0, 3.0, 0.0, 1, "cb")
            graph = "".join(lines)
            m = re.search(r"overlay=x='(-?[\d.]+)':y='(-?[\d.]+)'", graph)
            assert m, (anim, graph[-200:])
            x, y = float(m.group(1)), float(m.group(2))
            assert x < 640, f"{anim}: overlay left edge {x} must be left of the anchor (640)"
            assert y < 360, f"{anim}: overlay top edge {y} must be above the anchor (360)"
        # drop: y is '<rest-top>-<fall>*pow(…)' — the constant must sit above the anchor
        item = {"collage": _spec("grid", "drop", "4:3", 1, 5)}
        lines, _ = collage_graph(item, 1280, 720, 25.0, 3.0, 0.0, 1, "cb")
        graph = "".join(lines)
        m = re.search(r"overlay=x='(-?[\d.]+)':y='(-?[\d.]+)-", graph)
        assert m, graph[-200:]
        assert float(m.group(1)) < 640 and float(m.group(2)) < 360, (m.group(1), m.group(2))


    def test_graph_places_the_mat_centre_on_the_anchor(self):
        """Parse the generated graph and prove the mat's centre lands on the
        layout anchor — the same translate(-50%, …) the DOM preview applies.
        Catches both Phase-1 positioning bugs: overlaying at the anchor instead
        of anchor-minus-half-canvas, and re-offsetting the mat inside its own
        sprite (shadow + mat are both pre-padded, so their overlay is at 0:0)."""
        import re
        for layout in ("grid", "stack", "scatter", "filmstrip", "fan", "masonry"):
            item = {"collage": _spec(layout, "none", "4:3", 3, 5)}
            W, H = 1280, 720
            spec = normalize_collage(item)
            pls = placements(spec, 16 / 9)
            lines, _ = collage_graph(item, W, H, 25.0, 3.0, 0.0, 1, "cb")
            graph = "".join(lines)
            mats = re.findall(r"pad=(\d+):(\d+):\d+:\d+:color=white", graph)
            canvases = re.findall(r"pad=(\d+):(\d+):(\d+):(\d+):color=black@0.0", graph)   # shadow + mat pad: 2 per photo
            overs = re.findall(r"overlay=x=(\d+):y=(\d+)\[sp\d+\]", graph)
            finals = re.findall(r"overlay=x='(-?[\d.]+)':y='(-?[\d.]+)'", graph)
            assert len(mats) == 3 and len(canvases) == 6 and len(overs) == 3 and len(finals) == 3, (layout, len(mats), len(canvases), len(overs), len(finals))
            for i in range(3):
                mat_w, mat_h = int(mats[i][0]), int(mats[i][1])
                cw, ch, mat_x, mat_y = (int(v) for v in canvases[2 * i])
                assert (int(overs[i][0]), int(overs[i][1])) == (0, 0), f"{layout}: sprite assembly must not re-offset the mat"
                fx, fy = float(finals[i][0]), float(finals[i][1])
                cx_screen = fx + mat_x + mat_w / 2
                cy_screen = fy + mat_y + mat_h / 2
                assert abs(cx_screen - pls[i]["cx"] / 100 * W) <= 1.5, (layout, i, cx_screen)
                assert abs(cy_screen - pls[i]["cy"] / 100 * H) <= 1.5, (layout, i, cy_screen)


    def test_graph_depth_push_back(self):
        """Depth adds a per-frame shrink the overlay anchors track, and dims the
        mat through a per-photo sendcmd ladder (eq expressions evaluate only
        once, so the dim cannot be a static expression). Only photos that
        actually get landed on carry the ladder — and never swing/none."""
        item = {"collage": _spec("stack", "drop", "4:3", 4, 7, delays=[0.1, 0.5, 0.5, 0.5], depth=True)}
        lines, _ = collage_graph(item, 1280, 720, 25.0, 6.0, 0.5, 1, "cb")
        graph = "".join(lines)
        assert graph.count("eq@dim") >= 3 and graph.count("sendcmd=commands=") == 3   # last photo has no pusher
        # the shrink itself is a ladder of static sizes (scale freezes its
        # output size at init, so the shrink cannot be an expression): every
        # pushed photo carries one, ending below its full canvas size
        assert graph.count("split=") == 3                            # last photo has no pusher
        for i in range(3):
            cw = int(re.search(rf"\[m{i}b\]pad=(\d+):", graph).group(1))
            sizes = [int(m) for m in re.findall(rf"\[b{i}_\d+\](?:select='[^']*',)?scale=(\d+):", graph)]
            assert 1 < len(sizes) < 80, (i, len(sizes))
            # photo i is pushed by the 3-i photos after it: it settles at
            # (1 - 0.06*(3-i)) of its canvas, give or take a pixel of rounding
            settled = (1 - 0.06 * (3 - i)) * cw
            assert abs(min(sizes) - settled) <= 2 and max(sizes) <= cw, (i, cw, sizes)
        # the ladder drives eq per frame: multiplicative M = 1 - 0.11*pushes,
        # brightness 128*(M-1)/255 — the CSS brightness() equivalent
        assert " eq@dim0 contrast 0.67" in graph                      # 3 pushes: 1 - 0.33
        assert " eq@dim0 brightness -0.165" in graph                  # 128*(0.67-1)/255
        assert " eq@dim0 saturation 0.67" in graph
        assert " eq@dim1 contrast 0.78" in graph and " eq@dim2 contrast 0.89" in graph
        pop = {"collage": _spec("stack", "pop", "4:3", 3, 7, depth=True)}
        plines, _ = collage_graph(pop, 1280, 720, 25.0, 6.0, 0.0, 1, "cb")
        pgraph = "".join(plines)
        # pop always scales: every photo carries a ladder even without a pusher
        assert pgraph.count("sendcmd=commands=") == 2 and pgraph.count("split=") == 3
        for anim in ("swing", "none"):
            inert = {"collage": _spec("stack", anim, "4:3", 4, 7, depth=True)}
            igraph = "".join(collage_graph(inert, 1280, 720, 25.0, 6.0, 0.5, 1, "cb")[0])
            assert "eq@dim" not in igraph and "split=" not in igraph   # size never varies
        # depth off: the plain Phase-1 graph, untouched
        plain = {"collage": _spec("stack", "drop", "4:3", 4, 7, depth=False)}
        ggraph = "".join(collage_graph(plain, 1280, 720, 25.0, 6.0, 0.5, 1, "cb")[0])
        assert "eq@dim" not in ggraph and "split=" not in ggraph


    def test_graph_exits_and_flip_and_camera(self):
        # exits: windowed enable, a fade-out at the end of every fly, and the
        # fly terms appended to the position expressions
        item = {"collage": _spec("stack", "drop", "4:3", 4, 7, delays=[0.15, 0.3, 0.3, 0.3], hold=2, exit="deal")}
        lines, _ = collage_graph(item, 1280, 720, 25.0, 8.0, 0.5, 1, "cb")
        graph = "".join(lines)
        assert graph.count("between(t,") == 4                     # every photo leaves
        assert graph.count("fade=t=out") == 4
        assert graph.count("*sin(PI*") == 4                       # deal's dy arc, one per photo
        # …and a 'none' entrance (no alpha ramp of its own to hide the frame) is NOT
        # on screen from frame 0: each photo's window opens when that photo arrives,
        # which is the whole reason the ladder's windows are clipped to the photo's
        # own span rather than left to `fade=t=in` — that filter passes everything
        # before its start through at full opacity, so a delayed photo just sat there
        nspec = normalize_collage({"collage": _spec("grid", "none", "4:3", 3, 7, hold=1,
                                                     exit="sweep")})
        none_item = {"collage": nspec}
        nlines, _ = collage_graph(none_item, 1280, 720, 25.0, collage_duration(nspec), 0.5, 1, "cb")
        ngraph = "".join(nlines)
        assert ngraph.count("between(t,0,") == 0
        for photo_i in range(3):
            first = min(float(a) for a in re.findall(
                rf"\[lv{photo_i}(?:_\d+)?\]overlay=x='[^']*':y='[^']*':enable='between\(t,([-0-9.]+)", ngraph))
            assert abs(first - (photo_start(nspec, photo_i, 0.5) - 0.003)) < 0.002, (photo_i, first)
        # flip: width follows the outBack curve, height only the depth shrink
        flip_spec = _spec("grid", "flip", "4:3", 2, 3, depth=True)
        flines, _ = collage_graph({"collage": flip_spec}, 1280, 720, 25.0, 4.0, 0.5, 1, "cb")
        fgraph = "".join(flines)
        # ... and it opens around each photo's resting tilt (grid's seeded rot),
        # the angle the preview draws from the first frame on
        flip_rots = [pl["rot"] for pl in placements(flip_spec, 1280 / 720)]
        flip_angles = re.findall(r"rotate='([^']*)':c=black", fgraph)
        assert flip_angles and all(abs(r) > 0.01 for r in flip_rots)
        for ang in flip_angles:          # one rotate per size level, per photo
            assert "-4*(1-" in ang
            head = float(ang.split("-4*(1-")[0].lstrip("("))
            # _n() writes 4 decimals, so compare with the same rounding
            assert any(abs(head - rot) < 1e-4 for rot in flip_rots), (ang, flip_rots)
        # flip + depth: the twin's pushDepth covers flip too, so the render
        # must dim it like drop/pop do (the sizes already come from photoState)
        assert "sendcmd=commands=" in fgraph and "eq@dim0" in fgraph
        # flip's width run is a ladder of static scales with windowed enables;
        # the width climbs from edge-on to the full canvas width
        flevels = re.findall(r"\[b0_\d+\](?:select='[^']*',)?scale=(\d+):(\d+)", fgraph)
        assert 5 < len(flevels) < 80
        full_w = int(re.search(r"\[m0b\]pad=(\d+):", fgraph).group(1))
        assert min(int(w) for w, _ in flevels) < 0.35 * full_w    # edge-on start
        assert abs(int(flevels[-1][0]) - 0.94 * full_w) <= 2    # depth: 1 pusher shrinks it
        assert max(int(w) for w, _ in flevels) > full_w           # outBack overshoot
        assert fgraph.count("enable='between(t,") >= len(flevels)  # every window
        # camera: a supersampled zoompan over the composed scene, driven by
        # the input time so it follows camera_state()'s lead-in-shifted
        # smoothstep. NOT a crop with a time-dependent size: crop evaluates
        # w/h once, at init, with t = NaN — that camera rendered a static
        # frame (test_collage_camera_ffmpeg renders the real thing).
        pan = {"collage": _spec("grid", "pop", "4:3", 4, 5, hold=2, camera="pan")}
        plines, plast = collage_graph(pan, 1280, 720, 25.0, 6.0, 0.5, 1, "cb")
        pgraph = "".join(plines)
        assert plast == "cam"
        assert plines[-1].startswith("[o3]scale=iw*4:ih*4:flags=bicubic,format=yuv444p,zoompan=z='1.09':x='(54-8*(")
        assert "(it-0.5)/" in plines[-1] and ":d=1:s=1280x720:fps=25,setsar=1[cam];" in plines[-1]
        zoom = {"collage": _spec("masonry", "drop", "4:3", 5, 5, hold=2, camera="zoom")}
        zlines, zlast = collage_graph(zoom, 1280, 720, 25.0, 6.0, 0.5, 1, "cb")
        zgraph = "".join(zlines)
        assert zlast == "cam" and "zoompan=z='1+0.35*(min(max((it-0.5)/" in zlines[-1]
        assert "*iw/100-iw/(2*zoom)':y='" in zlines[-1] and "*ih/100-ih/(2*zoom)':d=1" in zlines[-1]
        for graph in (pgraph, zgraph):
            assert re.search(r"crop=(w=)?'", graph) is None, "crop sizes must be literal: crop evaluates w/h once"
            assert re.search(r"crop=[^,;\[]*\bt\b", graph) is None
        # 1080p supersamples 3×, 4K not at all (pixel budget)
        assert camera_supersample(1920, 1080) == 3 and camera_supersample(3840, 2160) == 1
        assert camera_supersample(1280, 720) == 4 and camera_supersample(2560, 1440) == 2
        big = collage_graph(zoom, 3840, 2160, 30, 6.0, 0.5, 1, "cb")[0][-1]
        assert big.startswith("[o4]format=yuv444p,zoompan=") and ":s=3840x2160:fps=30," in big
        assert camera_filter(normalize_collage(plain := {"collage": _spec("grid", "pop", "4:3", 4, 5, hold=2)}), 1280, 720, 25, 0.5) is None
        # no camera → the composed photos label is the result, no zoompan
        gglines, gglast = collage_graph(plain, 1280, 720, 25.0, 6.0, 0.5, 1, "cb")
        assert gglast == "o3" and "zoompan" not in "".join(gglines)


    def test_free_tilt_turns_the_photo_in_the_render(self):
        """A photo turned by hand on the preview (Free's per-photo `rot`) has to
        come back turned from the MP4: the placement carries the stored angle
        and every entrance writes it into its rotate expression — flip used to
        straighten hand-turned photos by leaving the resting tilt out."""
        for anim in ("none", "fade", "pop", "drop", "swing", "flip", "tumble"):
            spec = _spec("free", anim, "4:3", 2, 5, delays=[0.2, 0.2], hold=1)
            spec["photos"][0]["rot"] = -12.5
            spec["photos"][1]["rot"] = 90
            pls = placements(spec, 16 / 9)
            assert abs(pls[0]["rot"] + 12.5) < 1e-9 and abs(pls[1]["rot"] - 90) < 1e-9
            graph = "".join(collage_graph({"collage": spec}, 1280, 720, 25.0, 4.0, 0.5, 1, "cb")[0])
            angles = re.findall(r"rotate='([^']*)':c=black", graph)
            assert angles, anim
            for ang in angles:           # one rotate per size level, per photo
                assert ang.startswith("(-12.5") or ang.startswith("(90"), (anim, ang)
            assert any(a.startswith("(-12.5") for a in angles), (anim, angles)
            assert any(a.startswith("(90") for a in angles), (anim, angles)
        # a straightened photo stores nothing, and with no tilt of its own the
        # render emits no rotate filter at all (untouched projects stay identical)
        plain = _spec("free", "fade", "4:3", 1, 5, hold=1)
        plain["photos"][0]["rot"] = 0
        pgraph = "".join(collage_graph({"collage": plain}, 1280, 720, 25.0, 4.0, 0.5, 1, "cb")[0])
        assert "rotate=" not in pgraph


    def test_the_size_ladder_follows_the_twin_past_the_entrance(self):
        """`scale` cannot be animated, so a photo that keeps growing after it
        lands (Ken Burns, and any per-photo motion that scales) is rendered as a
        ladder of held sizes. Two things have to be true: the ladder must reach
        the END of the photo's time on screen — sampling only the entrance left
        the last level open-ended and froze the zoom at the size the photo had
        when it landed, so the preview zoomed 8 % and the MP4 never moved — and
        every held size must stay within one quantisation bucket of the twin.
        """
        def levels_of(graph: str, i: int) -> list[tuple[int, int, list[tuple[float, float | None]]]]:
            """(W, H, windows) per level, in graph order."""
            single = re.search(rf"\[sp{i}f\](?:select='[^']*',)?scale=(\d+):(\d+)", graph)
            if single and f"[b{i}_0]" not in graph:
                return [(int(single.group(1)), int(single.group(2)), [(0.0, None)])]
            out = []
            for m in re.finditer(rf"\[b{i}_(\d+)\](?:select='[^']*',)?scale=(\d+):(\d+)", graph):
                k, w, h = m.group(1), int(m.group(2)), int(m.group(3))
                ov = re.search(rf"\[lv{i}_{k}\]overlay=x='[^']*':y='[^']*'(?::enable='([^']*)')?", graph)
                windows: list[tuple[float, float | None]] = []
                for part in (ov.group(1) or "").split("+"):
                    b = re.match(r"between\(t,([\d.-]+),([\d.-]+)\)", part)
                    g = re.match(r"gte\(t,([\d.-]+)\)", part)
                    if b:
                        windows.append((float(b.group(1)), float(b.group(2))))
                    elif g:
                        windows.append((float(g.group(1)), None))
                out.append((w, h, windows or [(0.0, None)]))
            return out

        def held_at(levels, t: float) -> tuple[int, int]:
            for w, h, windows in levels:
                for a, b in windows:
                    if t >= a and (b is None or t <= b):
                        return w, h
            raise AssertionError(f"no level covers t={t}")

        for anim in ("none", "fade", "pop"):
            for exit_mode in (None, "sweep"):
                spec = _spec("grid", anim, "4:3", 3, 5, hold=3, exit=exit_mode)
                spec["kenBurns"] = True
                item = {"collage": spec}
                norm = normalize_collage(item)
                dur = collage_duration(norm)
                lead = 0.5
                graph = "".join(collage_graph(item, 1280, 720, 25.0, dur, lead, 1, "cb")[0])
                levels = levels_of(graph, 0)
                # the twin's scale at the first and the last frame the photo
                # shows — with an exit the ladder stops when the photo is gone,
                # which is before the slide ends
                ends = [b for _w, _h, ws in levels for _a, b in ws]
                cover = lead + dur if any(b is None for b in ends) else max(ends)
                # …measured from the first frame the photo is composited on, which is
                # where its window now starts: the ladder no longer covers the frames
                # before the arrival, because nothing of the photo is on screen there
                t_first = min([a for _w, _h, ws in levels for a, _b in ws] or [lead + 1 / 25])
                t_last = min(lead + dur, cover) - 1 / 25
                s_first = photo_state(norm, 0, t_first, lead, 16 / 9)["scale"]
                s_last = photo_state(norm, 0, t_last, lead, 16 / 9)["scale"]
                w_first, h_first = held_at(levels, t_first)
                w_last, h_last = held_at(levels, t_last)
                if s_last > s_first + 0.02:
                    # the render must have grown by what the twin says it grows
                    self.assertAlmostEqual(w_last / w_first, s_last / s_first, delta=0.03,
                                           msg=(anim, exit_mode, levels))
                    self.assertAlmostEqual(h_last / h_first, s_last / s_first, delta=0.03,
                                           msg=(anim, exit_mode, levels))
                # every held size implies the same resting canvas, within a
                # bucket — measured at the moment a level TAKES OVER, since a
                # level holds the size the twin had when its window opened
                implied_w, implied_h = [], []
                for w, h, windows in levels:
                    for a, _b in windows:
                        # each level measured at its own window's opening, which since
                        # the envelope is what it was sampled from — for the first
                        # level that is the rest pose at the arrival, and the size
                        # below it holds is that same rest pose, so they still agree
                        t = min(a, t_last)
                        st = photo_state(norm, 0, t, lead, 16 / 9)
                        implied_w.append(w / (st["scale"] * st["scaleX"]))
                        implied_h.append(h / st["scale"])
                buckets = ladder_buckets(round(sum(implied_w) / len(implied_w)),
                                         round(sum(implied_h) / len(implied_h)))
                for implied in (implied_w, implied_h):
                    spread = (max(implied) - min(implied)) / min(implied)
                    self.assertLess(spread, 1.5 / buckets + 0.005,
                                    msg=(anim, exit_mode, spread, buckets, levels))
                # the entrance keeps its per-frame sizes (a spring crosses many
                # distinct ones), but the slow tail must stay coarse: that is the
                # whole point of quantising it
                entrance_end = photo_start(norm, 0, lead) + ENTRANCE_LENGTH[norm["animation"]]
                tail_levels = sum(1 for _w, _h, ws in levels if ws[0][0] >= entrance_end - 1e-9)
                self.assertLessEqual(tail_levels, 10, msg=(anim, exit_mode, levels))
                self.assertLessEqual(len(levels), 26, msg=(anim, exit_mode, levels))

        # without Ken Burns the ladder is the entrance's, exactly as before: the
        # size it settles on is the resting canvas and stays there
        plain = _spec("grid", "pop", "4:3", 3, 5, hold=3)
        graph = "".join(collage_graph({"collage": plain}, 1280, 720, 25.0,
                                     collage_duration(normalize_collage({"collage": plain})),
                                     0.5, 1, "cb")[0])
        levels = levels_of(graph, 0)
        w, h, windows = levels[-1]
        self.assertIsNone(windows[-1][1], "the settled level runs to the end")
        norm = normalize_collage({"collage": plain})
        rest = photo_state(norm, 0, collage_duration(norm), 0.5, 16 / 9)
        self.assertAlmostEqual(rest["scale"], 1.0, delta=1e-9)


    def test_graph_ladder_handles_repeated_settle_size(self):
        """The entrance's settle size often repeats a size it crossed earlier —
        outBack passes through scale 1.0 on the way up and settles there — which
        merges the final (open-ended) run into an early level's windows. That
        level is not last in first-appearance order, so the open window must be
        handled wherever it lands (regression: min(None, t_end) raised TypeError
        and pop+deal previews died at 2%)."""
        def merged_count(spec, fps):
            lines, last = collage_graph({"collage": spec}, 1280, 720, fps, 4.0, 0.5, 1, "cb")
            return sum(1 for l in lines if "enable='" in l
                       and "+" in l.split("enable='")[1].split("'")[0]), last
        base = {"photos": [{"path": "/photos/p0.jpg"}, {"path": "/photos/p1.jpg"},
                           {"path": "/photos/p2.jpg"}],
                "layout": "grid", "animation": "pop", "shape": "4:3", "seed": 1, "hold": 2}
        n, last = merged_count(base, 24.0)                     # no exit: open window
        assert n >= 1 and last == "o2"
        n, last = merged_count({**base, "exit": "deal"}, 24.0)  # exit: windowed to t_end
        assert n >= 1 and last == "o2"
        # the open window resolves to gte/between, never to a bare None
        g = "".join(collage_graph({"collage": {**base, "exit": "deal"}}, 1280, 720, 24.0, 4.0, 0.5, 1, "cb")[0])
        assert "None" not in g


    def test_graph_none_without_collage(self):
        assert collage_graph({"collage": {"photos": []}}, 1280, 720, 25.0, 3.0, 0.0, 1, "cb") is None
        assert collage_graph({}, 1280, 720, 25.0, 3.0, 0.0, 1, "cb") is None

    def test_photo_frame_defaults_and_override(self):
        d = photo_frame({}, None)
        assert d["shape"] == "rect" and abs(d["width"] - 0.5) < TOL and d["color"] == "#ffffff" and d["shadow"] is True
        assert abs(d["radius"] - 5.0) < TOL
        assert abs(photo_frame({"frame": {"shape": "none"}}, None)["width"] - 0.5) < TOL
        spec = {"frame": {"shape": "circle", "width": 6, "color": "#00ff00", "shadow": False}}
        assert photo_frame(spec, None)["shape"] == "circle"
        assert photo_frame(spec, {"frame": {"shape": "heart"}})["shape"] == "heart"
        assert abs(mat_height(34, "4:3", 16 / 9) - mat_height(34, "4:3", 16 / 9, {"shape": "rect"})) < TOL

    def test_new_layouts_place_photos(self):
        for layout in ("honeycomb", "zigzag", "arc", "photowall", "booth", "silhouette", "cube"):
            spec = _spec(layout, "none", "4:3", 6, 5)
            pls = placements(spec, 16 / 9)
            assert len(pls) == 6, layout
            for pl in pls:
                assert 0 <= pl["cx"] <= 100 and 0 <= pl["cy"] <= 100, (layout, pl)
                assert 6 <= pl["w"] <= 80, (layout, pl)

    def test_graph_shape_mask_and_no_shadow(self):
        item = {"collage": {**_spec("grid", "none", "4:3", 2, 1),
                            "frame": {"shape": "heart", "color": "#ff88aa", "width": 3, "shadow": False}}}
        built = collage_graph(item, 1280, 720, 25.0, 3.0, 0.0, 1, "cb")
        assert built is not None
        graph = "".join(built[0])
        assert "geq=" in graph and "0xff88aa" in graph
        assert "boxblur" not in graph

    def test_every_decorative_frame_shape_has_a_render_mask(self):
        shapes = ("rounded", "circle", "oval", "heart", "star", "diamond", "hexagon",
                  "triangle", "octagon", "cloud", "arch", "ticket")
        for shape in shapes:
            item = {"collage": {**_spec("grid", "none", "4:3", 1, 1),
                                "frame": {"shape": shape, "shadow": False}}}
            built = collage_graph(item, 1280, 720, 25.0, 3.0, 0.0, 1, "cb")
            assert built is not None
            assert "geq=" in "".join(built[0]), shape
