"""FFmpeg slideshow renderer.

Timeline inputs are normalized to a common frame size, pixel format, frame
rate, time base and timestamp origin. Each visual transition is then rendered
as an isolated two-input xfade unit;
the compatible units are joined by FFmpeg's concat demuxer. This avoids the
performance and reliability problems of a long, serial xfade filter chain.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from .colour import SCALE_COLOUR, TIMELINE_COLOUR_ARGS, TIMELINE_COLOURSPACE  # noqa: F401
from .chapters import chapter_marks, ffmetadata
from .collage import bg_blur_radius, bg_fit_filter, collage_background, collage_graph, collage_inputs, normalize_collage
from .config import Settings
from .database import Database, utcnow
from .ffmpeg_argv import graph_script_command, oversized_graph_positions, probe_graph_script_flag, remove_quietly
from .filter_values import quote_filter_value
from .media import VIDEO_EXTENSIONS, UnsafePath, mounted_path, source_path
from .media_probe import whole_video
from .picture_crop import crop_filters, lasso_graph, lasso_inputs, lasso_mask_pgm, lasso_plan, normalize_crop
from .picture_filters import picture_look
from .font_registry import font_files
from . import karaoke as karaoke_mod
from .text_effects import (
    LayeredText, karaoke_document, karaoke_overlay_filter,
    build_text_overlay, normalize_text_window, overlay_plan, plan_engine,
)
from .text_motion import BgChange, build_text_motion_overlay, has_stack, stack_fallback_fields

log = logging.getLogger(__name__)

KEN_BURNS_MAX_ZOOM = 1.12
# Per-slide Ken Burns strength: the zoom factor the motion reaches by the end
# of the hold (or holds constant while panning). Clamped so a picture can never
# be pushed past its edges; 1.12 is the historical fixed value.
KEN_BURNS_MIN_STRENGTH, KEN_BURNS_MAX_STRENGTH = 1.02, 1.35


def ken_burns_settings(item: dict[str, Any]) -> dict[str, Any] | None:
    """Normalised per-slide Ken Burns settings, or None when the slide has no motion.

    ``effect`` selects the motion ("Ken Burns · Zoom in / Zoom out / Pan left /
    Pan right / Pan up / Pan down"); ``kenBurnsZoom`` is the strength (target
    zoom factor, default KEN_BURNS_MAX_ZOOM); ``kenBurnsX``/``kenBurnsY`` place
    the focus point of a zoom in percent of the picture (default 50/50 =
    centre). Pans ignore the focus point: they always travel edge to edge.
    Anything malformed falls back to the defaults, never to an error.
    """
    if item.get("type", "image") != "image":
        return None
    effect = str(item.get("effect", ""))
    if not effect.startswith("Ken Burns"):
        return None
    def _num(key: str, default: float, low: float, high: float) -> float:
        try:
            value = float(item.get(key, default))
        except (TypeError, ValueError):
            return default
        if value != value:
            return default
        return min(high, max(low, value))
    if "Zoom out" in effect: motion = "zoom-out"
    elif "Pan left" in effect: motion = "pan-left"
    elif "Pan right" in effect: motion = "pan-right"
    elif "Pan up" in effect: motion = "pan-up"
    elif "Pan down" in effect: motion = "pan-down"
    else: motion = "zoom-in"
    return {
        "motion": motion,
        "zoom": round(_num("kenBurnsZoom", KEN_BURNS_MAX_ZOOM, KEN_BURNS_MIN_STRENGTH, KEN_BURNS_MAX_STRENGTH), 4),
        "x": round(_num("kenBurnsX", 50.0, 0.0, 100.0), 2),
        "y": round(_num("kenBurnsY", 50.0, 0.0, 100.0), 2),
    }


def ken_burns_filter(settings: dict[str, Any], width: int, height: int, fps: int, duration: float) -> str:
    """zoompan expression for one slide: reaches the strength exactly at the end of the hold.

    ``on`` is zoompan's output frame counter, so progress ``p = on / frames``
    runs 0→1 over the segment regardless of its length — a 3 s and a 12 s slide
    both complete the same motion instead of sharing one fixed per-frame step.
    Zooms anchor on the focus point (percent of the picture); pans keep the
    strength as a constant zoom and slide the window from one edge to the other.
    """
    zoom = format_ffmpeg_number(settings["zoom"])
    frames = max(1, int(round(max(0.2, duration) * fps)))
    p = f"min(1,on/{frames})"
    motion = settings["motion"]
    if motion in ("zoom-in", "zoom-out"):
        z = f"1+({zoom}-1)*{p}" if motion == "zoom-in" else f"{zoom}-({zoom}-1)*{p}"
        fx, fy = format_ffmpeg_number(settings["x"] / 100.0), format_ffmpeg_number(settings["y"] / 100.0)
        # Keep the focus point where it is while the window shrinks around it:
        # window origin = focus - focus * window size (clamped inside the frame).
        x = f"max(0,min(iw-iw/zoom,iw*{fx}-iw/zoom*{fx}))"
        y = f"max(0,min(ih-ih/zoom,ih*{fy}-ih/zoom*{fy}))"
    else:
        z = zoom
        if motion == "pan-left":      # picture moves left: window travels right→left
            x, y = f"(iw-iw/zoom)*(1-{p})", "(ih-ih/zoom)/2"
        elif motion == "pan-right":
            x, y = f"(iw-iw/zoom)*{p}", "(ih-ih/zoom)/2"
        elif motion == "pan-up":
            x, y = "(iw-iw/zoom)/2", f"(ih-ih/zoom)*(1-{p})"
        else:                         # pan-down
            x, y = "(iw-iw/zoom)/2", f"(ih-ih/zoom)*{p}"
    return f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={width}x{height}:fps={fps}"
RESOLUTIONS = {
    "4K UHD · 2160p": (3840, 2160), "Full HD · 1080p": (1920, 1080),
    "HD · 720p": (1280, 720), "SD · 480p": (854, 480),
}
XFADE = {
    "Fade":"fade", "Fade black":"fadeblack", "Fade white":"fadewhite", "Fade grays":"fadegrays", "Fade fast":"fadefast", "Fade slow":"fadeslow",
    "Dissolve":"dissolve", "Distance":"distance", "Pixelize":"pixelize", "H blur":"hblur",
    "Wipe left":"wipeleft", "Wipe right":"wiperight", "Wipe up":"wipeup", "Wipe down":"wipedown", "Wipe top-left":"wipetl", "Wipe top-right":"wipetr", "Wipe bottom-left":"wipebl", "Wipe bottom-right":"wipebr",
    "Slide left":"slideleft", "Slide right":"slideright", "Slide up":"slideup", "Slide down":"slidedown", "Smooth left":"smoothleft", "Smooth right":"smoothright", "Smooth up":"smoothup", "Smooth down":"smoothdown",
    "Circle crop":"circlecrop", "Rectangle crop":"rectcrop", "Circle open":"circleopen", "Circle close":"circleclose", "Vertical open":"vertopen", "Vertical close":"vertclose", "Horizontal open":"horzopen", "Horizontal close":"horzclose", "Radial":"radial",
    "Diagonal top-left":"diagtl", "Diagonal top-right":"diagtr", "Diagonal bottom-left":"diagbl", "Diagonal bottom-right":"diagbr", "Horizontal left slice":"hlslice", "Horizontal right slice":"hrslice", "Vertical up slice":"vuslice", "Vertical down slice":"vdslice",
    "Squeeze horizontal":"squeezeh", "Squeeze vertical":"squeezev", "Zoom in":"zoomin", "Horizontal left wind":"hlwind", "Horizontal right wind":"hrwind", "Vertical up wind":"vuwind", "Vertical down wind":"vdwind",
    "Cover left":"coverleft", "Cover right":"coverright", "Cover up":"coverup", "Cover down":"coverdown", "Reveal left":"revealleft", "Reveal right":"revealright", "Reveal up":"revealup", "Reveal down":"revealdown",
}

# GL transitions (gl-transitions.com catalogue) are ported into the custom ffmpeg
# via ffmpeg-patch/xfade-easing.h. The authoritative catalogue (id, friendly label,
# group, params, defaults) lives in registry/transitions.json, shared with the
# frontend so both sides never drift. Friendly labels are what saved projects
# store; ids are what ffmpeg receives (xfade-easing dispatch is case-insensitive).
def _registry_candidates() -> list[Path]:
    cands: list[Path] = []
    env = os.environ.get("SLIDESHOW_REGISTRY")
    if env:
        cands.append(Path(env))
    here = Path(__file__).resolve()
    cands.append(here.parents[2] / "registry" / "transitions.json")  # repo checkout
    cands.append(Path("/app/registry/transitions.json"))             # Docker image
    cands.append(Path.cwd() / "registry" / "transitions.json")
    return cands


def _load_gl_registry() -> tuple[frozenset[str], dict[str, str]]:
    for path in _registry_candidates():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        entries = data.get("gl") if isinstance(data, dict) else None
        if not entries:
            continue
        ids: set[str] = set()
        labels: dict[str, str] = {}
        for e in entries:
            tid, label = str(e.get("id", "")).strip(), str(e.get("label", "")).strip()
            if not tid.startswith("gl_") or not label or tid in ids or label in labels:
                continue
            ids.add(tid)
            labels[label] = tid
        if ids:
            log.info("Loaded %d GL transitions from %s", len(ids), path)
            return frozenset(ids), labels
    log.warning("registry/transitions.json not found; GL transition catalogue unavailable")
    return frozenset(), {}


GL_TRANSITIONS, GL_FRIENDLY_TO_ID = _load_gl_registry()
GL_ID_TO_FRIENDLY = {v: k for k, v in GL_FRIENDLY_TO_ID.items()}


def parse_number(label: str, fallback: float) -> float:
    match = re.search(r"([\d.]+)", label or "")
    return float(match.group(1)) if match else fallback


# The hop that hands the GPU its frames, and the format it expects to receive.
#
# VA-API encodes take NV12 — one luma plane plus a *half-resolution interleaved*
# chroma plane. The software pipeline works in planar YUV420P. Uploading planar
# frames to a surface the encoder then reads as semi-planar **does not fail**: every
# chroma sample is simply reinterpreted, so the movie comes out as colour confetti
# while its container still reports `yuv420p(tv, bt709)`, `complete: true`, correct
# size, correct SAR — and every metadata check anyone can write passes. Low-power
# VDENC entrypoints (Apollo Lake, the DS918+) are the ones that do this quietly.
#
# This is one constant because the probe and the render must not disagree about it.
# The probe verified this host's encoder by encoding NV12 while the render uploaded
# YUV420P — so "verified — pixels match libx264" was true, meaningless, and three
# fixes in a row changed nothing the user could see.
HW_UPLOAD_GRAPH = "format=nv12,hwupload"


def upload_graph(encoder: str) -> str:
    """The tail every stitched part's filter graph ends with, for this encoder.

    Chosen by the encoder rather than spelled out at each call site, because there is
    no version of "mostly the same graph" that is safe here: the format has to match
    what the encoder reads, on every part, or the join is garbage.
    """
    return f",{HW_UPLOAD_GRAPH}" if encoder == "h264_vaapi" else ",format=yuv420p"


# "Fit slideshow to audio" may stretch holds to fill a longer soundtrack and trim them
# to match a shorter one. It must not do the second without limit: below about a second a
# still is a flash, and a show whose photos have all collapsed onto the `max(.2, …)`
# floor is not "fitted", it is a strobe of fragments that a viewer describes as
# scrambled. The editor still displays the configured timings, so the discrepancy looks
# like the render ignoring the project — which, at that point, it is.
MIN_FIT_HOLD = 1.0


def intermediate_pin(fps: int) -> list[str]:
    """The H.264 parameters every stitched part is pinned to — and every probe uses.

    They live here, not inside `encode_args_for`, so the encoder probe can pass the
    same flags the render will. Profile, level, GOP and timescale are exactly where a
    driver's edge cases live, so a probe without them would certify a code path that
    no render ever takes.
    """
    return ["-profile:v", "high", "-level", "4.1", "-bf", "0", "-g", str(fps * 2), "-keyint_min", str(fps * 2),
            "-video_track_timescale", "90000"]


def vaapi_qp_for_bitrate(mbps: float) -> int:
    """Map a GUI bitrate preset to a CQP quantizer.

    Some Intel iGPUs (the DS918+'s Apollo Lake low-power VDENC entrypoint)
    only accept constant-QP rate control, so the bitrate presets cannot be
    passed through. Lower QP = higher quality = higher bitrate.
    """
    if mbps >= 20:
        return 18
    if mbps >= 12:
        return 20
    if mbps >= 8:
        return 23
    return 26


def xfade_name(label: str) -> str:
    if not label:
        return "fade"
    # Direct gl_* identifiers (custom ffmpeg) are passed through unchanged
    if label in GL_TRANSITIONS:
        return label
    if label.startswith("gl_"):
        return label
    # Friendly GL names from the UI (GL · Cube) -> ffmpeg id
    if label in GL_FRIENDLY_TO_ID:
        return GL_FRIENDLY_TO_ID[label]
    if label.startswith("GL ") or label.startswith("GL ·"):
        # try normalised
        norm = label.strip()
        if norm in GL_FRIENDLY_TO_ID:
            return GL_FRIENDLY_TO_ID[norm]
        # fallback: strip prefix and lower
        return "dissolve" if label.startswith("GL") else "fade"
    # Native XFADE catalogue
    if label in XFADE:
        return XFADE[label]
    # Legacy GLSL prefix from old stock path
    if label.startswith("GLSL"):
        return "dissolve"
    return "fade"


def _parse_xfade_help(text: str) -> set[str]:
    """Transition constant names from `ffmpeg -h filter=xfade` output.

    Stock FFmpeg declares `transition <int>` and lists each constant with its
    numeric value; the xfade-easing build declares `transition <string>` and
    lists the same constants without a number. Both layouts are handled.
    """
    block = re.search(r"^\s*transition\s+<(?:int|string)>[^\n]*\n(.*?)^\s*duration\s+<duration>", text, re.S | re.M)
    if not block:
        return set()
    names = {name for name in re.findall(r"^\s+(\w+)\s+(?:-?\d+\s+)?\.\.", block.group(1), re.M) if name != "custom"}
    if names and "easing" in text.lower():
        # The custom build accepts every ported GL transition by name but does
        # not enumerate them in the help text; advertise them so resolve_xfade
        # does not downgrade gl_* picks to dissolve.
        names |= GL_TRANSITIONS
    return names


def probe_xfade_transitions(ffmpeg_bin: str) -> set[str]:
    """Transitions the installed FFmpeg build actually supports.

    Many NAS packages ship FFmpeg 5.x, whose xfade lacks the wind/cover/reveal
    catalogue. Returns an empty set when detection is impossible.
    """
    try:
        result = subprocess.run([ffmpeg_bin, "-hide_banner", "-h", "filter=xfade"], capture_output=True, text=True, timeout=10)
    except Exception:
        return set()
    return _parse_xfade_help(f"{result.stdout or ''}\n{result.stderr or ''}")


def probe_xfade_has_easing(ffmpeg_bin: str) -> bool:
    """Whether the installed xfade supports the custom `easing`/`reverse` options."""
    try:
        result = subprocess.run([ffmpeg_bin, "-hide_banner", "-h", "filter=xfade"], capture_output=True, text=True, timeout=10)
    except Exception:
        return False
    text = f"{result.stdout or ''}\n{result.stderr or ''}".lower()
    return "easing" in text and "reverse" in text


def parse_transition_label(label: str) -> tuple[str, dict[str, str]]:
    """Split a label like 'gl_cube' or 'gl_cube(persp=0.7,unzoom=0.3)' into id + params."""
    if not label:
        return "fade", {}
    label = label.strip()
    if "(" in label and label.endswith(")"):
        try:
            name, rest = label.split("(", 1)
            rest = rest[:-1]
            params: dict[str,str] = {}
            # split by comma or colon or semicolon
            for part in re.split(r"[,;]", rest):
                part=part.strip()
                if not part:
                    continue
                if "=" in part:
                    k,v = part.split("=",1)
                    params[k.strip()] = v.strip()
                elif ":" in part:
                    # allow colon as separator key:value? fallback
                    k,v = part.split(":",1)
                    params[k.strip()] = v.strip()
            return name.strip(), params
        except Exception:
            return label, {}
    return label, {}


def format_transition_params(ffmpeg_id: str, params: dict[str, Any] | None) -> str:
    """Build 'gl_cube(persp=0.7,unzoom=0.3)' preserving raw values (colours, numbers)."""
    if not params:
        return ffmpeg_id
    cleaned = {}
    for k, v in params.items():
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        # keep as string; strip whitespace
        cleaned[k.strip()] = str(v).strip()
    if not cleaned:
        return ffmpeg_id
    inner = ",".join(f"{k}={v}" for k, v in cleaned.items())
    return f"{ffmpeg_id}({inner})"


def quote_xfade_value(value: str) -> str:
    """Quote an xfade option value so FFmpeg's filtergraph parser keeps it whole.

    Inside a -filter_complex string an unquoted ',' ends the current filter
    and ':' ends the current option, so 'gl_cube(persp=0.7,unzoom=0.3)' or
    'cubic-bezier(0.25,0.1,0.25,1)' would be split into garbage ("No such
    filter: '0.1'"). Wrapping the value in single quotes is the documented
    xfade-easing form (transition='gl_cube(...)':easing='cubic-bezier(...)').
    Plain identifiers are left unquoted so existing graphs/tests are unchanged.
    """
    return quote_filter_value(value)


class RenderError(RuntimeError):
    pass


class OutputExistsError(RuntimeError):
    """A render target already exists and the user has not acknowledged overwriting it."""


_FFMPEG_ERROR_RE = re.compile(
    r"(error|invalid|failed|no such file|permission denied|does not contain any|"
    r"unrecognized|not found|could not|unable to|no such filter|unknown encoder|conversion failed)",
    re.I,
)


def _short_label(name: str, limit: int = 42) -> str:
    name = name.strip() or "unnamed"
    return name if len(name) <= limit else name[: limit - 1] + "…"


def _ui_path(item: dict[str, Any]) -> str:
    """Project-facing path (`/photos/...`) rather than the host mount path."""
    path = str(item.get("path", "")).replace("\\", "/")
    name = str(item.get("name", ""))
    if name and Path(path.rstrip("/")).name == name:
        return path
    if path and name:
        return f"{path.rstrip('/')}/{name}"
    return path or name


def _slide_stage_label(item: dict[str, Any], index: int, total: int) -> str:
    """Human-readable '3/12: beach.jpg — /photos/beach.jpg' for progress and logs.

    Title frames have no file; they show the caption instead. The label is kept
    short (no more than ~64 chars) so the stage column stays readable, yet it
    always contains the slide number — the single most useful field when a
    render fails on one clip.
    """
    named = _short_label(str(item.get("title") or "").strip(), 32)
    if named:
        # A6: a slide somebody named is announced by that name. The number stays in front, because
        # it is still what locates the clip when a render fails on one.
        # a photo or movie is still worth locating by path; a generated frame has no file, and
        # "Generated frame/Text frame" after somebody's own name is noise, not information
        via = _ui_path(item) if item.get("type") not in ("title", "collage") else ""
        return f"{index + 1}/{total}: {named} — {via}" if via and via != named else f"{index + 1}/{total}: {named}"
    name = str(item.get("name") or item.get("path") or "slide")
    if item.get("type") in ("title", "collage"):
        text = str(item.get("text") or "").strip()
        collage = normalize_collage(item)
        if collage is not None:
            base = f"Collage · {len(collage['photos'])} photos"
            suffix = f" · “{_short_label(text, 24)}”" if text else ""
            return f"{index + 1}/{total} — {base}{suffix}"
        text = _short_label(text, 28) if text else "Text frame"
        return f"{index + 1}/{total} — Title “{text}”"
    label = _short_label(name, 32)
    via = _ui_path(item)
    if via and via != name and via != label:
        # via is already the mounted path; keep it so the user can locate the file
        return f"{index + 1}/{total}: {label} — {via}"
    return f"{index + 1}/{total}: {label}"


def _transition_stage_label(a: dict[str, Any], b: dict[str, Any], idx: int, total: int, duration: float) -> str:
    """'2 → 3/12: beach.jpg → sunset.jpg [Dissolve 0.8s]' for timeline progress."""
    left = _short_label(str(a.get("name") or a.get("path") or f"#{idx + 1}"), 18)
    right = _short_label(str(b.get("name") or b.get("path") or f"#{idx + 2}"), 18)
    name = str(a.get("transition") or "Fade")
    return f"{idx + 1} → {idx + 2}/{total}: {left} → {right} [{name} {format_ffmpeg_number(duration)}s]"


def _probe_reason_from_ffprobe(output: str, path: Path) -> str:
    """Pick a short, human-readable reason out of ffprobe's stderr/stdout."""
    for raw in (output or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        for prefix in (f"{path}: ", f"{path.name}: "):
            if line.startswith(prefix):
                line = line[len(prefix):].strip()
        match = re.search(r"Error opening input:\s*(.+)$", line)
        if match:
            return match.group(1).strip()
        return line
    return "unreadable media"


def _probe_readable(path: Path, ffprobe_bin: str, timeout: float = 30.0, retries: int = 2, retry_delay: float = 0.75) -> str | None:
    """Return a short reason if `path` cannot be read as media, else None.

    Missing and empty (0-byte) files are rejected without spawning ffprobe.
    Cloud-synced mounts (Synology on-demand sync, etc.) can briefly report a
    0-byte placeholder while the real content hydrates, so an empty file is
    re-stat'ed a few times before being declared unreadable.  If ffprobe is
    not installed the content probe is skipped so a render can still start;
    FFmpeg remains the final judge.
    """
    if not path.exists():
        return "file is missing"
    if path.is_dir():
        return "is a folder, not a media file"
    if not path.is_file():
        return "not a file"
    for attempt in range(retries + 1):
        try:
            size = path.stat().st_size
        except OSError as exc:
            return f"cannot stat file ({exc})"
        if size != 0:
            break
        if attempt < retries:
            time.sleep(retry_delay)
    else:
        return "file is empty (0 bytes)"
    probe = shutil.which(ffprobe_bin)
    if not probe:
        return None
    try:
        result = subprocess.run(
            [probe, "-hide_banner", "-v", "error",
             "-show_entries", "format=format_name",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        # A slow/networked volume can exceed even a generous timeout while
        # the disk spins up. Give the probe one more chance before failing.
        try:
            result = subprocess.run(
                [probe, "-hide_banner", "-v", "error",
                 "-show_entries", "format=format_name",
                 "-of", "default=nw=1:nk=1", str(path)],
                capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return "ffprobe timed out"
        except OSError as exc:
            return f"ffprobe could not start ({exc})"
    except OSError as exc:
        return f"ffprobe could not start ({exc})"
    if result.returncode == 0:
        return None
    return _probe_reason_from_ffprobe(f"{result.stderr or ''}\n{result.stdout or ''}", path)


def _summarize_ffmpeg_log(text: str, *, max_lines: int = 8) -> str:
    """Return the actionable FFmpeg error lines instead of a raw 5k-char tail."""
    tail = text[-12_000:] if len(text) > 12_000 else text
    picked: list[str] = []
    seen: set[str] = set()
    for raw in tail.splitlines():
        line = raw.strip()
        if not line or line.startswith("$ "):
            continue
        if not _FFMPEG_ERROR_RE.search(line):
            continue
        key = line[:200]
        if key in seen:
            continue
        seen.add(key)
        picked.append(line if len(line) <= 240 else line[:237] + "...")
        if len(picked) >= max_lines:
            break
    if picked:
        return "\n".join(picked)
    fallback = [ln.strip() for ln in tail.splitlines() if ln.strip() and not ln.startswith("$ ")]
    return "\n".join(fallback[-6:]) if fallback else "No FFmpeg error details were captured."


def format_ffmpeg_number(value: float) -> str:
    """Stable FFmpeg numeric literal — strips binary float noise (4.999999 → 5)."""
    return f"{round(float(value), 6):g}"


def _even(value: float) -> int:
    """Nearest even pixel count — libx264/yuv420p rejects odd dimensions."""
    return max(2, int(value) // 2 * 2)


def fill_frame_filter(width: int, height: int, fps: int) -> str:
    """Cover the frame, cropping the overflowing edges (videos, title cards)."""
    return f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,fps={fps}"


def timeline_frame_filter(width: int, height: int) -> str:
    """Normalize a decoded segment to the renderer's common timeline frame.

    Most segment graphs already produce the requested canvas size, but a few
    filters/media combinations can leave an intermediate at its source size
    (for example, a 642x188 collage frame). FFmpeg's xfade requires matching
    dimensions and the concat stage expects every part to have one video
    geometry. Fit the complete image, pad any leftover canvas with black, and
    normalize the pixel format before encoding each hold/transition part.

    The colour *description* is normalized here too, because this is the one filter
    every stitched part passes through: a photo decoded from JPEG arrives as
    `yuvj420p(pc, bt470bg)` — full range, 601 matrix — while a movie arrives as
    limited-range `yuv420p`, and `format=` alone keeps a still's tags. Without the
    explicit range and matrix conversion, the hold cut from that photo is the single
    part of the timeline declaring something else than all the others — and a stitched
    MP4 can only carry one description, which is the first part's. The player then
    shows the *movies* with the photo's range and matrix (measured on a real FFmpeg:
    the same encoded frame reads back as RGB 70,0,0 on its own and 78,15,16 after the
    stitch). That is the "colours are wrong / picture is garbage as soon as the text
    is on" report: `textEnabled` decides whether the JPEG-derived slide enters the
    timeline at all, since the fast preview skips text-free holds.
    """
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:"
        f"{SCALE_COLOUR},"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuv420p"
    )


# The colour rule lives in app/colour.py, shared with the browser-facing proxies so a
# proxy cannot look different from the render it stands in for; it is imported at the
# top of this module, which is where the timeline filter and the encoder probes below
# read it. docs/timeline-colour-normalisation.md explains what it is for.
#
# Every encoder probe is judged on pixels, not on an exit code. A GPU driver can
# "succeed" at encoding and hand back mosaic: FFmpeg reports nothing wrong, the file
# plays, the header is honest, and the picture is confetti.
#
# What that first check could not see, on a real user's box, is the size of the work.
# It encoded flat bars at 320x240 and matched libx264 to within 0.4 — while the same
# driver ruined 1920x1080 frames of photographic detail. A bar chart has no detail to
# lose and a 320-pixel frame gives a broken scaler nothing to get wrong, so the test
# passed and every render since came out blocky. Three things therefore have to be
# hard, not just present:
#
#   * the content — `testsrc2` is high-entropy, moving detail, the sort of thing
#     motion estimation and deblocking loops choke on;
#   * the geometry — the canvas the render will actually use, and 16-pixel block
#     alignment preserved by cropping instead of scaling;
#   * the flags — profile, level, GOP and rate control, because those are what the
#     render passes and a probe that omits them certifies a code path nobody takes.
#
# (`x`, not `:`, between the dimensions: lavfi separates *options* with `:`, so
# `size=320:240` is a parse error — which a stub never notices and a real FFmpeg
# refuses outright.)
#
# And two measurements, because mean error alone forgives a lot: how far the decoded
# frames sit from what went in, and how *blocky* they came back.
VERIFY_PATTERN = "testsrc2=size={width}x{height}:rate=25:duration=0.5"
VERIFY_MIN_SIZE = (640, 384)      # below this a driver has too little to get wrong
VERIFY_MAX_SIZE = (1920, 1080)    # above this a probe costs more than it is worth
VERIFY_FRAMES = 3
VERIFY_PROBE_WIDTH = 480          # measured on a full-resolution crop, never a scale
VERIFY_PROBE_HEIGHT = 360
VERIFY_MAX_MEAN_DELTA = 10.0      # absolute floor for the error verdict
VERIFY_DELTA_RATIO = 3.0          # …or this many times worse than libx264, whichever is larger
VERIFY_MAX_BLOCKINESS = 4.0       # absolute floor for the blockiness verdict
VERIFY_BLOCKINESS_RATIO = 2.5     # …or this many times the reference's, whichever is larger

# What `ffprobe` must agree on before parts may meet in one -c:v copy stitch. The last
# element of a signature is always the extradata (SPS/PPS), so the colour tags sit
# between the geometry and the bytes that describe it.
SIGNATURE_FIELDS = ("codec_name", "profile", "level", "pix_fmt", "width", "height",
                    "color_range", "color_space", "color_primaries", "color_transfer")


# Bundled fonts (public/fonts in the repo, copied to FONTS_DIR in the image).
# Single source: registry/fonts.json (generated by scripts/build_fonts.py), the
# same catalogue the editor's font picker reads (src/fonts.ts).
FONT_FILES: dict[str, dict[str, str]] = font_files()
DEJAVU_DIR = Path("/usr/share/fonts/truetype/dejavu")
DEJAVU_FILES = {"Regular": "DejaVuSans.ttf", "Bold": "DejaVuSans-Bold.ttf", "Italic": "DejaVuSans-Oblique.ttf", "BoldItalic": "DejaVuSans-BoldOblique.ttf"}


def font_file(family: str, bold: bool, italic: bool, fonts_dir: Path) -> str:
    """Resolve a family + style to a TTF path FFmpeg drawtext can open.

    Falls back within the family (no italic cut -> upright of same weight),
    then to DejaVu Sans so a missing file never fails a render. Family names
    are matched case-insensitively and ignoring spaces, so both "Open Sans"
    and "OpenSans" work.
    """
    style = ("Bold" if bold else "") + ("Italic" if italic else "") or "Regular"
    order = {
        "Regular": ["Regular", "Bold"],
        "Bold": ["Bold", "Regular"],
        "Italic": ["Italic", "Regular", "BoldItalic", "Bold"],
        "BoldItalic": ["BoldItalic", "Bold", "Italic", "Regular"],
    }[style]
    wanted = re.sub(r"\s+", "", family).lower()
    for name, styles in FONT_FILES.items():
        if re.sub(r"\s+", "", name).lower() != wanted:
            continue
        for candidate in order:
            file = styles.get(candidate)
            if file and (fonts_dir / file).exists():
                return str(fonts_dir / file)
        break
    for candidate in order:
        path = DEJAVU_DIR / DEJAVU_FILES[candidate]
        if path.exists():
            return str(path)
    return str(DEJAVU_DIR / DEJAVU_FILES["Regular"])


def frame_colour_change(item: dict[str, Any]) -> dict[str, Any] | None:
    """Two-colour text frame settings, mirroring the editor's clamping.

    Returns None for single-colour frames. Otherwise: `to` (hex), `transition`
    (friendly label), `time` (seconds, 0.2..hold) and `start` (seconds into
    the visible hold, kept so the change finishes before the frame ends).
    """
    first = str(item.get("frameBackground", "#30382a"))
    second = item.get("frameBackground2")
    if not isinstance(second, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", second) or second.lower() == first.lower():
        return None
    def _num(key: str, default: float) -> float:
        try:
            value = float(item.get(key, default))
        except (TypeError, ValueError):
            return default
        return value if value == value else default
    hold = max(0.2, _num("duration", 5.0))
    time = min(hold, max(0.2, _num("frameTransitionTime", 1.0)))
    start = min(max(0.0, hold - time), max(0.0, _num("frameTransitionStart", 0.0)))
    return {"to": second, "transition": str(item.get("frameTransition") or "Fade"), "time": round(time, 3), "start": round(start, 3)}


# EBU R128 loudness normalisation ------------------------------------------------
LOUDNESS_MIN, LOUDNESS_MAX, LOUDNESS_DEFAULT = -24.0, -8.0, -14.0


def _seconds(value: Any, fallback: float) -> float:
    """A project field read as a finite number of seconds, or `fallback`.

    Timings arrive from JSON, where anything can be in the slot: a string from a
    hand-edited project file, `null` from a field the editor never wrote, a `NaN`
    from a measurement that failed. Each of those used to be its own try/except at
    the call site, which is how a duration of `0` and a missing duration ended up
    meaning different things in one place and the same thing in another.
    """
    try:
        out = float(value)
    except (TypeError, ValueError):
        return fallback
    return out if math.isfinite(out) else fallback


def normalization_settings(soundtrack: dict[str, Any]) -> tuple[bool, float]:
    """(enabled, target LUFS) from the project's soundtrack settings.

    Normalisation is on by default; the target is clamped to the UI's range.
    """
    enabled = soundtrack.get("normalize", True)
    enabled = bool(enabled) if enabled is not None else True
    try:
        target = float(soundtrack.get("normalizeTarget", LOUDNESS_DEFAULT))
    except (TypeError, ValueError):
        target = LOUDNESS_DEFAULT
    if target != target:
        target = LOUDNESS_DEFAULT
    return enabled, max(LOUDNESS_MIN, min(LOUDNESS_MAX, target))


def parse_loudnorm_stats(stderr_text: str) -> dict[str, float] | None:
    """Extract the JSON block `loudnorm=print_format=json` writes to stderr."""
    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr_text, re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        stats = {key: float(data[key]) for key in ("input_i", "input_tp", "input_lra", "input_thresh")}
        if "target_offset" in data:
            stats["target_offset"] = float(data["target_offset"])
        return stats
    except (ValueError, KeyError, TypeError):
        return None


def loudnorm_filter(target: float, stats: dict[str, float] | None, true_peak: float = -1.5, lra: float = 11.0) -> str:
    """Second-pass (linear) loudnorm when measurements exist, dynamic otherwise.

    With measured values loudnorm applies a plain gain change, which keeps the
    music's dynamics intact; without them it falls back to its dynamic mode.
    Infinite/-inf measurements (silence) are treated as unmeasured.
    """
    base = f"loudnorm=I={format_ffmpeg_number(target)}:TP={format_ffmpeg_number(true_peak)}:LRA={format_ffmpeg_number(lra)}"
    if stats and all(abs(stats.get(key, float('inf'))) < 1e6 for key in ("input_i", "input_tp", "input_lra", "input_thresh")):
        base += (
            f":measured_I={format_ffmpeg_number(stats['input_i'])}:measured_TP={format_ffmpeg_number(stats['input_tp'])}"
            f":measured_LRA={format_ffmpeg_number(stats['input_lra'])}:measured_thresh={format_ffmpeg_number(stats['input_thresh'])}"
            f":offset={format_ffmpeg_number(stats.get('target_offset', 0.0))}:linear=true"
        )
    return base + ":print_format=none"


def track_edit_filter(track: dict[str, Any]) -> str:
    """Per-track cut/crop and fade filters, as a comma-terminated prefix.

    The editor stores `trimStart`/`trimEnd` (seconds in the source file) and
    `fadeIn`/`fadeOut` (seconds, measured inside the kept region). Only the
    kept region reaches the concat, so the soundtrack length — and the UI's
    total estimate — reflect the real audio time rather than the file length.
    Returns "" when the track is untouched.
    """
    def _num(key: str) -> float:
        try:
            value = float(track.get(key) or 0)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, value) if value == value else 0.0
    start, end, fade_in, fade_out = _num("trimStart"), _num("trimEnd"), _num("fadeIn"), _num("fadeOut")
    if end and end <= start:
        end = 0.0
    parts: list[str] = []
    if start or end:
        trim = f"atrim=start={format_ffmpeg_number(start)}"
        if end:
            trim += f":end={format_ffmpeg_number(end)}"
        parts += [trim, "asetpts=PTS-STARTPTS"]
    kept = (end - start) if end else None
    if kept is not None:
        fade_in = min(fade_in, kept)
        fade_out = min(fade_out, max(0.0, kept - fade_in))
    if fade_in > 0:
        parts.append(f"afade=t=in:st=0:d={format_ffmpeg_number(fade_in)}")
    if fade_out > 0:
        if kept is not None:
            parts.append(f"afade=t=out:st={format_ffmpeg_number(max(0.0, kept - fade_out))}:d={format_ffmpeg_number(fade_out)}")
        else:
            # Unknown length (no OUT point): reverse, fade in, reverse back.
            parts += ["areverse", f"afade=t=in:st=0:d={format_ffmpeg_number(fade_out)}", "areverse"]
    return "".join(part + "," for part in parts)


def soundtrack_fade_window(soundtrack: dict[str, Any], total_duration: float) -> tuple[float, float]:
    """User-chosen end-of-slideshow fade: (fade seconds, silence seconds).

    `fadeDuration` is how long the music takes to reach silence and `fadeTail`
    how much silence is kept before the final frame. Both are clamped so the
    fade never starts before the slideshow does; the silence is shortened
    first, then the fade itself.
    """
    def _num(key: str, default: float) -> float:
        try:
            value = float(soundtrack.get(key, default))
        except (TypeError, ValueError):
            return default
        return max(0.0, value) if value == value else default
    fade = _num("fadeDuration", 2.0)
    tail = _num("fadeTail", 0.0)
    total = max(0.0, float(total_duration))
    if fade + tail > total:
        tail = max(0.0, min(tail, total - fade))
        fade = min(fade, total - tail)
    return round(fade, 3), round(tail, 3)


def normalize_rotation(value: Any) -> int:
    """Clamp a stored photo rotation to one of 0/90/180/270 degrees clockwise."""
    try:
        degrees = int(round(float(value or 0)))
    except (TypeError, ValueError):
        return 0
    return ((degrees % 360) + 360) % 360 // 90 * 90


def rotation_filter(rotation: Any) -> str:
    """FFmpeg filter that applies the user's quarter-turn photo orientation.

    `transpose=1` is a lossless 90° clockwise turn and `transpose=2` a 90°
    counter-clockwise one; a half turn is done with flips so no resampling
    happens. Returns an empty string when there is nothing to rotate.
    """
    return {90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}.get(normalize_rotation(rotation), "")


def video_trim_window(item: dict[str, Any], native: float | None = None) -> dict[str, float] | None:
    """The sub-clip a movie contributes: ``{"start", "end", "kept", "native"}``.

    Movies normally play end-to-end, but the editor can select a shorter
    section (IN/OUT) so a long recording contributes only the interesting
    part. Everything is in source-file seconds.

    Returns ``None`` when the item is not a video, when its length is unknown,
    or when no trim is set — every project saved before this feature existed
    takes that path and keeps rendering the whole movie.
    """
    if item.get("type") != "video" or not native or native <= 0:
        return None
    start = max(0.0, min(float(item.get("trimStart") or 0.0), native))
    raw_end = float(item.get("trimEnd") or 0.0)
    end = native if raw_end <= 0 else min(raw_end, native)
    # A degenerate window (OUT before IN, or a zero-length keep) would produce
    # an empty segment, so fall back to the whole movie.
    if end - start <= 0.01:
        return None
    if start <= 0.001 and end >= native - 0.001:
        return None
    return {"start": start, "end": end, "kept": end - start, "native": native}


def fit_frame_filter(width: int, height: int, fps: int, zoom_headroom: float = 1.0) -> str:
    """Show the *whole* picture, letterboxed over a blurred copy of itself.

    `scale=...:force_original_aspect_ratio=decrease` never crops, and the bars
    it leaves are filled by the same image scaled to cover, blurred and dimmed.
    `zoom_headroom` shrinks the visible picture by that factor so a later
    zoompan (Ken Burns) can zoom in that far without cutting anything off.
    """
    inner_w, inner_h = _even(width / zoom_headroom), _even(height / zoom_headroom)
    # Blur on a downscaled copy: visually identical after upscaling, far cheaper.
    blur_w, blur_h = _even(max(32, width / 8)), _even(max(32, height / 8))
    sigma = format_ffmpeg_number(max(3.0, blur_w / 32))
    return (
        "split=2[bgsrc][fgsrc];"
        f"[bgsrc]scale={blur_w}:{blur_h}:force_original_aspect_ratio=increase,crop={blur_w}:{blur_h},"
        f"gblur=sigma={sigma},scale={width}:{height},eq=brightness=-0.12:saturation=1.2,setsar=1[bgblur];"
        f"[fgsrc]scale={inner_w}:{inner_h}:force_original_aspect_ratio=decrease,setsar=1[fgfit];"
        f"[bgblur][fgfit]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={fps}"
    )


# Movies are shown whole: the picture is fitted into the frame (never cropped)
# and the bars left over on the sides/top/bottom are filled either with a
# blurred copy of the movie itself or with a solid colour chosen by the user.
MOVIE_BACKGROUNDS = ("blur", "colour")
DEFAULT_MOVIE_BACKGROUND_COLOUR = "#000000"


def movie_background(item: dict[str, Any]) -> tuple[str, str]:
    """(mode, colour) of the area around a movie: ``blur`` (default) or ``colour``.

    Movies saved before the option existed take the blurred backdrop, which is
    the same look the photos get. The colour is a CSS hex value or the black
    default, so a malformed value never reaches FFmpeg.
    """
    mode = str(item.get("movieBackground") or "blur")
    if mode not in MOVIE_BACKGROUNDS:
        mode = "blur"
    colour = str(item.get("movieBackgroundColour") or DEFAULT_MOVIE_BACKGROUND_COLOUR)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
        colour = DEFAULT_MOVIE_BACKGROUND_COLOUR
    return mode, colour.lower()


def movie_frame_filter(item: dict[str, Any], width: int, height: int, fps: int) -> str:
    """Show a whole movie inside the frame, with the chosen backdrop filling the rest."""
    mode, colour = movie_background(item)
    if mode == "colour":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x{colour[1:]},setsar=1,fps={fps}"
        )
    # Blurred backdrop: same construction as the photos (fit_frame_filter), but
    # the foreground keeps even dimensions so yuv420p overlays stay exact.
    blur_w, blur_h = _even(max(32, width / 8)), _even(max(32, height / 8))
    sigma = format_ffmpeg_number(max(3.0, blur_w / 32))
    return (
        "split=2[bgsrc][fgsrc];"
        f"[bgsrc]scale={blur_w}:{blur_h}:force_original_aspect_ratio=increase,crop={blur_w}:{blur_h},"
        f"gblur=sigma={sigma},scale={width}:{height},eq=brightness=-0.12:saturation=1.2,setsar=1[bgblur];"
        f"[fgsrc]scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[fgfit];"
        f"[bgblur][fgfit]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={fps}"
    )


def _waveform_peaks_pcm(ffmpeg_bin: str, source: Path, buckets: int = 800,
                        start: float = 0.0, length: float = 0.0) -> tuple[list[float], float]:
    """Peak envelope of (part of) a file's audio — the waveform lane of the
    karaoke editor.

    Mono 8 kHz PCM, cut into `buckets` windows of the requested span, each
    reduced to its loudest sample *and* its RMS as 0..1 floats. The editor only needs
    a shape to aim at, and 8 kHz is far above the ~50 ms resolution a word boundary is
    timed to. Two levels rather than one, because a peak envelope alone is a poor read
    for speech: the peaks say "a transient happened", the RMS says "this is loud for
    about as long as a syllable", and the gap between them is what separates a spoken
    word from a click. Returns ([], [], 0.0) for a file with no audio track.
    """
    import array as _array

    command = [ffmpeg_bin, "-hide_banner", "-nostats"]
    if start > 0:
        command += ["-ss", f"{start:.3f}"]
    command += ["-i", str(source), "-map", "0:a:0?"]
    if length > 0:
        command += ["-t", f"{length:.3f}"]
    command += ["-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"]
    proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=180)
    if proc.returncode != 0 or not proc.stdout:
        return [], [], 0.0
    count = len(proc.stdout) // 2
    if count < 160:                      # under 20 ms: nothing worth drawing
        return [], [], 0.0
    samples = _array.array("h")
    samples.frombytes(proc.stdout[: count * 2])
    duration = count / 8000.0
    peaks, rms, _top = _waveform_buckets(samples, buckets)
    return peaks, rms, duration


def _waveform_buckets(samples, buckets: int = 800) -> tuple[list[float], list[float], float]:
    """Reduce int16 mono samples to one peak and one RMS per bucket, 0..1.

    Pure, and deliberately so: this is the maths the karaoke lane is drawn from, and
    a lane that is only testable by running ffmpeg cannot be tested on a machine
    without ffmpeg (which is most CI machines, including this repo's `test` job).

    Both series are divided by the *same* number — the loudest peak in the file — so
    the gap between the two bands is still the crest factor rather than two scales
    that happen to look similar, and a quietly recorded movie fills the lane as well
    as a loud one. Returns `(peaks, rms, top)` where `top` is that divisor as a
    full-scale ratio, which is the only place the raw level of the file is known.
    """
    count = len(samples)
    n = max(8, min(int(buckets), 4000))
    size = max(1, count // n)
    peaks: list[float] = []
    rms: list[float] = []
    for k in range(n):
        lo = k * size
        if lo >= count:
            break
        hi = min(count, lo + size)
        peak = 0
        energy = 0
        for v in samples[lo:hi]:
            energy += v * v
            a = -v if v < 0 else v
            if a > peak:
                peak = a
        peaks.append(min(1.0, peak / 32768.0))
        rms.append(min(1.0, ((energy / max(1, hi - lo)) ** 0.5) / 32768.0))
    if not peaks:                        # a file with no samples at all
        return [], [], 1.0               # (`max([])` is a traceback, not a flat line)
    top = max(peaks) or 1.0
    return ([round(v / top, 4) for v in peaks],
            [round(v / top, 4) for v in rms],
            round(top, 4))


def _detect_beats_pcm(ffmpeg_bin: str, source: Path, max_beats: int = 1200) -> list[float]:
    """Energy-based onset detection over mono 8 kHz PCM (see Renderer.detect_beats).

    The signal is cut into 16 ms hops; each hop's mean-square energy goes
    through a log, and positive frame-to-frame jumps (onset strength) that
    exceed 1.5x the trailing ~1.6 s average plus a small absolute floor mark
    onsets, thinned to >= 0.22 s apart. A file that starts loud begins on its
    downbeat, so t=0 is an onset too. Precision is one hop (16 ms) — well
    below a 25 fps frame.
    """
    import array as _array

    command = [ffmpeg_bin, "-hide_banner", "-nostats", "-i", str(source),
               "-map", "0:a:0?", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"]
    proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg exited with {proc.returncode}")
    count = len(proc.stdout) // 2
    if count < 8000:            # under a second of audio — nothing to sync to
        return []
    samples = _array.array("h")
    samples.frombytes(proc.stdout[: count * 2])

    hop, win, min_gap = 128, 100, 0.22
    frames = count // hop
    env = []
    for k in range(frames):
        acc = 0
        for v in samples[k * hop:(k + 1) * hop]:
            acc += v * v
        env.append(math.log(1.0 + 1e-2 * acc / hop))
    strength = [env[0]] + [max(0.0, env[k] - env[k - 1]) for k in range(1, frames)]

    onsets: list[float] = [0.0] if env[0] > 1.0 else []   # loud start = downbeat
    last = onsets[0] if onsets else -1.0
    run = 0.0
    for k in range(1, frames - 1):
        run += strength[k]
        if k > win:
            run -= strength[k - win - 1]
        s = strength[k]
        mean = run / min(k + 1, win + 1)
        if (s > 0.05 and s > strength[k - 1] and s >= strength[k + 1]
                and s > 1.5 * mean and env[k] > 1.0):
            t = round(k * hop / 8000.0, 3)
            if t - last >= min_gap:
                onsets.append(t)
                last = t
                if len(onsets) >= max_beats:
                    break
    return onsets


class Renderer:
    def __init__(self, db: Database, settings: Settings):
        self.db, self.settings = db, settings
        self.pool = ThreadPoolExecutor(max_workers=settings.render_workers, thread_name_prefix="render")
        self.cancel_events: dict[str, threading.Event] = {}
        self._xfade_supported: set[str] | None = None
        self._xfade_lock = threading.Lock()
        self._qsv_encodable: bool | None = None
        self._qsv_lock = threading.Lock()
        self._vaapi_encodable: bool | None = None
        self._vaapi_low_power: bool = False
        self._vaapi_device: str | None = None
        # "cqp" when the driver only offers constant-QP rate control (Apollo
        # Lake's low-power VDENC entrypoint); "cbr" for bitrate-based encodes.
        self._vaapi_rc_mode: str = "cbr"
        self._vaapi_error: str = ""
        # What the last encoder probe actually saw, so a status report can say
        # "verified: pixels match libx264 within 0.4" instead of a bare boolean.
        self._encoder_check: str = ""
        # Per-size memory. "This encoder works" is not a property of an encoder alone:
        # it is a property of encoder × canvas × flags, and the failure that reached a
        # user twice was exactly one that only appears at the bigger size.
        self._hw_verdicts: dict[tuple, tuple[bool, str]] = {}
        self._reference_frames: dict[tuple[int, int], bytes] = {}
        self._pattern_frames: dict[tuple[int, int], bytes] = {}
        self._vaapi_lock = threading.Lock()
        self._ffmpeg_version: str | None = None
        self._version_probed = False
        self._version_lock = threading.Lock()
        self._xfade_has_easing: bool | None = None
        self._easing_lock = threading.Lock()
        self._ass_supported: bool | None = None
        self._drawtext_supported: bool | None = None
        self._ass_lock = threading.Lock()
        # How this FFmpeg accepts an oversized filter graph (see app/ffmpeg_argv.py):
        # the option name that reads it from a file, or None when it has none.
        self._graph_script: str | None | bool = False   # False = not probed yet
        self._graph_script_lock = threading.Lock()

    def warm_capabilities(self) -> None:
        """Probe ffmpeg version, the xfade catalogue, Quick Sync and VA-API
        once, in a background thread, right after startup.

        Container health checks poll this app every 30 s. They used to hit
        /api/health, which ran ``ffmpeg -version`` on every call and could
        queue behind the one-time Quick Sync test encode (up to 30 s under a
        lock) — so a busy NAS blew the probe's time budget three times in a
        row and Docker/Portainer flagged a perfectly working container as
        unhealthy. Warming the caches up front keeps every later capabilities
        read subprocess-free and instant.
        """
        def _warm() -> None:
            try:
                self.ffmpeg_version()
                self.xfade_supported()
                self.xfade_has_easing()
                self.qsv_encodable()
                self.vaapi_encodable()
            except Exception:
                log.exception("Capability warm-up failed; capabilities will re-probe lazily")
        threading.Thread(target=_warm, name="capability-warmup", daemon=True).start()

    def _probe_ffmpeg_version(self) -> None:
        with self._version_lock:
            if self._version_probed:
                return
            path = shutil.which(self.settings.ffmpeg_bin)
            if not path:
                self._version_probed = True   # nothing on PATH: asking again cannot help
                return
            try:
                version = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=20).stdout
            except Exception:
                # A cold container on a spinning disk can take longer than any fixed
                # patience allows, and giving up permanently is how a healthy FFmpeg
                # ends up reported as no version at all in every diagnostic.
                return
            lines = [line for line in (version or "").splitlines() if line.strip()]
            if lines:
                self._ffmpeg_version = lines[0]
                self._version_probed = True

    def ffmpeg_version(self) -> str | None:
        """First line of ``ffmpeg -version``, probed at most once per process."""
        if not self._version_probed:
            self._probe_ffmpeg_version()
        return self._ffmpeg_version

    def xfade_supported(self) -> set[str]:
        """Lazily probe (once) which xfade transitions this FFmpeg build has."""
        with self._xfade_lock:
            if self._xfade_supported is None:
                self._xfade_supported = probe_xfade_transitions(self.settings.ffmpeg_bin)
        return self._xfade_supported

    def xfade_has_easing(self) -> bool:
        """Whether this FFmpeg's xfade supports easing/reverse (custom build)."""
        with self._easing_lock:
            if self._xfade_has_easing is None:
                self._xfade_has_easing = probe_xfade_has_easing(self.settings.ffmpeg_bin)
        return bool(self._xfade_has_easing)

    def resolve_xfade(self, label: str) -> str:
        """Map a UI transition to one this FFmpeg can run, degrading safely.

        Older FFmpeg builds (e.g. 5.x on the DS918+) lack wind/cover/reveal
        constants; rather than failing the whole render, fall back to dissolve.
        An empty probe result means detection failed: keep the mapped name.
        """
        name = xfade_name(label)
        # strip params for support check e.g. gl_cube(persp=0.7) -> gl_cube
        base, _ = parse_transition_label(name)
        # gl transitions may be reported as gl_* in help; compare base
        supported = self.xfade_supported()
        if not supported or base in supported:
            return name
        # If the bare name is not supported but base is gl_* , fallback to dissolve (stock ffmpeg)
        fallback = "dissolve" if "dissolve" in supported else (sorted(supported)[0] if supported else "fade")
        log.warning("Transition '%s' (%s) is not supported by this FFmpeg build; falling back to '%s'", label, name, fallback)
        return fallback

    def build_transition_xfade(self, item: dict[str, Any], duration: float, offset: float) -> str:
        """Build the full xfade=... filter fragment for a media item's transition.

        Reads transition / transitionParams / transitionEasing / transitionReverse
        (and legacy transitionStr) from the item. Stock ffmpeg silently drops
        easing/reverse; custom build renders them. Unknown GL params are left to
        FFmpeg to validate (it will error with a useful message).
        """
        label = str(item.get("transition") or item.get("transitionStr") or "Fade")
        # Normalise label: allow bare id or friendly
        params = item.get("transitionParams") or item.get("transition_params") or {}
        # also accept transitionParams as JSON string (database persistence)
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except Exception:
                params = {}
        if not isinstance(params, dict):
            params = {}
        easing = item.get("transitionEasing") or item.get("transition_easing") or item.get("easing")
        reverse = item.get("transitionReverse") if "transitionReverse" in item else item.get("reverse")
        if reverse is None:
            reverse = item.get("transition_reverse")
        # Also support inline params in label (e.g. gl_cube(persp=0.7)) if params empty
        # Resolve first to get fallback if needed
        resolved = self.resolve_xfade(label)
        base, _ = parse_transition_label(resolved)
        # If fallback happened (custom -> dissolve), don't attach GL params/easing
        if base == "dissolve" and label not in ("dissolve","Dissolve") and xfade_name(label) != "dissolve":
            # fallback case: strip easing/params
            return f"xfade=transition=dissolve:duration={format_ffmpeg_number(duration)}:offset={format_ffmpeg_number(offset)}"
        # Decide whether to include easing (only if custom ffmpeg supports it)
        has_easing = self.xfade_has_easing()
        if not has_easing:
            # Stock xfade knows neither easing/reverse nor the
            # `name(param=value)` syntax — that whole family belongs to the
            # xfade-easing patch. Emitting `fade(smoothness=0.6)` on a stock
            # build fails the render with "Not yet implemented in FFmpeg".
            easing = None
            reverse = 0
            params = {}
        # Build final transition string with params
        ffmpeg_id = xfade_name(label)
        if not has_easing:
            ffmpeg_id, _ = parse_transition_label(ffmpeg_id)
        # If caller stored friendly but we have params, rebuild correctly
        base_id, inline = parse_transition_label(ffmpeg_id)
        merged: dict[str, Any] = {}
        merged.update(inline)
        for k,v in params.items():
            if v is None or (isinstance(v,str) and not v.strip()):
                continue
            merged[k] = str(v).strip()
        transition_str = format_transition_params(base_id, merged if merged else None)
        # Re-compose the fragment, appending easing/reverse when set.
        # Values containing ',' (GL params, CSS easings) must be quoted or the
        # filtergraph parser splits the chain there — see quote_xfade_value.
        parts = [f"transition={quote_xfade_value(transition_str)}", f"duration={format_ffmpeg_number(duration)}", f"offset={format_ffmpeg_number(offset)}"]
        if easing and str(easing).strip().lower() not in ("", "linear"):
            parts.append(f"easing={quote_xfade_value(str(easing).strip())}")
        try:
            rev = int(reverse) if reverse is not None else 0
        except Exception:
            rev = 1 if reverse else 0
        if rev and rev not in (0,1,2,3):
            rev = 1
        if rev:
            parts.append(f"reverse={rev}")
        return "xfade=" + ":".join(parts)

    def capabilities(self) -> dict[str, Any]:
        # Feeds /api/health, so it must answer instantly even mid-render: the
        # version comes from the once-per-process cache and Quick Sync from a
        # non-blocking read of the background probe's result.
        ffmpeg = shutil.which(self.settings.ffmpeg_bin)
        supported = self.xfade_supported() if self._xfade_supported is not None else set()
        has_easing = self._xfade_has_easing if self._xfade_has_easing is not None else False
        # Non-blocking: if not yet probed, report False/unknown; warm thread will fill soon
        if self._xfade_has_easing is None and self._xfade_supported is not None:
            # try quick probe without lock if not yet done? report false until warm
            has_easing = False
        return {"ffmpeg": bool(ffmpeg), "ffmpegVersion": self.ffmpeg_version(), "quickSync": self.qsv_encodable_cached(), "vaapi": self.vaapi_encodable_cached(), "vaapiError": self._vaapi_error, "cpuEncoding": bool(ffmpeg), "xfadeTransitions": len(supported) if supported else 0, "hasEasing": bool(has_easing), "hasGL": bool(supported and any(s.startswith("gl_") for s in supported)), "encoderCheck": self._encoder_check}

    def qsv_encodable_cached(self) -> bool:
        """Non-blocking view of the Quick Sync probe (False until it finishes).

        Meant for status reporting. Render-time encoder selection keeps using
        the blocking qsv_encodable() so "Auto" always decides on the verified
        answer instead of a probe that is still running.
        """
        return bool(self._qsv_encodable)

    def qsv_encodable(self, *, width: int = 0, height: int = 0, bitrate: str = "8M",
                     bitrate_value: float = 8.0, fps: int = 30) -> bool:
        """Whether h264_qsv may be used — at this canvas, with these flags.

        Merely having /dev/dri/renderD128 is not enough: runtimes differ in the rate
        control modes, pixel formats and resolutions they accept (the DS918+ in
        particular). With no size given this is the coarse yes/no that status reporting
        wants, memoized once per process; a render passes its own geometry and gets its
        own answer, because "works at 640x384" and "works at 1920x1080" are different
        claims and only one of them is about the movie being made.
        """
        if not (width and height):
            # No geometry asked for: this is status reporting, not a render.
            with self._qsv_lock:
                if self._qsv_encodable is None:
                    self._qsv_encodable = self._probe_qsv()
                return self._qsv_encodable
        with self._qsv_lock:
            return self._probe_qsv(width=width, height=height, bitrate=bitrate,
                                   bitrate_value=bitrate_value, fps=fps)

    def _probe_qsv(self, *, width: int = 0, height: int = 0, bitrate: str = "8M",
                   bitrate_value: float = 8.0, fps: int = 30) -> bool:
        """Whether h264_qsv encodes output this host can actually use.

        This used to encode twelve black frames into `-f null -`, the weakest test
        available: nothing is written, nothing is read back, and a mosaic-producing
        driver never complains. Black was also the wrong subject — mosaic of black is
        indistinguishable from black, so the old probe could not have caught the
        failure it exists to catch even if it had looked.
        """
        if not Path("/dev/dri/renderD128").exists():
            # No device to ask. `_qsv_encodable` can only be True if some probe once
            # found a device and liked what it saw, so an absent node now — a GPU passed
            # through at one start and not the next — is not evidence that the encoder
            # misbehaves; it is evidence that the question cannot be asked. The recorded
            # answer stands, which is also what lets a test without a GPU say "assume the
            # probes passed" and exercise the render rather than the probe.
            return bool(self._qsv_encodable)
        args = self._probe_encode_args("h264_qsv", bitrate=bitrate, bitrate_value=bitrate_value,
                                       fps=fps, rc_mode="cbr", low_power=False)
        ok, _ = self._encoder_output_is_faithful("h264_qsv", args, width=width, height=height)
        if not ok:
            log.warning("Quick Sync probe: %s", self._encoder_check)
        return ok

    def vaapi_encodable_cached(self) -> bool:
        """Non-blocking view of the VA-API probe (False until it finishes)."""
        return bool(self._vaapi_encodable)

    def vaapi_encodable(self, *, width: int = 0, height: int = 0, bitrate: str = "8M",
                        bitrate_value: float = 8.0, fps: int = 30) -> bool:
        """Whether h264_vaapi may be used — at this canvas, with these flags.

        NAS-class iGPUs (the DS918+'s Apollo Lake among them) only expose encode via
        the low-power VDENC entrypoint, which FFmpeg reaches with ``-low_power 1``, and
        some accept only constant-QP rate control — so each mode is tried and the one
        that produced *faithful frames* is remembered for the real renders.
        """
        with self._vaapi_lock:
            if not (width and height):
                if self._vaapi_encodable is None:
                    self._vaapi_encodable, self._vaapi_device, self._vaapi_low_power = self._probe_vaapi()
                return self._vaapi_encodable
            ok, device, low_power = self._probe_vaapi(width=width, height=height, bitrate=bitrate,
                                                       bitrate_value=bitrate_value, fps=fps)
            if ok:
                self._vaapi_device = device
                self._vaapi_low_power = low_power
            return ok

    def _probe_size(self, width: int, height: int) -> tuple[int, int]:
        """The size the probe encodes at: the render's, clamped to stay meaningful.

        Probing a size the render will not use is probing nothing, so 1080p is tested
        at 1080p; the clamp keeps it from being silly in either direction — no smaller
        than 640x384 (below that a driver has too little to get wrong), no larger than
        1080p (past that a probe costs more than it is worth).
        """
        w = max(VERIFY_MIN_SIZE[0], min(int(width) or VERIFY_MIN_SIZE[0], VERIFY_MAX_SIZE[0]))
        h = max(VERIFY_MIN_SIZE[1], min(int(height) or VERIFY_MIN_SIZE[1], VERIFY_MAX_SIZE[1]))
        return w - w % 2, h - h % 2

    def _probe_encode_args(self, codec: str, *, bitrate: str, bitrate_value: float, fps: int,
                           rc_mode: str, low_power: bool) -> list[str]:
        """The flags a real render passes, so the probe is never easier work.

        Profile, level, GOP, colour stamps and rate control are where a driver's edge
        cases live; a probe that omits them certifies a code path no render takes.
        `h264_vaapi` gets no pixel format for the reason the render gives it none: its
        frames arrive as VA-API surfaces from `hwupload`.
        """
        args = [*intermediate_pin(fps), *TIMELINE_COLOUR_ARGS, codec]
        if codec == "h264_vaapi":
            if rc_mode == "cqp":
                args += ["-rc_mode", "CQP", "-qp", str(vaapi_qp_for_bitrate(bitrate_value))]
            else:
                args += ["-b:v", bitrate, "-maxrate", bitrate, "-bufsize", f"{bitrate_value * 2:g}M"]
            if low_power:
                args += ["-low_power", "1"]
        elif codec == "h264_qsv":
            args += ["-b:v", bitrate, "-maxrate", bitrate, "-bufsize", f"{bitrate_value * 2:g}M", "-pix_fmt", "nv12"]
        else:
            args += ["-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
        return args

    def _encode_pattern(self, codec: str, encode_args: list[str], *, pre: list[str], vf: str,
                        dest: Path, width: int, height: int) -> str:
        """Encode the reference pattern with one candidate encoder. '' means it ran."""
        command = [self.settings.ffmpeg_bin, "-hide_banner", "-loglevel", "error", *pre,
                   "-f", "lavfi", "-i", VERIFY_PATTERN.format(width=width, height=height)]
        if vf:
            command += ["-vf", vf]
        command += ["-frames:v", str(VERIFY_FRAMES), "-c:v", *encode_args, "-y", str(dest)]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        except Exception as exc:  # noqa: BLE001 - a probe reports a failure, it never raises one
            return f"could not run FFmpeg: {exc}"
        if result.returncode != 0:
            lines = [line for line in (result.stderr or "").strip().splitlines() if line.strip()]
            return lines[-1] if lines else f"FFmpeg exited with code {result.returncode}"
        return ""

    def _pixels(self, *, width: int, height: int, decode_from: Path | None = None) -> bytes:
        """The pattern as RGB — straight from lavfi, or out of an encoded file.

        Cropped, never scaled: resampling smooths away the 16x16 block structure that
        `blockiness` measures, so a scaled comparison would be looking at the resampler
        instead of the encoder. Raw video to stdout is the only way to see the frames
        from here — `signalstats` prints nothing for some pixel formats, and stream
        metadata says nothing about pixels a driver mangled while leaving the container
        clean.
        """
        source = ["-i", str(decode_from)] if decode_from is not None else \
                 ["-f", "lavfi", "-i", VERIFY_PATTERN.format(width=width, height=height)]
        command = [self.settings.ffmpeg_bin, "-hide_banner", "-loglevel", "error", *source,
                   "-frames:v", str(VERIFY_FRAMES),
                   "-vf", f"crop={min(VERIFY_PROBE_WIDTH, width)}:{min(VERIFY_PROBE_HEIGHT, height)}:0:0,format=rgb24",
                   "-f", "rawvideo", "-"]
        try:
            result = subprocess.run(command, capture_output=True, timeout=120)
        except Exception:  # noqa: BLE001
            return b""
        return result.stdout if result.returncode == 0 else b""

    def _pattern_pixels(self, width: int, height: int) -> bytes:
        """The source frames themselves, before any encoder touched them."""
        key = (width, height)
        if key not in self._pattern_frames:
            self._pattern_frames[key] = self._pixels(width=width, height=height)
        return self._pattern_frames[key]

    def _reference_pixels(self, width: int, height: int) -> bytes:
        """libx264's encoding of the pattern at this size, once per process."""
        key = (width, height)
        if key not in self._reference_frames:
            args = self._probe_encode_args("libx264", bitrate="8M", bitrate_value=8.0, fps=25,
                                          rc_mode="cbr", low_power=False)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "reference.mp4"
                error = self._encode_pattern("libx264", args, pre=[], vf="", dest=path, width=width, height=height)
                self._reference_frames[key] = b"" if error else self._pixels(width=width, height=height,
                                                                             decode_from=path)
        return self._reference_frames[key]

    @staticmethod
    def _mean_error(a: bytes, b: bytes) -> float:
        """Mean per-channel difference between two buffers, sampled every 15th pixel.

        Sampling is not a shortcut around the failure being measured: mosaic corrupts
        whole 16x16 blocks, so any pixel in one agrees with any other, while a
        twentieth of the bytes keeps a probe that runs inside a render at a fraction of
        a second.
        """
        n = min(len(a), len(b))
        if n < 6:
            return 0.0
        total = count = 0
        for i in range(0, n - 3, 45):
            total += abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2])
            count += 3
        return total / max(1, count)

    @staticmethod
    def _blockiness(data: bytes, width: int, height: int) -> float:
        """Boundary contrast over interior contrast: the fingerprint of a mosaic.

        A picture of blocks is flat inside each 16x16 and discontinuous across their
        edges, so the ratio of the two jumps; a merely lossy encode raises both
        together and keeps the ratio near one. The +1 keeps smooth source content —
        which has almost no interior gradient at all — from dividing by nothing.
        """
        w, h = min(VERIFY_PROBE_WIDTH, width), min(VERIFY_PROBE_HEIGHT, height)
        # Trust the buffer over the request: a crop that did not arrive whole (a short
        # read, a stub, a truncated file) would otherwise read past its end and raise
        # inside a probe that is not allowed to raise.
        if w * h * 3 > len(data):
            h = len(data) // (w * 3)
        if w < 24 or h < 8:
            return 0.0

        def mean_at(columns) -> float:
            total = count = 0
            for x in columns:
                for y in range(1, h, 3):
                    i = y * w * 3 + x * 3
                    j = i - 3
                    total += abs(data[i] - data[j]) + abs(data[i + 1] - data[j + 1]) + abs(data[i + 2] - data[j + 2])
                    count += 3
            return total / max(1, count)

        boundary = mean_at(range(16, w, 16))
        interior = mean_at(range(2, w - 1, 5))
        return boundary / (interior + 1.0)

    def _encoder_output_is_faithful(self, codec: str, encode_args: list[str], *, pre: list[str] | None = None,
                                    vf: str = "", width: int = 0, height: int = 0) -> tuple[bool, str]:
        """Encode, decode, compare — the only probe that can see a lying driver.

        Verdicts are remembered per (encoder, size, flags), because that is the level
        at which they are true: the bug this catches in the field appeared at the
        render's canvas and not at the probe's. Returns (usable, what was seen), and
        states the numbers either way — "verified" that cannot be checked is how this
        went unnoticed for two releases.
        """
        width, height = self._probe_size(width, height)
        key = (codec, width, height, tuple(encode_args), tuple(pre or ()), vf)
        cached = self._hw_verdicts.get(key)
        if cached is not None:
            self._encoder_check = f"{codec} at {width}x{height}: {cached[1] or 'verified'}"
            return cached
        source = self._pattern_pixels(width, height)
        reference = self._reference_pixels(width, height)
        if not source or not reference:
            # No reference, no verdict. `returncode == 0` is what this replaced, so it
            # must not come back as the answer by the side door: without something to
            # compare against, the honest report is "unverified".
            reason = "the unencoded pattern and the libx264 reference could not be produced"
            self._encoder_check = f"{codec} at {width}x{height}: rejected — {reason}"
            self._hw_verdicts[key] = (False, reason)
            return False, reason
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "candidate.mp4"
                error = self._encode_pattern(codec, encode_args, pre=pre or [], vf=vf, dest=path,
                                             width=width, height=height)
                if error:
                    self._encoder_check = f"{codec} at {width}x{height}: rejected — {error}"
                    return False, error
                pixels = self._pixels(width=width, height=height, decode_from=path)
        except Exception as exc:  # noqa: BLE001 - a probe that cannot run is no verdict at all
            self._encoder_check = f"{codec} at {width}x{height}: probe could not run ({exc.__class__.__name__})"
            return False, "the probe itself failed"
        if not pixels:
            reason = f"{codec} reported success but its output could not be decoded"
            self._encoder_check = f"{codec} at {width}x{height}: rejected — {reason}"
            self._hw_verdicts[key] = (False, reason)
            return False, reason
        # "How many different values are in the frame" is a third question, and it is
        # the one that names a driver that filled the canvas with one colour instead of
        # encoding it: a mean error alone would call that "wrong", which is true but
        # much less useful than "no detail survived at all".
        def distinct(data: bytes) -> int:
            # ~2048 samples, whatever the frame size: enough to count how much of the
            # 8-bit range survived without walking millions of bytes inside a render.
            return len(set(data[::max(1, len(data) // 2048)]))

        detail_cand, detail_ref = distinct(pixels), distinct(reference)
        error_ref = self._mean_error(reference, source)
        error_cand = self._mean_error(pixels, source)
        block_ref = self._blockiness(reference, width, height)
        block_cand = self._blockiness(pixels, width, height)
        # `detail_cand < 16` keeps this rule for "no detail survived"; a frame of 30
        # shades is quantized rather than flat, and blockiness names that far better.
        if detail_ref >= 16 and detail_cand * 8 < detail_ref and detail_cand < 16:
            reason = (f"{codec} encoded without error but returned a flat image: {detail_cand} distinct sample values "
                      f"against libx264's {detail_ref}")
        elif error_cand > max(VERIFY_DELTA_RATIO * error_ref, VERIFY_MAX_MEAN_DELTA):
            reason = (f"{codec} encoded without error but its frames are wrong: mean difference "
                      f"{error_cand:.1f} against libx264's {error_ref:.1f} (limit {VERIFY_MAX_MEAN_DELTA:g})")
        elif block_cand > max(VERIFY_BLOCKINESS_RATIO * block_ref, VERIFY_MAX_BLOCKINESS):
            reason = (f"{codec} encoded without error but its frames came back in blocks: blockiness "
                      f"{block_cand:.1f} against libx264's {block_ref:.1f} (limit {VERIFY_MAX_BLOCKINESS:g})")
        else:
            note = (f"verified — difference {error_cand:.1f} (libx264 {error_ref:.1f}), blockiness "
                    f"{block_cand:.1f} (libx264 {block_ref:.1f})")
            self._encoder_check = f"{codec} at {width}x{height}: {note}"
            self._hw_verdicts[key] = (True, note)
            return True, ""
        self._encoder_check = f"{codec} at {width}x{height}: rejected — {reason}"
        self._hw_verdicts[key] = (False, reason)
        return False, reason

    @staticmethod
    def _first_render_node() -> str | None:
        """The first DRM render node, or None when the container has no GPU."""
        try:
            nodes = sorted(Path("/dev/dri").glob("renderD*"))
        except OSError:
            return None
        return str(nodes[0]) if nodes else None

    def _probe_vaapi(self, *, width: int = 0, height: int = 0, bitrate: str = "8M",
                     bitrate_value: float = 8.0, fps: int = 30) -> tuple[bool, str | None, bool]:
        device = self._first_render_node()
        if not device:
            if self._vaapi_encodable:
                # See the QSV note above: a question that cannot be asked is not a
                # verdict, and the device, mode and low-power setting remembered from
                # the last time it *could* be asked are what the render should use.
                return True, self._vaapi_device, self._vaapi_low_power
            self._vaapi_error = (
                "No /dev/dri render node found inside the container — the GPU is "
                "not passed through (missing `devices: [/dev/dri:/dev/dri]`)."
            )
            log.warning("VA-API probe: %s", self._vaapi_error)
            return False, None, False

        # Candidates in priority order. Apollo Lake (DS918+) exposes encode only
        # through the low-power VDENC entrypoint AND only supports constant-QP
        # rate control, so low-power CQP is tried first; modern Gen12+ hardware
        # accepts bitrate (CBR) encodes in plain mode.
        candidates: list[tuple[str, bool]] = [
            ("cqp", True),   # -low_power 1 + CQP — DS918+ (EncSliceLP, CQP-only)
            ("cbr", False),  # plain + CBR     — modern Intel iGPUs
            ("cbr", True),   # low-power + CBR — some LP implementations
            ("cqp", False),  # plain + CQP     — CQP-only without LP
        ]

        def attempt(rc_mode: str, low_power: bool) -> tuple[bool, str]:
            """Try one rate-control mode, and keep it only if the frames come back right.

            The candidate list is unchanged — Apollo Lake needs low-power CQP — but a
            zero exit code is not proof, and neither is a clean encode of a small flat
            image: the mode is kept only if it survives this render's canvas with this
            render's flags, which is the only condition the render cares about.
            """
            args = self._probe_encode_args("h264_vaapi", bitrate=bitrate, bitrate_value=bitrate_value,
                                           fps=fps, rc_mode=rc_mode, low_power=low_power)
            return self._encoder_output_is_faithful("h264_vaapi", args,
                                                    pre=["-vaapi_device", device], vf=HW_UPLOAD_GRAPH,
                                                    width=width, height=height)

        last_error = ""
        for rc_mode, low_power in candidates:
            ok, reason = attempt(rc_mode, low_power)
            if ok:
                self._vaapi_rc_mode = rc_mode
                self._vaapi_error = ""
                return True, device, low_power
            last_error = last_error or reason
        self._vaapi_error = last_error
        log.warning("VA-API probe failed on %s: %s", device, self._vaapi_error)
        return False, device, False

    def select_encoder(self, label: str, *, width: int = 0, height: int = 0, bitrate: str = "8M",
                       bitrate_value: float = 8.0, fps: int = 30) -> str:
        """Map the GUI encoder choice to a codec, decided by the verified probes.

        "Auto" prefers Quick Sync, then VA-API, then CPU: NAS-class Intel GPUs
        often lack a QSV runtime entirely (the DS918+'s Gen9 iGPU with a
        oneVPL-only build) while VA-API drives the very same device.
        Explicit selections degrade to CPU when their probe failed, exactly
        like the QSV path always has. Legacy labels keep their meaning —
        projects stored before VA-API existed still say "Auto · Quick Sync"
        and get the full auto chain.

        The canvas, bitrate and frame rate are part of the question, not detail
        around it. An encoder is not simply working or broken: a driver can encode a
        640x384 test card flawlessly and ruin 1920x1080 at 8 Mbps, and the render is
        the second thing. Asking "does it work" without saying what it has to work on
        is how a box got a clean bill of health and kept delivering confetti.
        """
        probe = {"width": width, "height": height, "bitrate": bitrate, "bitrate_value": bitrate_value, "fps": fps}
        if "VAAPI" in label.upper():
            return "h264_vaapi" if self.vaapi_encodable(**probe) else "libx264"
        if "Quick Sync" in label:
            if not label.startswith("Auto"):
                return "h264_qsv" if self.qsv_encodable(**probe) else "libx264"
            if self.qsv_encodable(**probe):
                return "h264_qsv"
            if self.vaapi_encodable(**probe):
                return "h264_vaapi"
        return "libx264"

    @staticmethod
    def effective_transitions(media: list[dict[str, Any]]) -> list[float]:
        """Transition durations in timeline order.

        Transitions are additional time between clips, not an overlap deducted
        from either configured clip duration.  A small lower bound keeps xfade
        valid while allowing a long transition for a short still image.
        """
        return [max(.05, float(item.get("transitionTime", 5))) for item in media[:-1]]

    @staticmethod
    def preview_has_text(item: dict[str, Any]) -> bool:
        """Whether a slide has content worth keeping in a fast preview."""
        text = str(item.get("text") or "").strip()
        if not text:
            # A collage without a caption still carries its photos — that is
            # the content a fast preview exists to inspect.
            return normalize_collage(item) is not None
        # A standalone title frame is text by definition. Picture/video
        # captions can be hidden without deleting their text, and hidden text
        # must not accidentally turn a static hold back on in fast mode.
        return item.get("type") == "title" or item.get("textEnabled") is not False

    def _probe_readable(self, path: Path) -> str | None:
        """Check a single file with ffprobe; see module-level `_probe_readable`."""
        return _probe_readable(
            path,
            self.settings.ffprobe_bin,
            timeout=self.settings.ffprobe_timeout,
            retries=self.settings.media_probe_retries,
            retry_delay=self.settings.media_probe_retry_delay,
        )

    def _validate_media(self, project: dict[str, Any]) -> None:
        """Fail fast with one actionable message naming every unreadable input.

        Runs before any encoding so a 0-byte JPEG or a corrupt MP3 does not
        surface as a mid-render crash dumping thousands of FFmpeg log characters.
        Title frames have no file and are skipped.
        """
        problems: list[str] = []
        for item in project.get("media", []):
            if item.get("type") in ("title", "collage"):
                continue
            label = _short_label(str(item.get("name") or "media"))
            try:
                path = source_path(self.settings, item)
            except UnsafePath as exc:
                problems.append(f"{label} — invalid path ({exc})\n    {_ui_path(item)}")
                continue
            reason = self._probe_readable(path)
            if reason:
                problems.append(f"{label} — {reason}\n    {_ui_path(item) or path}")
        for track in project.get("soundtrack", {}).get("tracks", []):
            label = _short_label(str(track.get("name") or "track"))
            try:
                path = source_path(self.settings, track)
            except UnsafePath as exc:
                problems.append(f"soundtrack '{label}' — invalid path ({exc})\n    {_ui_path(track)}")
                continue
            reason = self._probe_readable(path)
            if reason:
                problems.append(f"soundtrack '{label}' — {reason}\n    {_ui_path(track) or path}")
        if not problems:
            return
        listed = "\n\n".join(f"  {line}" for line in problems)
        raise RenderError(
            "Cannot render — these media files could not be read:\n\n"
            f"{listed}\n\n"
            "Remove or replace them, then try again."
        )

    def render_output_path(self, project: dict[str, Any]) -> Path:
        """Destination MP4 for a final render, shared by submit and render."""
        output_settings = project.get("output", {})
        target_dir = mounted_path(self.settings, str(output_settings.get("path", "/output")))
        stem = Path(str(output_settings.get("filename", "slideshow"))).stem or "slideshow"
        return target_dir / f"{stem}.mp4"

    def render_output_ui_path(self, project: dict[str, Any]) -> str:
        """Project-facing destination (`/output/movie.mp4`) for user messages.

        The host mount path may be a NAS volume like `/volume1/output`; the UI
        always talks in terms of the `/output` mount, so the overwrite prompt
        should echo the path the user actually typed, not the host path.
        """
        output_settings = project.get("output", {})
        folder = str(output_settings.get("path", "/output")).replace("\\", "/").rstrip("/") or "/output"
        stem = Path(str(output_settings.get("filename", "slideshow"))).stem or "slideshow"
        return f"{folder}/{stem}.mp4"

    def submit(
        self,
        project_id: int,
        kind: str,
        overwrite: bool = False,
        media_ids: list[Any] | None = None,
        preview_mode: str = "standard",
    ) -> dict[str, Any]:
        project = self.db.get_project(project_id)
        if not project:
            raise KeyError(project_id)
        if kind == "preview":
            if media_ids:
                project = self.subset_project(project, media_ids)
            # Keep this transient setting out of the saved project. It belongs
            # to this proxy job only, so changing preview speed never dirties
            # the user's slideshow or affects a final MP4 render.
            if preview_mode in {"standard", "fast"}:
                project = {**project, "previewMode": preview_mode}
        if kind == "render":
            output = self.render_output_path(project)
            if output.exists() and not overwrite:
                raise OutputExistsError(self.render_output_ui_path(project))
        job_id = uuid.uuid4().hex
        job = {"id": job_id, "project_id": project_id, "kind": kind, "settings": project.get("output", {})}
        self.db.create_job(job)
        event = threading.Event(); self.cancel_events[job_id] = event
        self.pool.submit(self._run, job_id, project, kind, event)
        return self.db.get_job(job_id) or job

    @staticmethod
    def subset_project(project: dict[str, Any], media_ids: list[Any]) -> dict[str, Any]:
        """A copy of ``project`` holding only the selected slides, in story order.

        Used by "Generate preview" with a selection: the user wants to check
        those slides (and the transitions between them), not sit through the
        whole movie. Ids that do not exist are ignored; an empty result falls
        back to the full project. "Fit slideshow to audio" is switched off for
        the subset — stretching three slides across a five-minute soundtrack
        would show nothing like the final timing.
        """
        wanted = {str(x) for x in media_ids}
        media = [item for item in project.get("media", []) if str(item.get("id")) in wanted]
        if not media or len(media) == len(project.get("media", [])):
            return project
        subset = {**project, "media": media}
        soundtrack = dict(project.get("soundtrack") or {})
        if soundtrack.get("policy") == "Fit slideshow to audio":
            soundtrack["policy"] = "Loop & trim"
            subset["soundtrack"] = soundtrack
        return subset

    def cancel(self, job_id: str) -> bool:
        event = self.cancel_events.get(job_id)
        if not event:
            return False
        row = self.db.get_job(job_id) or {}
        event.set()
        if row.get("status") == "queued":
            # Nothing has started, so there is no FFmpeg to stop. "Stopping FFmpeg" is a
            # promise the row then holds for as long as the job waits for a worker —
            # measured at 40 s of an unmoving progress bar with the default single
            # RENDER_WORKERS — which reads as a hung app and sends people to a shell.
            # Settle it now; `_run` returns without touching it when its turn comes.
            self.db.update_job(job_id, status="cancelled", stage="Cancelled before it started",
                               error_message="Stopped while still queued; nothing was rendered.",
                               finished_at=utcnow())
            return True
        self.db.update_job(job_id, status="cancelling", stage="Stopping FFmpeg")
        return True

    def _cleanup_job_work(self, job_id: str, keep_log: bool = False) -> None:
        """Delete a finished job's interim files (segments, soundtrack, ffmpeg.log).

        The render output never lives here — previews go to ``preview_dir`` and
        final MP4s go to the user's ``/output`` folder — so it is always safe to
        remove the working directory once a job has stopped running. Scoped to
        the single job so concurrent renders are never disturbed.

        When ``keep_log`` is True (a failed or cancelled render) the ``ffmpeg.log`` is kept
        so ``/api/jobs/{id}/log`` and the file-system still show exactly which
        slide and filter broke — the 2026-09-15 ``No such filter`` class of
        bugs otherwise erased its own evidence. Only the log is kept.
        """
        work = self.settings.work_dir / job_id
        if not work.exists():
            return
        if keep_log:
            log_file = work / "ffmpeg.log"
            if log_file.exists():
                try:
                    # Keep the log where /api/jobs/{id}/log expects it; discard
                    # the bulky per-slide MP4s that would otherwise fill the NAS.
                    for child in work.iterdir():
                        if child.resolve() == log_file.resolve():
                            continue
                        try:
                            if child.is_dir():
                                shutil.rmtree(child, ignore_errors=True)
                            else:
                                child.unlink()
                        except OSError:
                            pass
                    log.info("Kept ffmpeg.log for failed job %s; cleaned other interim files", job_id)
                    return
                except Exception as exc:  # pragma: no cover - defensive only
                    log.warning("Could not preserve log for %s: %s", work, exc)
        try:
            shutil.rmtree(work, ignore_errors=True)
            log.info("Cleaned temporary work dir for job %s", job_id)
        except Exception as exc:  # pragma: no cover - defensive only
            log.warning("Could not clean work dir %s: %s", work, exc)

    # The most files `preview_dir` ever holds. A 640x360 proxy is a few MB, so a
    # handful costs nothing on any NAS, while a cap that does not depend on how
    # many jobs exist is the only reason pruning stays a *bound* and not just a
    # cleanup — see :meth:`_prune_previews`.
    PREVIEW_KEEP = 6

    def _previews_in_use(self) -> set[Path]:
        """The preview files job rows still point at — pruning must never delete these.

        A job row is the only record of which file the GUI was handed: ``GET
        /api/jobs/{id}`` builds ``fileUrl`` from ``output_path``, and the preview
        popup plays exactly that URL (cache-busted with ``?v=``, so opening it
        really refetches the file). Pruning by mtime alone cannot see that link.
        And the accurate transition sample (``POST /api/transitions/preview``)
        renders through the very same preview path, so its clip lands in this same
        directory and becomes "the newest file" every time the user nudges a
        transition — silently deleting the proxy the popup was about to open. The
        ``<video>`` then paints a broken frame with no message while the final MP4
        in /output, which is never pruned, plays perfectly: the "preview is
        garbled, the render is fine" report this method exists to prevent.
        """
        try:
            jobs = self.db.list_jobs()
        except Exception as exc:  # pragma: no cover - defensive only
            log.warning("Could not list jobs before pruning previews: %s", exc)
            return set()
        paths: set[Path] = set()
        for job in jobs:
            if str(job.get("kind") or "") != "preview":
                continue
            raw = str(job.get("output_path") or "")
            if not raw:
                continue
            paths.add(Path(raw))
            if len(paths) >= self.PREVIEW_KEEP:
                break
        return paths

    def _prune_previews(self) -> int:
        """Delete stale preview MP4s, keeping the newest plus every in-use proxy.

        Previews are regenerated constantly and are real disk users on the low
        storage DS918+, so each finished job prunes the directory down to the
        newest file and the ``PREVIEW_KEEP`` most recent job outputs. Render MP4s
        in /output are never touched here, and neither is anything a job still
        references. Files no job owns — transition samples, proxies whose project
        row was cleared by /api/cleanup — are exactly the clutter this removes.
        """
        preview_dir = self.settings.preview_dir
        if not preview_dir.exists():
            return 0
        files = [p for p in preview_dir.iterdir() if p.is_file()]
        if not files:
            return 0
        ranked = sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)
        newest = ranked[0]
        in_use = {path.resolve() for path in self._previews_in_use()}
        # The cap is applied to the files on disk, not to the job rows: a project
        # cleared by /api/cleanup leaves rows whose output is already gone, and a
        # user who renders previews all afternoon would otherwise grow the volume
        # one file per click. The newest file is always kept, so the proxy this
        # very job just produced — and the URL its row advertises — survives.
        keep = {newest.resolve()} | {path.resolve() for path in ranked[: self.PREVIEW_KEEP] if path.resolve() in in_use}
        removed = 0
        for path in files:
            if path.resolve() in keep:
                continue
            try:
                path.unlink()
                removed += 1
            except Exception as exc:  # pragma: no cover - defensive only
                log.warning("Could not delete old preview %s: %s", path, exc)
        if removed:
            log.info("Pruned %d stale preview file(s); kept %s", removed, newest.name)
        return removed

    def _repair_output(self, output: Path, log_file: Path, cancelled: threading.Event) -> None:
        """Rewrite one finished file through the software encoder, atomically.

        Not a re-render: the frames are usually fine and what is broken is the
        container or the parameter set the parts were stitched with — a GPU encoder
        that drifts, a mux interrupted, an index in the wrong place. libx264 with the
        timeline's colour stamps normalizes all of it, and `+faststart` moves the index
        where a browser wants it. The new file is written beside the old one and moved
        over it, so an interrupted repair leaves a watchable movie instead of half one.
        """
        tmp = output.with_name(output.stem + ".repair.mp4")
        command = [self.settings.ffmpeg_bin, "-hide_banner", "-y", "-i", str(output),
                   "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                   "-pix_fmt", "yuv420p", *TIMELINE_COLOUR_ARGS, "-c:a", "aac", "-b:a", "192k",
                   "-movflags", "+faststart", str(tmp)]
        try:
            self._run_ffmpeg(command, cancelled, log_file)
            os.replace(tmp, output)
            log.info("Repaired %s on the CPU encoder", output.name)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _run(self, job_id: str, project: dict[str, Any], kind: str, cancelled: threading.Event) -> None:
        if cancelled.is_set():
            # Cancelled while it waited for a worker. Nothing is started here — not the
            # work directory, not the `running` status. Rewriting the row as `running`
            # would take back the answer the user already got and put the queue back to
            # watching a bar that can move again, and the render itself only notices the
            # flag at its next FFmpeg call, a slide or two later.
            self.db.update_job(job_id, status="cancelled", stage="Cancelled before it started", finished_at=utcnow())
            return
        work = self.settings.work_dir / job_id
        work.mkdir(parents=True, exist_ok=True)
        self.db.update_job(job_id, status="running", stage="Validating media", started_at=utcnow())
        _run_status = "failed"
        try:
            if cancelled.is_set():
                # `cancel` can land between the check above and this one, and the row is
                # `running` by then, so go out through the same path a mid-encode cancel
                # takes rather than inventing a second one.
                raise RenderError("Render cancelled by user")
            if not shutil.which(self.settings.ffmpeg_bin):
                raise RenderError("FFmpeg is not installed or is not available on PATH")
            output = self.render(project, kind, work, cancelled, lambda p,s: self.db.update_job(job_id, progress=p, stage=s))
            # A render that "succeeded" while producing a file nobody can play is the
            # worst outcome available: the queue says Complete, the size looks right, the
            # URL is fine — and the user opens confetti. So the finished file is asked the
            # same question the caches are now asked: can FFmpeg decode it, both here and
            # at its end? (Two frames, not a pass over the whole movie.) The answer is what
            # separates "the app broke your video" from "your source video is broken", and
            # a file that fails is rewritten once through the software encoder before the
            # job is allowed to report anything.
            if output.is_file() and not whole_video(self.settings, output):
                log.warning("%s does not decode although the render reported success; rewriting it on CPU", output.name)
                self.db.update_job(job_id, progress=99, stage="Output does not decode; repairing on CPU")
                self._repair_output(output, work / "ffmpeg.log", cancelled)
                if not whole_video(self.settings, output):
                    raise RenderError(
                        "The render finished but the file does not decode cleanly, and a CPU re-encode did not repair "
                        "it. Re-render with Output → encoder set to CPU (libx264); if it is still broken, one of the "
                        "source files is — GET /api/diagnose?root=videos&path=<file> names which."
                    )
            # Remember the finished file's size so the GUI can show "MP4 ready ·
            # 1.2 GB" and real download sizes without probing the file again.
            try:
                size_bytes = output.stat().st_size if output.is_file() else None
            except OSError:
                size_bytes = None
            self.db.update_job(job_id, status="complete", progress=100, stage="Complete", output_path=str(output), size_bytes=size_bytes, finished_at=utcnow())
            _run_status = "complete"
        except Exception as exc:
            _run_status = "cancelled" if cancelled.is_set() else "failed"
            status = _run_status
            if cancelled.is_set():
                stage_label = "Cancelled"
            else:
                # Keep the slide/transition that failed visible in the queue's
                # stage column even after the running stage is overwritten.
                first = str(exc).splitlines()[0].strip()[:120] if str(exc).strip() else "Failed"
                stage_label = first if first.startswith(("Slide", "Hold", "Transition", "Soundtrack", "Joining", "Finalizing")) else f"Failed — {first}" if first != "Failed" else "Failed"
            self.db.update_job(job_id, status=status, stage=stage_label, error_message=str(exc), finished_at=utcnow())
            log.exception("Render job %s failed", job_id)
        finally:
            self.cancel_events.pop(job_id, None)
            # Temporary files only: the render output (preview in preview_dir,
            # final MP4 in /output) is intentionally preserved. Work dirs are
            # per-job so concurrent renders stay untouched. On failure the
            # ffmpeg.log is kept — its slide-marked === Slide 2/3 === sections
            # are the only way to diagnose which filter tripped.
            self._cleanup_job_work(job_id, keep_log=_run_status in ("failed", "cancelled"))
            # Prune stale proxy previews, keeping the newest so the preview that
            # just finished (or is being watched) still plays.
            try:
                self._prune_previews()
            except Exception as exc:  # pragma: no cover - defensive only
                log.warning("Preview prune for job %s failed: %s", job_id, exc)

    def graph_script_flag(self) -> str | None:
        """The option this FFmpeg reads a filter graph from a file with, or None.

        A slide's graph is one argument, and Linux gives one argument 131 072 bytes
        (`MAX_ARG_STRLEN`) whatever else is free — a collage page with a few photos, each
        with its own baked size ladder, passes that and `execve` answers `E2BIG`
        ("Argument list too long") before FFmpeg starts. The graph then goes into a file
        beside the job's other interim files (app/ffmpeg_argv.py). Both spellings of that
        option exist in the wild and neither is in `-h full`, so the binary is asked what
        it takes, once per process, like the libass and drawtext checks.
        """
        with self._graph_script_lock:
            if self._graph_script is False:
                self._graph_script = probe_graph_script_flag(self.settings.ffmpeg_bin)
                log.info("FFmpeg reads an oversized filter graph from a file via %s",
                         self._graph_script or "no known option (long graphs will stay inline)")
            return self._graph_script  # type: ignore[return-value]

    def _oversized_graphs_to_files(self, command: list[str], log_file: Path) -> tuple[list[str], list[str], list[Path]]:
        """Split a command whose filter graph is too long for one argument, if need be.

        Anything that goes wrong here — no FFmpeg to ask, a full disk, a read-only work
        directory — returns the original command with a note. A render that might still
        work inline must not be broken by the machinery that tries to help it.
        """
        if not oversized_graph_positions(command):
            return list(command), [], []
        flag = self.graph_script_flag()
        if not flag:
            return list(command), [], []
        stem = "graph"
        try:
            stem = Path(str(command[-1])).stem or "graph"
        except (OSError, ValueError):  # pragma: no cover - a name too odd for Path
            pass
        try:
            return graph_script_command(command, log_file.parent, stem, flag)
        except OSError as exc:
            log.warning("Could not move the filter graph into a file: %s", exc)
            return list(command), [f"the filter graph is too long for one argument and could not be written to a file ({exc}); trying it inline"], []

    def _run_ffmpeg(self, command: list[str], cancelled: threading.Event, log_file: Path,
                    on_time: Callable[[float], None] | None = None) -> None:
        # The log keeps the command as built, graph and all: the `=== Slide 2/3 ===`
        # sections plus this line are how a bad filter is found, and a path to a
        # temporary file is not a record. What was actually exec'ed is written next to
        # it, one indented line per graph that moved into a file.
        if cancelled.is_set():
            raise RenderError("Render cancelled by user")
        exec_command, notes, scratch = self._oversized_graphs_to_files(command, log_file)
        if cancelled.is_set():
            remove_quietly(scratch)
            raise RenderError("Render cancelled by user")
        with log_file.open("a", encoding="utf-8") as logs:
            logs.write("\n$ " + " ".join(command) + "\n")
            for note in notes:
                logs.write("  " + note + "\n")
            logs.flush()
            log_offset = logs.tell()
            try:
                process = subprocess.Popen(exec_command, stdout=logs, stderr=subprocess.STDOUT, text=True)
            except OSError as exc:
                # `execve` refused the command line before FFmpeg saw it. With an over-long
                # graph that is `[Errno 7] Argument list too long: 'ffmpeg'`, which names
                # no argument, so the reason is written under the command it describes and
                # the scratch graph is taken with us — nothing here is inside the try/finally
                # below, which only starts once there is a process to wait for.
                remove_quietly(scratch)
                logs.write(f"Could not start FFmpeg: {exc}\n")
                raise RenderError(f"Could not start FFmpeg: {exc}") from exc
            try:
                last_update = 0.0
                while process.poll() is None:
                    if cancelled.wait(.2):
                        process.terminate()
                        try: process.wait(5)
                        except subprocess.TimeoutExpired: process.kill(); process.wait()
                        raise RenderError("Render cancelled by user")
                    if on_time and time.monotonic() - last_update >= 2:
                        last_update = time.monotonic()
                        # FFmpeg writes carriage-return-delimited status lines to
                        # the log. Read only this command's tail, never its huge
                        # filter graph or a previous command's progress.
                        try:
                            with log_file.open("rb") as reader:
                                reader.seek(0, os.SEEK_END)
                                end = reader.tell()
                                reader.seek(max(log_offset, end - 8192))
                                tail = reader.read().decode("utf-8", errors="replace")
                            times = re.findall(r"\btime=\s*(\d+):(\d+):(\d+(?:\.\d+)?)", tail)
                            if times:
                                h, m, s = times[-1]
                                on_time(int(h) * 3600 + int(m) * 60 + float(s))
                        except OSError:
                            pass
                if process.returncode:
                    text = log_file.read_text(encoding="utf-8", errors="replace")
                    summary = _summarize_ffmpeg_log(text)
                    # FFmpeg prints that line when it was *asked* to stop: it catches the
                    # signal, closes the file, and leaves 255 behind. This app never sends
                    # one without setting the cancel flag first — that path raises a line
                    # above, not here — so a 255 with a caught signal means a container
                    # stop/restart or an out-of-memory killer reached the encoder. Say so:
                    # "FFmpeg exited with status 255" at the same slide every time reads
                    # like a broken slide, and people re-author healthy shows over it.
                    # Checked on the last command only, because the log holds every stage.
                    signalled = "received signal" in text.rsplit("$ ", 1)[-1]
                    note = ("\nFFmpeg was terminated from outside the app (it caught a stop signal and exited "
                            "cleanly, which is why the file it was writing is incomplete). A container stop or "
                            "restart and an out-of-memory killer both do this; the slideshow itself is fine. "
                            "Compare the container's start time with this job's, and check the host for memory "
                            "pressure.") if signalled else ""
                    raise RenderError(f"FFmpeg exited with status {process.returncode}.{note}\n{summary}")
            finally:
                # The graph file is only a carrier for the argument; the log above holds
                # the same text, so nothing is lost by not leaving it behind.
                remove_quietly(scratch)

    def ass_filter_supported(self) -> bool:
        """Whether this FFmpeg build can burn .ass overlays (the libass engine).

        The container build hard-checks CONFIG_LIBASS, but a stock NAS FFmpeg
        may not have it; text effects then degrade to fades instead of failing
        the render. Cached once per process.
        """
        with self._ass_lock:
            if self._ass_supported is None:
                try:
                    result = subprocess.run(
                        [self.settings.ffmpeg_bin, "-hide_banner", "-h", "filter=ass"],
                        capture_output=True, text=True, timeout=10,
                    )
                    output = f"{result.stdout or ''}\n{result.stderr or ''}"
                    self._ass_supported = result.returncode == 0 and "Filter ass" in output
                except Exception:
                    self._ass_supported = False
            return self._ass_supported

    def drawtext_filter_supported(self) -> bool:
        """Whether this FFmpeg has drawtext (needs libfreetype at build time).

        Stock distro/NAS binaries often ship libass *without* drawtext; the
        legacy caption path and the drawtext-expression effects then fail with
        'Filter not found' and the clip renders with no text at all. When it is
        missing, every overlay goes through libass instead. Cached per process.
        """
        with self._ass_lock:
            if self._drawtext_supported is None:
                try:
                    result = subprocess.run(
                        [self.settings.ffmpeg_bin, "-hide_banner", "-h", "filter=drawtext"],
                        capture_output=True, text=True, timeout=10,
                    )
                    # `-h filter=x` exits 0 either way and prints "Unknown
                    # filter 'x'." on stdout, so look at the text, not the rc.
                    output = f"{result.stdout or ''}\n{result.stderr or ''}"
                    self._drawtext_supported = result.returncode == 0 and "Unknown filter" not in output and "Filter drawtext" in output
                except Exception:
                    # No usable ffmpeg to ask (tests, offline dev): assume the
                    # container build, which hard-checks drawtext at image time.
                    self._drawtext_supported = True
            return self._drawtext_supported

    def _text_filter(self, item: dict[str, Any], defaults: dict[str, Any], width: int, height: int, ass_path: Path | None = None, lead_in: float = 0.0,
                     transform_blocked: bool = False, layer_fps: int = 30, layer_duration: float = 5.0,
                     hold: float | None = None) -> str | LayeredText | None:
        """Dispatch to the dual text-effect engine (backend/app/text_effects.py).

        ``textStart``/``textEnd`` are what the storyline handles set: seconds
        from the start of the clip's *visible hold*. The normalized segment
        opens with the incoming transition handle (``lead_in`` cloned frames
        that the previous clip crossfades into), so both times are shifted by
        it — otherwise every caption after the first clip appears and
        disappears one transition-length too early.

        Items whose three slots are all at their historic defaults get the exact
        drawtext filter this method always produced; anything that needs libass
        gets a per-clip .ass overlay (written to `ass_path` in the job work
        dir). On FFmpeg builds without the `ass` filter every slot degrades to
        the plain fades rather than failing the render.
        """
        if overlay_plan(item) is None:
            # No caption window means no filter *at all* — and with it, no
            # karaoke: `textEnabled: false` hides the sung words too, because
            # they are the caption. Intended for someone who hid the text, and
            # baffling for a project that lost the flag on the way in, so the log
            # names the slide that ends up drawing nothing.
            if ass_path is not None and isinstance(item.get("karaoke"), dict) and str(item.get("text") or "").strip():
                log.warning("Slide %s carries karaoke timings but draws no caption — %s",
                            ass_path.name, karaoke_mod.degrade_reason(item) or "its caption window is empty")
            return None
        # Normalize the window before shifting it into the segment's incoming
        # handle.  The visible hold ends at `hold`; the outgoing transition
        # starts there, so an invalid/saved timing value must never be allowed
        # to leak into the xfade source.  Extending the temporary duration by
        # lead_in keeps the shifted window inside the normalized segment while
        # preserving its original relationship to the visible hold.
        start, end = normalize_text_window(item)
        # How long this slide is really on screen. The caller passes it (`hold`), and
        # for a picture that number is the item's own `duration` — but for a movie it
        # is not, because a movie's duration is a floor and never a cap: the renderer
        # plays it to the end of the file (`durations[i] = max(duration, kept runtime)`),
        # and the karaoke editor bounds its sentence strip by that clip length
        # (`karaokeClipWindow` in src/karaokeCore.ts). Trusting `duration` alone here
        # therefore cut every word tapped past the duration box out of the render: the
        # sung line lost its tail, or all of it, silently — a finished MP4 with no
        # caption and nothing in the file to explain it. The item's own duration stays
        # in as the floor, so a slide the renderer shortened to zero-length (a text-free
        # hold in a fast preview) keeps exactly the window it always had.
        duration = _seconds(item.get("duration") or 5, 5.0)
        hold = max(0.2, duration, _seconds(hold, 0.0))
        item = {
            **item,
            "duration": hold + max(0.0, lead_in),
            "textStart": start + max(0.0, lead_in),
            "textEnd": end + max(0.0, lead_in),
        }
        has_ass = self.ass_filter_supported()
        has_drawtext = self.drawtext_filter_supported()
        if has_ass and ass_path is not None and karaoke_mod.has_karaoke(item):
            # Karaoke text: one .ass event per sentence with \kf per character.
            # It *is* the caption, so it takes over from the effect stack and
            # from drawtext — and, like every other ASS feature, it degrades to
            # the plain caption (words shown, no sweep) on a build without
            # libass instead of failing the render.
            doc = karaoke_document(item, defaults, width, height, lead_in, hold=hold)
            if doc is not None:
                ass_path.parent.mkdir(parents=True, exist_ok=True)
                ass_path.write_text(doc, encoding="utf-8")
                # One line per karaoke slide, naming the fonts directory libass
                # was handed: once a document exists an absent sung caption has
                # only two explanations left — no events, or no font — and this
                # is the only place the second can still be told apart.
                log.info("Karaoke overlay %s: %d event(s), fonts from %s",
                         ass_path.name, doc.count("Dialogue:"), self.settings.fonts_dir or "fontconfig defaults")
                return karaoke_overlay_filter(ass_path, self.settings.fonts_dir)
            # The document is the last gate before FFmpeg, and it can close on a
            # block the editor still shows as timed. Without this line the slide
            # silently loses its words and nothing ever says so.
            log.warning("Slide %s has karaoke timings but no document was built — %s",
                        ass_path.name, karaoke_mod.degrade_reason(item) or "unknown")
        elif ass_path is not None and isinstance(item.get("karaoke"), dict):
            reason = karaoke_mod.degrade_reason(item)
            if not reason and not has_ass:
                reason = "this FFmpeg build has no 'ass' filter, which word timing needs"
            if reason:
                log.warning("Slide %s keeps its karaoke out of the render — %s", ass_path.name, reason)
        if has_stack(item):
            # Stacked effects (textFx): the channel compositor in text_motion.py.
            # It needs libass; without it the caption keeps its words, position
            # and style with the plain fades the stack starts and ends with.
            if has_ass and ass_path is not None:
                bg = None
                change = frame_colour_change(item) if item.get("type") in ("title", "collage") else None
                if change is not None:
                    bg = BgChange(
                        colour_a=str(item.get("frameBackground") or "#30382a"), colour_b=change["to"],
                        transition=self.resolve_xfade(change["transition"]),
                        start=max(0.0, lead_in) + change["start"], time=change["time"],
                    )
                return build_text_motion_overlay(item, defaults, width, height, layer_fps, item["textStart"], item["textEnd"],
                                                 self.settings.fonts_dir, ass_path, bg)
            log.warning("FFmpeg build lacks the libass 'ass' filter; stacked text effects degrade to fades")
            item = {**item, **stack_fallback_fields(item)}
            item.pop("textFx", None)
        # Underline is an ASS-only typography feature (drawtext has no
        # underline flag). Treat it like an ASS effect for capability probing;
        # on a build without libass, keep the caption and degrade only the
        # unsupported underline/effect rather than dropping the whole overlay.
        needs_ass = plan_engine(overlay_plan(item)) == "ass" or bool(item.get("textUnderline"))
        if needs_ass and not has_ass:
            log.warning("FFmpeg build lacks the libass 'ass' filter; text effects/underline degrade to fades")
            item = {**item, "textFxEnter": "Fade", "textFxWhile": "None (static)", "textFxExit": "Fade out", "textUnderline": False}
        if not has_ass and not has_drawtext:
            log.error("FFmpeg build has neither 'drawtext' nor 'ass' — captions cannot be drawn")
            return None
        # No drawtext (stock builds): route everything through libass.
        # Rotate/squash captions need the drawtext layer path: with drawtext
        # missing, or when the slide's graph is already filter_complex
        # (transform_blocked: lasso cut-out / colour-change title), the turn
        # degrades inside build_text_overlay.
        return build_text_overlay(item, defaults, width, height, self.settings.fonts_dir, ass_path, font_file,
                                  force_ass=has_ass and not has_drawtext,
                                  layered_ok=has_drawtext and not transform_blocked,
                                  layer_fps=layer_fps, layer_duration=layer_duration)

    def render(self, project: dict[str, Any], kind: str, work: Path, cancelled: threading.Event, progress: Callable[[float,str],None]) -> Path:
        media = list(project.get("media", []))
        if not media:
            raise RenderError("The project contains no media")
        # Fast proxy mode is intentionally a diagnostic render: it checks text
        # timing and transitions, so the soundtrack and original movie audio
        # are unnecessary work. Do not even probe those files during validation
        # when this option is selected.
        fast_preview = kind == "preview" and project.get("previewMode") == "fast"
        validation_project = {**project, "media": media}
        if fast_preview:
            validation_project["soundtrack"] = {"tracks": []}
        self._validate_media(validation_project)
        output_settings = project.get("output", {})
        if kind == "preview":
            width, height, fps, bitrate = 640, 360, 24, "2M"
        else:
            width, height = RESOLUTIONS.get(output_settings.get("resolution"), (1920, 1080))
            fps = int(parse_number(output_settings.get("frameRate", "30"), 30))
            bitrate = f"{parse_number(output_settings.get('bitrate', '8'), 8):g}M"
        defaults = project.get("textDefaults", {})
        log_file = work / "ffmpeg.log"
        # Start with an unambiguous job header in both the log file and the
        # stage column — when a user later pastes ffmpeg.log we can see exactly
        # which slides/transitions the job held.
        try:
            with log_file.open("w", encoding="utf-8") as _lf:
                _lf.write(f"# render {kind} — {len(media)} slides, {len(self.effective_transitions(media))} transitions\n")
                for _i, _it in enumerate(media):
                    _lf.write(f"# slide {_slide_stage_label(_it, _i, len(media))} type={_it.get('type','image')} dur={_it.get('duration')} trans={_it.get('transition','—')}\n")
        except OSError:
            pass
        track_count = len(project.get("soundtrack", {}).get("tracks", [])) if not fast_preview else 0
        stage0 = f"Preparing soundtrack — {track_count} tracks" if not fast_preview else f"Preparing fast preview — {len(media)} slides"
        progress(1, stage0)
        try:
            soundtrack = None if fast_preview else self._make_soundtrack(project, work, cancelled, log_file)
        except RenderError as exc:
            raise RenderError(f"Soundtrack preparation failed — {exc}") from exc
        if not fast_preview:
            log.info("Soundtrack ready: %s", soundtrack or "no soundtrack")
        if not fast_preview and project.get("soundtrack",{}).get("policy") == "Fit slideshow to audio":
            # Original movie audio is part of the sound program too.  When it
            # outlasts the music bed, fitting only to the soundtrack would end
            # the calculated audio time early and incorrectly shrink photos.
            audio_duration = self._probe_duration(soundtrack) if soundtrack else 0.0
            source_transitions = self.effective_transitions(media)
            cursor = 0.0
            for index, item in enumerate(media):
                hold = max(.2, float(item.get("duration", 5)))
                if item.get("type") == "video" and item.get("audioSource") == "original":
                    try:
                        hold = max(hold, self._probe_duration(source_path(self.settings, item)))
                    except Exception as exc:
                        log.warning("Could not probe original-audio video duration for %s: %s", item.get("name"), exc)
                    audio_duration = max(audio_duration, cursor + hold)
                cursor += hold + (source_transitions[index] if index < len(source_transitions) else 0.0)
            transition_total = sum(source_transitions)
            duration_total = sum(max(.2, float(x.get("duration",5))) for x in media)
            if audio_duration > transition_total and duration_total > 0:
                # Holds scale to fill the audio; transitions retain their set duration.
                # Videos are excluded from scaling so a full movie is never shortened.
                factor = (audio_duration - transition_total) / duration_total
                photo_holds = [max(.2, float(item.get("duration", 5))) for item in media if item.get("type") != "video"]
                if factor < 1 and photo_holds and min(photo_holds) * factor < MIN_FIT_HOLD:
                    # The soundtrack is shorter than the show by more than the show can
                    # absorb. Shrinking anyway is the destructive reading of "fit": keep
                    # the timings the user set, let the music end, and say which numbers
                    # disagreed — a silent truncation here is indistinguishable from a
                    # broken encoder, and cost a long hunt for one.
                    log.warning(
                        "Soundtrack is %.1fs, the slideshow is %.1fs: fitting to audio would leave its shortest photo "
                        "with %.2fs, under the %.1fs floor — keeping the slide timings and letting the music fade",
                        audio_duration, duration_total + transition_total, min(photo_holds) * factor, MIN_FIT_HOLD)
                else:
                    scaled: list[dict[str, Any]] = []
                    for item in media:
                        if item.get("type") == "video":
                            scaled.append(item)
                            continue
                        hold = max(.2, float(item.get("duration", 5)) * factor)
                        # The caption window stretches with its clip so a text that
                        # covered "the middle third" still does. Both ends move: a window
                        # scaled on one side only would slide off the shortened hold.
                        text_end = min(float(item.get("textEnd", item.get("duration", 5))) * factor, hold)
                        text_start = min(float(item.get("textStart") or 0.0) * factor, max(0.0, text_end - 0.3))
                        scaled.append({**item, "duration": hold, "textStart": text_start, "textEnd": text_end})
                    media = scaled
        segments: list[Path] = []
        transitions = self.effective_transitions(media)
        # Resolve hold durations. Videos normally play through to the end of
        # the source file — the configured duration is only a floor, never a
        # ceiling that would cut the movie short before the next transition.
        # A trimmed movie is the exception: its "end" is the OUT point, so the
        # hold follows the kept section instead of the whole file.
        durations: list[float] = []
        native_video_durations: list[float | None] = []
        # Per item: the IN/OUT window of a trimmed movie, else None.
        video_windows: list[dict[str, float] | None] = []
        for item in media:
            if item.get("previewTrim"):
                # The two-clip transition preview is the transition and nothing
                # else: no hold on either side, so the sample opens and closes
                # with the crossfade and lasts exactly as long as it does.  The
                # segments still carry the full transition as their xfade
                # handle, which is where the outgoing and incoming pictures are
                # seen.  No probing: the caller has already cut the sources.
                durations.append(0.0)
                native_video_durations.append(None)
                video_windows.append(None)
                continue
            if fast_preview and len(media) > 1 and not self.preview_has_text(item):
                # A picture with no caption has no diagnostic hold to inspect.
                # Leave its incoming/outgoing handles intact so the configured
                # transition still renders accurately, but omit the expensive
                # static part. A one-slide text-free preview keeps a tiny
                # fallback hold because there is no transition to display.
                durations.append(0.0)
                native_video_durations.append(None)
                video_windows.append(None)
                continue
            hold = max(.2, float(item.get("duration", 5)))
            native: float | None = None
            window: dict[str, float] | None = None
            if item.get("type") == "video":
                probed: float | None = None
                try:
                    probed = self._probe_duration(source_path(self.settings, item))
                except Exception as exc:
                    log.warning("Could not probe video duration for %s: %s", item.get("name"), exc)
                    probed = None
                if probed is not None and probed > 0:
                    window = video_trim_window(item, probed)
                    native = window["kept"] if window else probed
                    hold = max(hold, native)
            durations.append(hold)
            native_video_durations.append(native)
            video_windows.append(window)
        # Give xfade incoming/outgoing handles while preserving every configured
        # clip hold in full.  These handles make transition time additive.
        segment_durations = [
            duration + (transitions[index - 1] if index else 0) + (transitions[index] if index < len(transitions) else 0)
            for index, duration in enumerate(durations)
        ]
        progress(2, f"Normalizing media — {len(media)} slides")
        for index, item in enumerate(media):
            if cancelled.is_set(): raise RenderError("Render cancelled by user")
            slide_label = _slide_stage_label(item, index, len(media))
            duration = segment_durations[index]
            segment = work / f"segment-{index:04d}.mp4"
            kind_name = item.get("type", "image")
            # Collage slides ride the generated-frame pipeline: a colour
            # background with photos and caption composited on top, exactly
            # like a title frame, just with photo inputs attached.
            generated = kind_name in ("title", "collage")
            ken_burns = ken_burns_settings(item)
            if kind_name == "image":
                # Photos are never cropped: fit the whole picture in the frame and
                # fill the letterbox bars with a blurred copy. Ken Burns clips are
                # fitted smaller (by the slide's own strength) so the zoom still
                # cannot reach the picture edges.
                base_filter = fit_frame_filter(width, height, fps, ken_burns["zoom"] if ken_burns else 1.0)
            elif kind_name == "video":
                # Movies are never cropped either: the whole picture is shown
                # over the chosen backdrop (blurred movie or a solid colour).
                base_filter = movie_frame_filter(item, width, height, fps)
            else:
                base_filter = fill_frame_filter(width, height, fps)
            command = [self.settings.ffmpeg_bin, "-hide_banner", "-y"]
            clip_t = format_ffmpeg_number(duration)
            lead_in = transitions[index - 1] if index else 0.0
            lead_out = transitions[index] if index < len(transitions) else 0.0
            if generated:
                # CSS gradients are useful in the editor preview but cannot be
                # rendered by FFmpeg's color source. Accept only an exact CSS
                # hex colour and convert it to FFmpeg's unambiguous 0xRRGGBB
                # syntax; this prevents a selected colour being parsed as the
                # black/default background on some FFmpeg builds.
                background = str(item.get("frameBackground", "#30382a"))
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", background):
                    background = "#30382a"
                ffmpeg_background = "0x" + background[1:]
                # A collage may replace the colour bed with a library picture
                # (optionally blurred). It becomes input 0, filled to the
                # frame like a full-bleed photo; the colour-change xfade only
                # exists between two colours, so it is skipped for pictures.
                collage_open = normalize_collage(item)
                bg_picture = None
                if collage_open is not None and collage_open.get("backgroundImage"):
                    try:
                        bg_picture = collage_background(self.settings, item)
                    except (FileNotFoundError, UnsafePath) as exc:
                        raise RenderError(f"Slide {slide_label} failed — {exc}") from exc
                frame_bg = item.get("frameBackgroundImage")
                if bg_picture is None and isinstance(frame_bg, str) and frame_bg:
                    try:
                        src = source_path(self.settings, {"path": frame_bg, "name": ""})
                        if not src.is_file():
                            raise FileNotFoundError(f"Text frame background picture is missing: {frame_bg}")
                        bg_picture = src
                    except (FileNotFoundError, UnsafePath) as exc:
                        raise RenderError(f"Slide {slide_label} failed — {exc}") from exc
                if bg_picture is not None:
                    command += ["-loop", "1", "-framerate", str(fps), "-t", clip_t, "-i", str(bg_picture)]
                else:
                    command += ["-f", "lavfi", "-i", f"color=c={ffmpeg_background}:s={width}x{height}:r={fps}:d={clip_t}"]
                    colour_change = frame_colour_change(item)
                    if colour_change is not None:
                        # Second colour as another lavfi source; both are xfaded
                        # below with the user's transition. The caption is drawn
                        # afterwards so it stays fixed on top of the changing bed.
                        command += ["-f", "lavfi", "-i", f"color=c=0x{colour_change['to'][1:]}:s={width}x{height}:r={fps}:d={clip_t}"]
                # A photo collage (the item's `collage` spec) adds one image
                # input per photo; the composite graph is built below.
                if collage_open is not None:
                    try:
                        for photo_src in collage_inputs(self.settings, item):
                            if Path(photo_src).suffix.lower() in VIDEO_EXTENSIONS:
                                # Video cells remain moving streams.
                                command += ["-stream_loop", "-1", "-t", clip_t, "-i", photo_src]
                            else:
                                # Decode once; collage_graph repeats the already
                                # fitted still, rather than decoding a full-size
                                # JPEG once per frame.
                                command += ["-framerate", str(fps), "-i", photo_src]
                    except (FileNotFoundError, UnsafePath) as exc:
                        raise RenderError(f"Slide {slide_label} failed — {exc}") from exc
            else:
                source = source_path(self.settings, item)
                if not source.exists(): raise RenderError(f"Media file is missing: {source}")
                # Still images default to 25 fps. Without an explicit -framerate
                # matching the output, `-t 5` yields 125 frames which fps=30
                # then shortens to ~4.17s and every xfade offset is late.
                if kind_name == "image":
                    command += ["-loop", "1", "-framerate", str(fps), "-t", clip_t, "-i", str(source)]
                else:
                    # Play the movie once through. Never stream_loop a video:
                    # looping would restart the clip mid-hold or during the
                    # transition handle, cutting the story short visually.
                    # Transition handles and any hold beyond the native length
                    # are filled by freezing the first/last frame via tpad.
                    # A trimmed movie contributes only its IN/OUT section:
                    # -ss before -i is a fast input seek (frame-accurate since
                    # FFmpeg 2.1 because the decoder still walks to the exact
                    # PTS), and -t caps how much is read after it.
                    window = video_windows[index]
                    if item.get("previewTrim"):
                        seek = max(0.0, float(item.get("trimStart") or 0.0))
                        limit: float | None = None
                    elif window:
                        seek, limit = window["start"], window["kept"]
                    elif fast_preview and not self.preview_has_text(item):
                        # A text-free movie contributes only a transition
                        # handle, but it must still begin at the editor's trim
                        # point. The output -t below limits decoding to the
                        # short handle, so probing the full source is avoided.
                        seek = max(0.0, float(item.get("trimStart") or 0.0))
                        limit = None
                    else:
                        seek, limit = 0.0, None
                    if seek > 0.001:
                        command += ["-ss", format_ffmpeg_number(seek)]
                    command += ["-i", str(source)]
                    if limit is not None and limit > 0.001:
                        command += ["-t", format_ffmpeg_number(limit)]
            # Everything that reshapes the picture itself (the quarter turn from
            # the preview popup, then straightening and the crop rectangle) runs
            # before the frame fit, so the blurred letterbox backdrop and the
            # Ken Burns zoom see the picture exactly the way the editor shows it.
            prefix: list[str] = []
            if kind_name == "image":
                turn = rotation_filter(item.get("rotation"))
                if turn:
                    prefix.append(turn)
            crop = normalize_crop(item) if not generated else None
            if crop:
                prefix += crop_filters(crop)
            if generated and bg_picture is not None:
                fit = (collage_open or {}).get("backgroundFit") if collage_open else item.get("frameBackgroundFit")
                look_src = (collage_open or {}).get("backgroundLook") if collage_open else item.get("frameBackgroundLook")
                if not isinstance(look_src, dict):
                    look_src = {}
                # The stored crop coordinates are fractions of the source
                # picture, so straighten/rect-crop it before scaling and fitting
                # into the output frame (the same order as ordinary pictures).
                bed = crop_filters(normalize_crop({"crop": look_src.get("crop")}))
                bed.append(bg_fit_filter(fit, width, height))
                if collage_open is None:
                    # Text frame with a picture: the same blur strength the photo
                    # collage offers (0..1, twin of the preview's .collage-bg blur).
                    try:
                        frame_blur = float(item.get("frameBackgroundBlur") or 0.0)
                    except (TypeError, ValueError):
                        frame_blur = 0.0
                    if frame_blur > 0.001:
                        bed.append(f"boxblur={bg_blur_radius(min(1.0, frame_blur))}:2")
                look = picture_look(look_src, width, height)
                if look:
                    bed.append(look)
                bed.append(f"fps={fps}")
                base_filter = ",".join(x for x in bed if x)
            filters = prefix + [base_filter]
            if ken_burns:
                # Per-slide motion, strength and focus point. The motion is
                # paced over the slide's own hold, so a 3 s and a 12 s slide
                # both complete it; during the transition handles that follow
                # the window simply stays at its end position.
                filters.append(ken_burns_filter(ken_burns, width, height, fps, durations[index]))
            if kind_name == "video":
                # Freeze the opening frame for the incoming xfade handle and the
                # closing frame for the outgoing handle (plus any extra hold the
                # user configured beyond the native runtime). The full movie
                # plays uninterrupted between those pads.
                native = native_video_durations[index]
                if native is not None and native > 0:
                    pad_start = lead_in
                    # After the native movie finishes we still need: remaining
                    # hold past native (if user extended duration) + outgoing
                    # transition.
                    pad_end = max(0.0, durations[index] - native) + lead_out
                    if pad_start > 0.0005 or pad_end > 0.0005:
                        filters.append(
                            f"tpad=start_mode=clone:start_duration={format_ffmpeg_number(pad_start)}"
                            f":stop_mode=clone:stop_duration={format_ffmpeg_number(pad_end)}"
                        )
                elif lead_in > 0.0005 or lead_out > 0.0005:
                    # Probe failed: still pad the transition handles by cloning
                    # edge frames, but do not invent a "native" length of 0
                    # which would turn the whole segment into frozen frames.
                    filters.append(
                        f"tpad=start_mode=clone:start_duration={format_ffmpeg_number(lead_in)}"
                        f":stop_mode=clone:stop_duration={format_ffmpeg_number(lead_out)}"
                    )
            # Picture looks (filters/effects chosen in the preview popup). They
            # run after zoompan, so they process output-sized frames instead of
            # 24 MP sources, and before drawtext, so captions keep their own
            # colour. The blurred letterbox backdrop is already part of the
            # frame at this point, which is why it picks the same look up —
            # exactly what the browser preview shows.
            if not generated:
                look = picture_look(item, width, height)
                if look:
                    filters.append(look)
            # Graph shape of this slide is decided before the caption: a
            # rotate/squash caption needs the plain chain plus a second
            # (transparent colour-source) stream, which the lasso and
            # colour-change graphs below cannot share.
            colour_change = frame_colour_change(item) if generated else None
            cut_out = lasso_plan(crop)
            collage_spec = normalize_collage(item) if generated else None
            # A picture background replaces the colour bed — and with it the
            # colour-change xfade (that transition lives between two colours).
            bg_picture_spec = bool((collage_spec and collage_spec.get("backgroundImage")) or item.get("frameBackgroundImage"))
            if bg_picture_spec:
                colour_change = None
            # `hold` is this slide's visible hold, handles excluded: karaoke is
             # timed by ear against the movie, so the render needs to know how long
             # the picture is really on screen before it clips the sung line.
            text_filter = self._text_filter(item, defaults, width, height, work / f"text-{index:04d}.ass", lead_in=lead_in,
                                            transform_blocked=cut_out is not None or colour_change is not None,
                                            layer_fps=fps, layer_duration=duration, hold=durations[index])
            # Everything before the caption — a collage composites its photos
            # on this base, then the caption and the format tail close the graph.
            base_filters = list(filters)
            if isinstance(text_filter, str) and text_filter: filters.append(text_filter)
            filters += ["format=yuv420p", "settb=AVTB", "setpts=PTS-STARTPTS"]
            # A lasso cut-out needs the mask as a second input, which -vf cannot
            # express: the hole is filled by compositing a blurred copy of the
            # same picture through the mask (see picture_crop.lasso_graph).
            if collage_spec is not None:
                # Photo collage: each photo becomes a matted sprite (polaroid
                # mat + soft shadow, animated) overlaid on the colour base; the
                # caption and format tail close the graph. A colour-change
                # xfade, if any, feeds the base the photos land on.
                base_chain = ",".join(base_filters)
                photo_lines, last = collage_graph(
                    item, width, height, fps, duration, lead_in,
                    1 + (1 if colour_change is not None else 0), "cb", self.settings,
                    loop_stills=True, compact_ladders=True)
                tail = ([text_filter] if isinstance(text_filter, str) and text_filter else []) + \
                       ["format=yuv420p", "settb=AVTB", "setpts=PTS-STARTPTS"]
                if colour_change is not None:
                    offset = lead_in + colour_change["start"]
                    head = (
                        f"[0:v][1:v]xfade=transition={quote_xfade_value(self.resolve_xfade(colour_change['transition']))}"
                        f":duration={format_ffmpeg_number(colour_change['time'])}:offset={format_ffmpeg_number(offset)}[bg];"
                        f"[bg]{base_chain}[cb];"
                    )
                elif bg_picture_spec:
                    # Input 0 is the background picture: fill the frame with
                    # it and blur it by the chosen strength.
                    blur = float(collage_spec.get("backgroundBlur") or 0.0)
                    chain = base_chain + (f",boxblur={bg_blur_radius(blur)}:2" if blur > 0.001 else "")
                    head = f"[0:v]{chain}[cb];"
                else:
                    head = f"[0:v]{base_chain}[cb];"
                if isinstance(text_filter, LayeredText):
                    layer = text_filter
                    graph = (head + "".join(photo_lines) +
                             f"[{last}]format=yuv420p,settb=AVTB,setpts=PTS-STARTPTS[base];"
                             f"color=c=black@0.0:s={layer.layer_size}x{layer.layer_size}:r={fps}:d={clip_t}"
                             f",format=rgba,{layer.chain},settb=AVTB,setpts=PTS-STARTPTS[tx];"
                             f"[base][tx]overlay=x={quote_filter_value(layer.overlay_x)}"
                             f":y={quote_filter_value(layer.overlay_y)}[v]")
                else:
                    graph = head + "".join(photo_lines) + f"[{last}]{','.join(tail)}[v]"
                # A collage may have hundreds of scale and overlay filters.
                # FFmpeg's default graph thread count follows the host CPU count;
                # on a NAS this can multiply memory and threads for every filter
                # before the first frame. Use one graph worker for this segment.
                command += ["-filter_complex_threads", "1", "-filter_complex", graph, "-map", "[v]"]
            elif cut_out is not None:
                mask_path = work / f"mask-{index:04d}.pgm"
                mask_path.write_bytes(lasso_mask_pgm(cut_out["points"]))
                command += lasso_inputs(mask_path, fps, duration)
                command += [
                    "-filter_complex", lasso_graph(cut_out, 1, prefix, filters[len(prefix):]),
                    "-map", "[v]",
                ]
            elif colour_change is not None:
                # The visible hold starts after the incoming xfade handle, so the
                # user's "start at" is shifted by lead_in inside this segment.
                offset = lead_in + colour_change["start"]
                graph = (
                    f"[0:v][1:v]xfade=transition={quote_xfade_value(self.resolve_xfade(colour_change['transition']))}"
                    f":duration={format_ffmpeg_number(colour_change['time'])}:offset={format_ffmpeg_number(offset)}[bg];"
                    f"[bg]{','.join(filters)}[v]"
                )
                command += ["-filter_complex", graph, "-map", "[v]"]
            elif isinstance(text_filter, LayeredText):
                # Rotate/squash caption: the text rides a transparent square
                # layer, scaled and rotated around its centre (the text
                # anchor), and overlaid back. The layer's own time base is
                # normalised to match the base stream like every other chain.
                layer = text_filter
                graph = (
                    f"[0:v]{','.join(filters)}[base];"
                    f"color=c=black@0.0:s={layer.layer_size}x{layer.layer_size}:r={fps}:d={clip_t}"
                    f",format=rgba,{layer.chain},settb=AVTB,setpts=PTS-STARTPTS[tx];"
                    f"[base][tx]overlay=x={quote_filter_value(layer.overlay_x)}:y={quote_filter_value(layer.overlay_y)}[v]"
                )
                command += ["-filter_complex", graph, "-map", "[v]"]
            else:
                command += ["-vf", ",".join(filters)]
            command += ["-an", "-t", clip_t, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(segment)]
            # Live stage shows exactly which slide is being encoded — essential
            # when a particular photo or codec trips FFmpeg (see 2026-09-15
            # 'No such filter: 0)' which hid which slide's graph broke).
            log.info("Encoding slide %s (%s) — segment %ss hold+handles", slide_label, kind_name, format_ffmpeg_number(duration))
            try:
                with log_file.open("a", encoding="utf-8") as _lf:
                    _lf.write(f"\n=== Slide {slide_label} — {kind_name} {format_ffmpeg_number(duration)}s segment start ===\n")
            except OSError:
                pass
            progress(5 + 45 * index / len(media), f"Encoding slide {slide_label} — {kind_name} ({format_ffmpeg_number(duration)}s)")
            try:
                def slide_progress(seconds: float) -> None:
                    fraction = min(1.0, max(0.0, seconds / max(duration, 0.001)))
                    progress(5 + 45 * (index + fraction) / len(media),
                             f"Encoding slide {slide_label} — {kind_name} ({min(seconds, duration):.1f}s / {duration:.1f}s)")
                self._run_ffmpeg(command, cancelled, log_file, on_time=slide_progress)
            except RenderError as exc:
                # stage is overwritten to 'Failed' on exit; slide must be in error_message
                raise RenderError(f"Slide {slide_label} failed — {exc}") from exc
            segments.append(segment)
            progress(5 + 45 * (index + 1) / len(media), f"Prepared slide {slide_label}")

        # Transition specs per gap (include easing/params/reverse). We keep resolved names for fallback logging but build filter via build_transition_xfade.
        xfade_names = [self.resolve_xfade(str(media[index].get("transition", "Fade"))) for index in range(len(media) - 1)]
        total_duration = sum(durations) + sum(transitions)
        # When each slide begins in the finished file. The movie-audio delays below and A6's chapter
        # marks are both written from this one list, so a chapter boundary cannot land anywhere
        # other than the cut it is supposed to sit on.
        starts: list[float] = []
        _cursor = 0.0
        for _index, _duration in enumerate(durations):
            starts.append(_cursor)
            _cursor += _duration + (transitions[_index] if _index < len(transitions) else 0.0)
        chapters = chapter_marks(media, starts, durations, total_duration)
        progress(55, f"Composing timeline — {len(media)} slides, {len(transitions)} transitions")
        if kind == "preview":
            target_dir = self.settings.preview_dir
            filename = f"project-{project.get('id','new')}-preview-{uuid.uuid4().hex[:8]}.mp4"
        else:
            output = self.render_output_path(project)
            target_dir = output.parent
            filename = output.name
        target_dir.mkdir(parents=True, exist_ok=True)
        output = target_dir / filename
        encoder_label = str(output_settings.get("encoder", "Auto"))
        bitrate_value = parse_number(bitrate, 2)
        encoder = self.select_encoder(encoder_label, width=width, height=height, bitrate=bitrate,
                                      bitrate_value=bitrate_value, fps=fps)        # VA-API consumes frames on the GPU: both filter graphs must end with a
        # hwupload hop, and each command opens the device once via -vaapi_device
        # (which also makes it the default device for the graph's filters).
        hw_device_args = ["-vaapi_device", self._vaapi_device] if encoder == "h264_vaapi" and self._vaapi_device else []
        hw_tail = upload_graph(encoder)

        def encode_args_for(codec: str, *, intermediate: bool) -> list[str]:
            # Every part is stitched later with -c:v copy, so all of them must
            # share one H.264 parameter set: same profile/level, no B-frames
            # (which also keeps DTS monotonic at the joins), identical GOP and
            # timescale. Without this a hold encoded after a CPU fallback and a
            # transition encoded on the GPU decode as stripes/garbage because
            # the MP4 carries only the first part's SPS/PPS.
            pinned = intermediate_pin(fps) if intermediate else []
            if codec == "h264_vaapi":
                # Frames arrive as VA-API surfaces from hwupload, so nv12/yuv420p
                # does not apply. -low_power selects the VDENC entrypoint that
                # NAS-class iGPUs (Apollo Lake) offer as their only encode path;
                # the probe remembers whether this host needs it. Some of those
                # entrypoints accept only constant-QP rate control (the DS918+),
                # so the probe also remembers the working rc mode: CQP maps the
                # bitrate preset to a quantizer instead of passing -b:v through.
                args = ["-c:v", codec]
                if self._vaapi_rc_mode == "cqp":
                    args += ["-rc_mode", "CQP", "-qp", str(vaapi_qp_for_bitrate(bitrate_value))]
                else:
                    args += ["-b:v", bitrate, "-maxrate", bitrate, "-bufsize", f"{bitrate_value * 2:g}M"]
                if self._vaapi_low_power:
                    args += ["-low_power", "1"]
            elif codec == "h264_qsv":
                args = ["-c:v", codec, "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", f"{bitrate_value * 2:g}M", "-pix_fmt", "nv12"]
            else:
                preset = "veryfast" if intermediate else "medium"
                args = ["-c:v", codec, "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", f"{bitrate_value * 2:g}M", "-preset", preset, "-pix_fmt", "yuv420p"]
            if not intermediate:
                args += ["-movflags", "+faststart"]
            return pinned + TIMELINE_COLOUR_ARGS + args

        def cpu_variant(command: list[str]) -> list[str]:
            """The same compose command re-targeted at libx264."""
            if encoder not in command:
                return list(command)  # e.g. the final -c:v copy mux: nothing to retarget
            if encoder == "h264_qsv":
                patched = list(command)
                idx = patched.index("h264_qsv")
                patched[idx] = "libx264"
                if "-pix_fmt" in patched:
                    pix = patched.index("-pix_fmt")
                    patched[pix + 1] = "yuv420p"
                if "-preset" not in patched:
                    patched[idx + 1:idx + 1] = ["-preset", "medium"]
                return patched
            # VA-API: drop the device, the hwupload hops and the encoder
            # options, then hand the software frames straight to x264.
            patched: list[str] = []
            skip = False
            for position, arg in enumerate(command):
                if skip:
                    skip = False
                    continue
                if arg in ("-vaapi_device", "-low_power", "-rc_mode", "-qp"):
                    skip = True  # and its value
                    continue
                if arg in ("-filter_complex", "-vf") and position + 1 < len(command):
                    patched.append(arg)
                    # Reverting only the `,hwupload` hop would leave the GPU's pixel
                    # format on a software encode: x264 would be handed NV12 frames and
                    # the part would be written in a format the rest of the timeline does
                    # not use, which is the same class of mistake as the upload itself.
                    patched.append(command[position + 1].replace(HW_UPLOAD_GRAPH, "format=yuv420p"))
                    skip = True
                    continue
                if arg == "h264_vaapi":
                    patched.append("libx264")
                    continue
                patched.append(arg)
            return patched[:-1] + ["-preset", "medium", "-pix_fmt", "yuv420p"] + patched[-1:]

        # Compose commands that already succeeded on the hardware encoder, so a
        # later CPU fallback can redo them: parts from two encoders must never
        # meet in one -c:v copy stitch.
        hw_done: list[list[str]] = []
        cpu_only = {"on": encoder == "libx264"}

        def run_compose(command: list[str], *, allow_hw_fallback: bool) -> None:
            if cpu_only["on"] and encoder != "libx264":
                self._run_ffmpeg(cpu_variant(command), cancelled, log_file)
                return
            try:
                self._run_ffmpeg(command, cancelled, log_file)
                if encoder != "libx264":
                    hw_done.append(command)
            except RenderError:
                if not allow_hw_fallback or encoder == "libx264":
                    raise
                progress(70, f"{encoder} unavailable; retrying on CPU")
                log.warning("%s failed; falling back to libx264 for every timeline part", encoder)
                cpu_only["on"] = True
                for earlier in hw_done:
                    self._run_ffmpeg(cpu_variant(earlier), cancelled, log_file)
                hw_done.clear()
                self._run_ffmpeg(cpu_variant(command), cancelled, log_file)
                return

        # Build the timeline as individual hold and transition units.  Do not
        # chain xfade filters: a chain has quadratic full-resolution work and
        # can stall (or fail) on CPU-only NAS hardware.  Each transition below
        # opens exactly two already-normalized clips, then FFmpeg's concat
        # demuxer joins compatible MP4s without decoding them again.
        timeline_parts: list[Path] = []
        for index, segment in enumerate(segments):
            if cancelled.is_set():
                raise RenderError("Render cancelled by user")
            lead_in = transitions[index - 1] if index else 0.0
            hold = durations[index]
            hold_part = work / f"hold-{index:04d}.mp4"
            # Cut the window on the *input* (-ss before -i seeks to the nearest
            # keyframe and decodes only from there; -t stops reading after the
            # window) instead of decoding the whole segment and discarding
            # frames with trim. Segments are our own libx264 files with 2 s
            # GOPs, so the seek is frame-accurate. This saves a full decode of
            # every hold per transition — pure CPU time on a NAS.
            hold_graph = (
                f"[0:v]{timeline_frame_filter(width, height)},"
                f"settb=AVTB,setpts=PTS-STARTPTS,fps={fps}{hw_tail}[vout]"
            )
            hold_command = [
                self.settings.ffmpeg_bin, "-hide_banner", "-y", *hw_device_args,
                *(["-ss", format_ffmpeg_number(lead_in)] if lead_in > 0.0005 else []),
                "-t", format_ffmpeg_number(hold), "-i", str(segment),
                "-filter_complex", hold_graph, "-map", "[vout]", "-an",
                *encode_args_for(encoder, intermediate=True), "-r", str(fps),
                "-t", format_ffmpeg_number(hold), str(hold_part),
            ]
            slide_label = _slide_stage_label(media[index], index, len(media))
            # Timeline hold: stage must name the slide so a failure during the
            # hold (crop/effects) is instantly attributable. Progress is moved
            # *before* the ffmpeg call so polling /api/jobs sees it live.
            hold_stage = f"Hold {slide_label} — {format_ffmpeg_number(hold)}s"
            try:
                with log_file.open("a", encoding="utf-8") as _lf:
                    _lf.write(f"\n=== Hold {slide_label} — {format_ffmpeg_number(hold)}s start ===\n")
            except OSError:
                pass
            if hold > 0.0005:
                log.info("Timeline hold %s", hold_stage)
                progress(55 + 25 * index / len(media), hold_stage)
            else:
                # Zero-length hold — still advance stage so transition is visible
                log.info("Skipping zero-length hold %s", slide_label)
                progress(55 + 25 * index / len(media), f"Hold {slide_label} — skipped (0s)")
            # A zero-length hold (the transition-only preview) must not be
            # rendered or listed at all: concatenating a 0-second clip leaves
            # the join with nothing to start from.
            if hold > 0.0005:
                try:
                    run_compose(hold_command, allow_hw_fallback=True)
                except RenderError as exc:
                    raise RenderError(f"Hold {slide_label} failed — {exc}") from exc
                timeline_parts.append(hold_part)

            if index >= len(transitions):
                continue
            transition = transitions[index]
            transition_part = work / f"transition-{index:04d}.mp4"
            # Segment N has an outgoing cloned-frame handle immediately after
            # its hold. Segment N+1 starts with its incoming cloned-frame
            # handle. Fading those handles gives an additive transition without
            # stealing time from either clip's configured hold.
            # Build xfade with params/easing/reverse from the outgoing media's transition config
            xfade_fragment = self.build_transition_xfade(media[index], transition, 0.0)
            # xfade_fragment is like "xfade=transition=gl_cube(...):duration=1:offset=0:easing=...:reverse=..."
            # Both inputs are windowed at the demuxer (see the hold above): the
            # outgoing handle starts after lead_in + hold, the incoming handle
            # is the head of the next segment. xfade only ever sees the two
            # transition-length clips.
            frame_filter = timeline_frame_filter(width, height)
            transition_graph = (
                f"[0:v]{frame_filter},settb=AVTB,setpts=PTS-STARTPTS,fps={fps}[outgoing];"
                f"[1:v]{frame_filter},settb=AVTB,setpts=PTS-STARTPTS,fps={fps}[incoming];"
                f"[outgoing][incoming]{xfade_fragment},"
                f"settb=AVTB,setpts=PTS-STARTPTS,fps={fps}{hw_tail}[vout]"
            )
            transition_command = [
                self.settings.ffmpeg_bin, "-hide_banner", "-y", *hw_device_args,
                "-ss", format_ffmpeg_number(lead_in + hold), "-t", format_ffmpeg_number(transition), "-i", str(segment),
                "-t", format_ffmpeg_number(transition), "-i", str(segments[index + 1]), "-filter_complex", transition_graph,
                "-map", "[vout]", "-an", *encode_args_for(encoder, intermediate=True),
                "-r", str(fps), "-t", format_ffmpeg_number(transition), str(transition_part),
            ]
            trans_label = _transition_stage_label(media[index], media[index + 1], index, len(media), transition)
            trans_stage = f"Transition {trans_label}"
            try:
                with log_file.open("a", encoding="utf-8") as _lf:
                    _lf.write(f"\n=== Transition {trans_label} — xfade {xfade_fragment} start ===\n")
            except OSError:
                pass
            log.info("Timeline transition %s — %s", trans_label, xfade_fragment)
            progress(55 + 25 * (index + 0.5) / len(media), trans_stage)
            try:
                run_compose(transition_command, allow_hw_fallback=True)
            except RenderError as exc:
                raise RenderError(f"Transition {trans_label} failed — {exc}") from exc
            timeline_parts.append(transition_part)

        concat_list = work / "timeline.ffconcat"
        # The work directory is renderer-owned. Escape a single quote anyway
        # so a custom CONFIG_DIR cannot make a valid manifest invalid.
        concat_list.write_text(
            "ffconcat version 1.0\n" + "".join(
                f"file '{str(part).replace(chr(39), chr(92) + chr(39))}'\n"
                for part in timeline_parts
            ),
            encoding="utf-8",
        )
        timeline = work / "timeline.mp4"
        # Safety net for the -c:v copy stitch: every part must carry the same
        # codec parameters (profile, level, pixel format, extradata = SPS/PPS).
        # If a hardware encoder produced mismatched or uninspectable parts, do
        # not rely on the concat demuxer to decode streams with different SPS/PPS:
        # re-encode every part through one software encoder first, then probe
        # again. The final join remains a re-encode fallback if the parts still
        # cannot be verified as identical.
        uniform = self._parts_share_parameter_set(timeline_parts)
        if not uniform and encoder != "libx264" and not cpu_only["on"] and hw_done:
            log.warning("%s timeline parts have mismatched or unknown H.264 parameters; normalizing every part with libx264", encoder)
            progress(78, "Hardware codec parameters differ; normalizing timeline on CPU")
            cpu_only["on"] = True
            for hardware_command in hw_done:
                self._run_ffmpeg(cpu_variant(hardware_command), cancelled, log_file)
            hw_done.clear()
            uniform = self._parts_share_parameter_set(timeline_parts)
        if uniform:
            join_codec = ["-c:v", "copy"]
        else:
            log.warning("Timeline parts have mismatched or unknown H.264 parameters; re-encoding the join instead of copying")
            progress(80, "Parts differ; re-encoding the join")
            join_codec = ["-c:v", "libx264", "-preset", "medium", "-b:v", bitrate, "-maxrate", bitrate,
                          "-bufsize", f"{bitrate_value * 2:g}M", "-pix_fmt", "yuv420p", *TIMELINE_COLOUR_ARGS]
        concat_command = [
            self.settings.ffmpeg_bin, "-hide_banner", "-y", "-f", "concat", "-safe", "0",
            "-i", str(concat_list), "-map", "0:v:0", "-an", *join_codec,
            "-movflags", "+faststart", "-t", format_ffmpeg_number(total_duration), str(timeline),
        ]
        join_stage = f"Joining timeline — {len(timeline_parts)} parts, {format_ffmpeg_number(total_duration)}s"
        try:
            with log_file.open("a", encoding="utf-8") as _lf:
                _lf.write(f"\n=== {join_stage} start ===\n")
        except OSError:
            pass
        log.info(join_stage)
        progress(82, join_stage)
        try:
            self._run_ffmpeg(concat_command, cancelled, log_file)
        except RenderError as exc:
            raise RenderError(f"{join_stage} failed — {exc}") from exc

        # Audio is composed after the video timeline is complete. Selected
        # movie audio is delayed to the movie's visible hold start, while the
        # soundtrack fades down before and back up after the movie.
        audio_args: list[str] = []
        audio_map: list[str] = []
        audio_filter = ""
        original_movies = [] if fast_preview else [
            (index, item) for index, item in enumerate(media)
            if item.get("type") == "video" and item.get("audioSource") == "original"
        ]
        if soundtrack or original_movies:
            # Input 0 is the already-concatenated silent video timeline.
            audio_index = 1
            if soundtrack:
                policy = project.get("soundtrack", {}).get("policy", "Loop & trim")
                if policy == "Loop & trim":
                    audio_args += ["-stream_loop", "-1"]
                audio_args += ["-i", str(soundtrack)]
                base_index = audio_index
                audio_index += 1
            else:
                audio_args += ["-f", "lavfi", "-t", format_ffmpeg_number(total_duration), "-i", "anullsrc=r=48000:cl=stereo"]
                base_index = audio_index
                audio_index += 1

            volume = max(0, min(1, float(project.get("soundtrack", {}).get("volume", 100)) / 100)) if soundtrack else 1
            envelopes: list[str] = []
            for index, _item in original_movies:
                start_time = starts[index]
                end_time = start_time + durations[index]
                fade_in = transitions[index - 1] if index else 0.0
                fade_out = transitions[index] if index < len(transitions) else 0.0
                # Two movies back to back: the music must stay silent through
                # the transition as well. With the plain release the outgoing
                # film's envelope ramps up while the incoming one ramps down,
                # and the multiplied duck leaks ~25% music into the crossfade.
                # The release therefore waits until the next film's own audio
                # starts instead of the end of this film's hold.
                down_start = max(0.0, start_time - fade_in)
                next_is_original = (
                    index + 1 < len(media)
                    and media[index + 1].get("type") == "video"
                    and (media[index + 1].get("audioSource") or "soundtrack") == "original"
                )
                release = starts[index + 1] if next_is_original else end_time
                up_end = release + fade_out
                if fade_in > 0.0005 and fade_out > 0.0005:
                    envelopes.append(f"if(lt(t,{format_ffmpeg_number(down_start)}),1,if(lt(t,{format_ffmpeg_number(start_time)}),({format_ffmpeg_number(start_time)}-t)/{format_ffmpeg_number(fade_in)},if(lt(t,{format_ffmpeg_number(release)}),0,if(lt(t,{format_ffmpeg_number(up_end)}),(t-{format_ffmpeg_number(release)})/{format_ffmpeg_number(fade_out)},1))))")
                elif fade_in > 0.0005:
                    envelopes.append(f"if(lt(t,{format_ffmpeg_number(down_start)}),1,if(lt(t,{format_ffmpeg_number(start_time)}),({format_ffmpeg_number(start_time)}-t)/{format_ffmpeg_number(fade_in)},if(lt(t,{format_ffmpeg_number(end_time)}),0,1)))")
                elif fade_out > 0.0005:
                    envelopes.append(f"if(lt(t,{format_ffmpeg_number(start_time)}),1,if(lt(t,{format_ffmpeg_number(release)}),0,if(lt(t,{format_ffmpeg_number(up_end)}),(t-{format_ffmpeg_number(release)})/{format_ffmpeg_number(fade_out)},1)))")
                else:
                    envelopes.append(f"if(between(t,{format_ffmpeg_number(start_time)},{format_ffmpeg_number(end_time)}),0,1)")
            bed_gain = "*".join(envelopes) if envelopes else "1"
            audio_filter = f"[{base_index}:a]volume='{format_ffmpeg_number(volume)}*({bed_gain})':eval=frame[bed]"
            fade = project.get("soundtrack", {}).get("fadeOut", True)
            if soundtrack and fade:
                fade_duration, fade_tail = soundtrack_fade_window(project.get("soundtrack", {}), total_duration)
                if fade_duration > 0:
                    fade_start = max(0.0, total_duration - fade_tail - fade_duration)
                    audio_filter = audio_filter.replace(
                        "[bed]",
                        f",afade=t=out:st={format_ffmpeg_number(fade_start)}:d={format_ffmpeg_number(fade_duration)}"
                        # Hard-mute the tail so looped music cannot creep back in
                        # after the fade has reached silence.
                        + (f",volume=enable='gte(t,{format_ffmpeg_number(fade_start + fade_duration)})':volume=0" if fade_tail > 0 else "")
                        + "[bed]",
                    )
            mix_labels = ["[bed]"]
            for movie_index, item in original_movies:
                source = source_path(self.settings, item)
                # The movie's own sound follows the same IN/OUT section as the
                # picture, otherwise the sub-clip would play the wrong audio.
                window = video_windows[movie_index]
                if window:
                    audio_args += ["-ss", format_ffmpeg_number(window["start"])]
                    audio_length = window["kept"]
                else:
                    audio_length = durations[movie_index]
                audio_args += ["-i", str(source)]
                movie_audio_index = audio_index
                audio_index += 1
                start_time = starts[movie_index]
                duration = durations[movie_index]
                fade_in = transitions[movie_index - 1] if movie_index else 0.0
                fade_out = transitions[movie_index] if movie_index < len(transitions) else 0.0
                # Two movies back to back: the incoming film's sound must not
                # creep in across the handoff and the outgoing film's sound
                # must not fade early. Both run at full level right up to the
                # cut, so nothing starts (or lingers) inside the transition.
                if movie_index > 0 and media[movie_index - 1].get("type") == "video":
                    fade_in = 0.0
                if movie_index + 1 < len(media) and media[movie_index + 1].get("type") == "video":
                    fade_out = 0.0
                original_filter = f"atrim=duration={format_ffmpeg_number(audio_length)},asetpts=PTS-STARTPTS"
                if fade_in > 0.0005:
                    original_filter += f",afade=t=in:st=0:d={format_ffmpeg_number(fade_in)}"
                if fade_out > 0.0005:
                    original_filter += f",afade=t=out:st={format_ffmpeg_number(max(0, duration - fade_out))}:d={format_ffmpeg_number(min(fade_out, duration))}"
                original_filter += f",adelay={int(round(start_time * 1000))}:all=1"
                label = f"moviea{movie_index}"
                audio_filter += f";[{movie_audio_index}:a]{original_filter}[{label}]"
                mix_labels.append(f"[{label}]")
            normalize, target = normalization_settings(project.get("soundtrack", {}))
            if normalize:
                # Final pass over the whole mix (music bed + any original movie
                # audio) so the programme as a whole lands on the target and
                # nothing clips after amix. Dynamic loudnorm keeps the fades,
                # ducking envelopes and the user's volume slider intact, and
                # the 200 ms afade at the very end masks loudnorm's tail.
                audio_filter += ";" + "".join(mix_labels) + f"amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0[mixed];"
                audio_filter += f"[mixed]{loudnorm_filter(target, None)},aresample=48000[aout]"
            else:
                audio_filter += ";" + "".join(mix_labels) + f"amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0[aout]"
            audio_map = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]

        command = [self.settings.ffmpeg_bin, "-hide_banner", "-y", "-i", str(timeline), *audio_args]
        if audio_filter:
            command += ["-filter_complex", audio_filter]
        if chapters:
            # A6: chapters ride the pass that is already writing the file — `-c copy` stays a copy,
            # so flagging a chapter costs a stream copy, not a re-encode. The input index is counted
            # rather than assumed: the soundtrack and every movie with original audio are already
            # ahead of it. With no slide flagged, nothing is added and the command is what it was.
            chapter_file = work / "chapters.txt"
            chapter_file.write_text(ffmetadata(chapters), encoding="utf-8")
            command += ["-i", str(chapter_file), "-map_metadata", str(1 + audio_args.count("-i"))]
        command += ["-map", "0:v:0", *audio_map, "-c:v", "copy", "-t", format_ffmpeg_number(total_duration), "-movflags", "+faststart", str(output)]
        mux_stage = f"Finalizing MP4 — mux {format_ffmpeg_number(total_duration)}s video + {'soundtrack' if soundtrack else 'silence'}"
        try:
            with log_file.open("a", encoding="utf-8") as _lf:
                _lf.write(f"\n=== {mux_stage} start ===\n")
        except OSError:
            pass
        log.info(mux_stage)
        progress(88, mux_stage)
        try:
            run_compose(command, allow_hw_fallback=False)
        except RenderError as exc:
            raise RenderError(f"{mux_stage} failed — {exc}") from exc
        progress(98, "Finalizing MP4 — done")
        return output

    def detect_beats(self, source: Path) -> list[float]:
        """Onset (beat) times of a music file, in seconds — the beat-sync data.

        Energy-based detection with no extra dependencies: the file is decoded
        to mono 8 kHz PCM, short-time energy jumps in the log domain that beat
        an adaptive threshold become onsets, thinned to at least 0.22 s apart.
        Returns [] for a file with no (audible) audio; raises RenderError when
        FFmpeg cannot decode the file at all.
        """
        try:
            beats = _detect_beats_pcm(self.settings.ffmpeg_bin, source)
        except (OSError, RuntimeError) as exc:
            raise RenderError(f"Beat analysis of '{source.name}' failed — {exc}") from exc
        return beats

    def waveform(self, source: Path, buckets: int = 800, start: float = 0.0, length: float = 0.0) -> dict[str, Any]:
        """Peak envelope, RMS band and analysed span of an audio/video file (see
        :func:`_waveform_peaks_pcm`). The karaoke editor draws this under its timing
        strip so a consonant you can hear is a line you can aim at, and the two
        series together are what make a spoken word look different from a click."""
        try:
            peaks, rms, duration = _waveform_peaks_pcm(self.settings.ffmpeg_bin, source, buckets, start, length)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            raise RenderError(f"Waveform analysis of '{source.name}' failed — {exc}") from exc
        return {
            "peaks": peaks,
            "rms": rms,
            # The contract the lane is drawn against: both series are already divided
            # by this file's loudest bucket, so the editor's 0 dB means "as loud as
            # the loudest thing in *this* movie" and its reference is 1.0 — not
            # full scale, which is what made a quiet voice look like a flat line.
            "reference": 1.0 if peaks else 0.0,
            "duration": round(duration, 3),
            "start": round(max(0.0, start), 3),
        }

    def measure_loudness(self, source: Path, target: float, edit_filter: str = "", cancelled: threading.Event | None = None, log_file: Path | None = None) -> dict[str, float] | None:
        """First loudnorm pass: integrated loudness / true peak / LRA of a file.

        Returns None when FFmpeg cannot measure (unreadable file, silence), in
        which case callers fall back to dynamic normalisation.
        """
        graph = f"{edit_filter}loudnorm=I={format_ffmpeg_number(target)}:TP=-1.5:LRA=11:print_format=json"
        command = [self.settings.ffmpeg_bin, "-hide_banner", "-nostats", "-i", str(source), "-vn", "-af", graph, "-f", "null", "-"]
        if log_file is not None:
            with log_file.open("a", encoding="utf-8") as logs:
                logs.write("\n$ " + " ".join(command) + "\n")
        try:
            process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            while process.poll() is None:
                if cancelled is not None and cancelled.wait(.2):
                    process.terminate()
                    try: process.wait(5)
                    except subprocess.TimeoutExpired: process.kill()
                    raise RenderError("Render cancelled by user")
            stderr_text = process.stderr.read() if process.stderr else ""
        except OSError as exc:
            log.warning("Loudness measurement failed for %s: %s", source.name, exc)
            return None
        if process.returncode:
            log.warning("Loudness measurement of %s exited with %s", source.name, process.returncode)
            return None
        return parse_loudnorm_stats(stderr_text)

    def _stream_signature(self, path: Path) -> tuple | None:
        """(codec, profile, level, pix_fmt, size, SPS/PPS) for one video part."""
        try:
            result = subprocess.run(
                [self.settings.ffprobe_bin, "-v", "error", "-select_streams", "v:0", "-show_data", "-show_entries",
                 "stream=" + ",".join(SIGNATURE_FIELDS) + ",extradata", "-of", "json", str(path)],
                capture_output=True, text=True, timeout=30,
            )
            if result.returncode:
                raise RuntimeError((result.stderr or "ffprobe failed").strip())
            stream = (json.loads(result.stdout or "{}").get("streams") or [{}])[0]
        except Exception as exc:
            log.warning("Could not probe %s for its parameter set: %s", path.name, exc)
            return None
        # ffprobe only includes the actual codec extradata with -show_data.
        # Since H.264-in-MP4 stores SPS/PPS there, an omitted/empty value means
        # we cannot certify that stream-copy joining is safe.
        if not stream.get("codec_name") or not stream.get("extradata"):
            return None
        return tuple(stream.get(key) for key in SIGNATURE_FIELDS) + (stream.get("extradata"),)

    def _parts_share_parameter_set(self, parts: list[Path]) -> bool:
        """True only when every part is verified to share one H.264 parameter set.

        A missing probe or absent extradata is *unknown*, not a match. Hardware
        output that cannot be verified is normalized through libx264 before any
        copy stitch; pinned options alone are not proof that SPS/PPS match.
        """
        if not parts:
            return True
        signatures = [self._stream_signature(part) for part in parts]
        if any(signature is None for signature in signatures):
            return False
        first = signatures[0]
        if all(signature == first for signature in signatures[1:]):
            return True
        # Say which part and which parameter: this decision is invisible in the output
        # (a stitch that copies looks exactly like one that re-encodes, only wrong),
        # and it is the difference between a normal render and a slow one.
        for part, signature in zip(parts[1:], signatures[1:]):
            if signature == first:
                continue
            fields = [name for name, want, got in zip(SIGNATURE_FIELDS, first, signature) if want != got]
            log.warning("Timeline part %s cannot be copy-joined with %s: %s differ (%s vs %s)",
                        part.name, parts[0].name, ", ".join(fields) or "extradata",
                        " ".join(str(value) for value in first[:-1]),
                        " ".join(str(value) for value in signature[:-1]))
        return False

    def _probe_duration(self, path: Path) -> float:
        result=subprocess.run([self.settings.ffprobe_bin,"-v","error","-show_entries","format=duration","-of","json",str(path)],capture_output=True,text=True,timeout=30)
        if result.returncode: raise RenderError(f"Could not probe duration of {path.name}: {result.stderr}")
        return float(json.loads(result.stdout)["format"]["duration"])

    def _make_soundtrack(self, project: dict[str,Any], work: Path, cancelled: threading.Event, log_file: Path) -> Path | None:
        tracks=project.get("soundtrack",{}).get("tracks",[])
        if not tracks: return None
        sources=[]
        for idx, track in enumerate(tracks):
            try:
                source=source_path(self.settings, track)
            except UnsafePath as exc:
                raise RenderError(f"Soundtrack track {idx+1}/{len(tracks)} '{_short_label(str(track.get('name') or 'track'))}' — invalid path ({exc}) — {_ui_path(track)}") from exc
            if not source.exists():
                raise RenderError(f"Soundtrack track {idx+1}/{len(tracks)} '{_short_label(str(track.get('name') or str(source)))}' is missing — {_ui_path(track) or source}")
            sources.append(source)
            log.info("Soundtrack track %d/%d: %s — %s", idx+1, len(tracks), _short_label(str(track.get('name') or source.name)), source)
        output=work/"soundtrack.m4a"
        inputs=[]
        for source in sources: inputs += ["-i",str(source)]
        normalize, target = normalization_settings(project.get("soundtrack", {}))
        per_track: list[str] = []
        for i in range(len(sources)):
            edit = track_edit_filter(tracks[i])
            if normalize:
                # First pass measures the *kept* region (after cut/crop, before
                # the user's fades so ramps do not skew the reading), second
                # pass applies a linear gain so every song matches `target`.
                try:
                    stats = self.measure_loudness(sources[i], target, edit_filter=track_edit_filter({**tracks[i], "fadeIn": 0, "fadeOut": 0}), cancelled=cancelled, log_file=log_file)
                except RenderError as exc:
                    raise RenderError(f"Soundtrack track {i+1}/{len(sources)} '{_short_label(str(tracks[i].get('name') or sources[i].name))}' loudness probe failed — {exc}") from exc
                edit += loudnorm_filter(target, stats) + ","
            per_track.append(f"[{i}:a]{edit}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
        normalized=";".join(per_track)
        concat="".join(f"[a{i}]" for i in range(len(sources)))+f"concat=n={len(sources)}:v=0:a=1[aout]"
        command=[self.settings.ffmpeg_bin,"-hide_banner","-y",*inputs,"-filter_complex",normalized+";"+concat,"-map","[aout]","-vn","-c:a","aac","-b:a","192k",str(output)]
        # Fault-finding: log which tracks are stitched before the ffmpeg call
        try:
            with log_file.open("a", encoding="utf-8") as _lf:
                _lf.write(f"\n=== Soundtrack: {len(sources)} tracks concat start ===\n")
                for _i, _s in enumerate(sources):
                    _lf.write(f"# track {_i+1}: {_short_label(str(tracks[_i].get('name') or _s.name))} — {_s}\n")
        except OSError:
            pass
        log.info("Soundtrack concat %d tracks → %s", len(sources), output)
        try:
            self._run_ffmpeg(command,cancelled,log_file)
        except RenderError as exc:
            # Include which tracks were involved so the user can bisect
            names = ", ".join(_short_label(str(t.get('name') or s.name)) for t, s in zip(tracks, sources))
            raise RenderError(f"Soundtrack concat ({names}) failed — {exc}") from exc
        return output
