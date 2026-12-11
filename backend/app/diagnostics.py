"""One snapshot that answers "the render finished, but the picture is wrong".

Every fact in here used to require a shell on the NAS, which is why reports arrive as
adjectives: *scrambled*, *missing*, *still*. What actually decides such a report is
five mechanical questions, and all five can be answered from inside the container:

* which build is running (`revision`) — a stale image and an old cache look identical
  from the browser, and `:latest` is retagged per merge, so the SHA is the only tell;
* which FFmpeg and which encoders it verified (`capabilities`) — a GPU part and a CPU
  part must not meet in one `-c:v copy` stitch, and a build without `ass` degrades
  karaoke to plain fades;
* whether a caption can find its font files (`fonts`);
* whether the volumes a render writes to have room (`disk`) — a full volume is exactly
  a truncated MP4 with a valid-looking header, and the caches used to believe it;
* and, for one named file, what FFmpeg says its streams are and whether it decodes to
  the end (`file`) — colour description included, because a photo tagged `yuvj420p`
  and a movie tagged `yuv420p` in one timeline is the "wrong colours everywhere"
  report, and `docs/timeline-colour-normalisation.md` says what the answer should be.

The caches are reported too: `caches` counts the generated files per directory, their
bytes, and any `.part` left behind by an interrupted transcode — the fingerprint of a
render that was killed, which is the story behind a torn file that kept being served.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path, PurePosixPath
from typing import Any

from .config import Settings
from .media import UnsafePath, safe_path, source_path
from .media_probe import describe, stream_lines, whole_video

# Directories holding files the browser plays, which no request re-examines. `label`
# is what a report should call them, `sweep` is what an interrupted write leaves.
CACHES = (
    ("video-previews", "movie proxies"),
    ("filmstrips", "filmstrip sprites"),
    ("transition-previews", "transition gallery"),
    ("text-effect-previews", "text-effect gallery"),
)


def _disk(path: Path) -> dict[str, Any]:
    try:
        usage = shutil.disk_usage(path)
        return {"bytes": usage.total, "free": usage.free}
    except OSError:
        return {"bytes": None, "free": None}


def cache_report(settings: Settings) -> dict[str, Any]:
    """What each generated-file cache holds right now, and whether it looks interrupted."""
    out: dict[str, Any] = {}
    for folder, label in CACHES:
        root = settings.config_dir / folder
        entry: dict[str, Any] = {"label": label, "exists": root.is_dir(), "files": 0, "bytes": 0, "partial": 0}
        if entry["exists"]:
            for item in root.rglob("*"):
                if not item.is_file():
                    continue
                if item.suffix == ".part":
                    entry["partial"] += 1
                    continue
                entry["files"] += 1
                try:
                    entry["bytes"] += item.stat().st_size
                except OSError:
                    pass
        out[folder] = entry
    return out


def file_report(settings: Settings, path: Path) -> dict[str, Any]:
    """FFmpeg's own answer about one file: streams, colour description, completeness."""
    lines = stream_lines(settings.ffmpeg_bin, path)
    report: dict[str, Any] = {"path": str(path), "readable": bool(lines)}
    if not lines:
        report["video"] = report["audio"] = None
        report["complete"] = False
        return report
    report.update(describe(lines))
    report["complete"] = whole_video(settings, path) if path.suffix.lower() in {".mp4", ".m4v", ".mov"} else None
    return report


def diagnose(settings: Settings, renderer: Any, fonts: dict[str, Any], root: str = "", path: str = "") -> dict[str, Any]:
    """The payload for `GET /api/diagnose`. `root`/`path` optionally probe one file.

    A requested file is resolved through the same `safe_path` the media endpoints use,
    so this can describe `/videos/holiday.mp4` or `/output/movie.mp4` and nothing
    outside the mounts — it is a diagnostic, not a file reader.
    """
    roots = dict(settings.media_roots)
    roots["config"] = settings.config_dir
    snapshot: dict[str, Any] = {
        "revision": settings.revision[:12] or "untracked",
        "version": app_version(settings),
        "capabilities": renderer.capabilities(),
        "fonts": fonts,
        "disk": {"output": _disk(settings.output_dir), "config": _disk(settings.config_dir)},
        "caches": cache_report(settings),
    }
    if root or path:
        if root not in roots:
            snapshot["file"] = {"error": f"unknown root {root!r}; expected one of {', '.join(sorted(roots))}"}
        else:
            try:
                target = safe_path(roots[root], path)
            except Exception as exc:  # noqa: BLE001 - a traversal attempt is an answer, not a crash
                snapshot["file"] = {"error": f"could not resolve {path!r}: {exc}"}
            else:
                snapshot["file"] = file_report(settings, target) if target.is_file() else {"error": "no such file", "path": str(target)}
    return snapshot


# ---------------------------------------------------------------------------
# The open project: does every file it names still exist, and if not, where is it?
# ---------------------------------------------------------------------------

# FotoMagico's relink rule, and the reason it works: a volume that was unmounted and
# remounted somewhere else has not *changed* its files, so the name plus the byte count
# plus the modification time identify the file even when the path is wrong. Two seconds
# of slack on the timestamp, because a copy that rewrites mtime by a heartbeat is still
# the same photo, and a photo re-encoded an hour ago is not.
MTIME_SLACK = 2.0
# One library walk shared by every missing reference: a NAS mount with 80,000 files is
# not walked once per missing photo, and a pre-flight that takes a minute is not a
# pre-flight. When the budget runs out the report says so instead of lying.
WALK_BUDGET = 25_000


def _remembers(ref: dict[str, Any]) -> tuple[float | None, float | None]:
    """What the project still knows about the file it cannot find: its bytes and its time.

    The library listing carries both, and an item added from now on keeps them, which is what
    makes FotoMagico's rule possible: a remounted volume has not altered its files, so name plus
    size plus mtime identifies the file even when the path is wrong. A project saved before the
    pair existed simply has less to go on, and the candidates come back ordered by name alone.
    """
    size = ref.get("bytes", ref.get("size"))
    when = ref.get("modified", ref.get("mtime"))
    try:
        size = float(size) if size is not None else None
    except (TypeError, ValueError):
        size = None
    try:
        when = float(when) if when is not None else None
    except (TypeError, ValueError):
        when = None
    return size, when


def project_references(project: dict[str, Any]) -> list[dict[str, Any]]:
    """Every file the project names, in the order the render reaches for them.

    Three shapes hold a path: a photo or movie item (`path`, sometimes plus `name`), a collage
    (its photos and its background picture), and the soundtrack's tracks. A text frame names
    nothing and is skipped — a pre-flight that reports on the wrong thing teaches the person to
    ignore it.
    """
    from .collage import normalize_collage  # here: this module otherwise imports no render layer

    refs: list[dict[str, Any]] = []

    def add(slide: int | None, item: str, photo: str | None, kind: str, source: dict[str, Any]) -> None:
        path = str(source.get("path") or "").replace("\\", "/")
        if not path:
            return
        size, when = _remembers(source)
        refs.append({"slide": slide, "item": item, "photo": photo, "kind": kind, "path": path,
                     "name": str(source.get("name") or ""), "bytes": size, "modified": when})

    for slide, item in enumerate(project.get("media") or [], start=1):
        if not isinstance(item, dict):
            continue
        label = str(item.get("name") or f"slide {slide}")
        collage = normalize_collage(item) if (item.get("collage") or item.get("type") == "collage") else None
        if collage is not None:
            # which photos are in the show is the normaliser's answer, because that is what the
            # renderer opens; what the project *remembers* about one is not in its output, so the
            # byte count and the time are read back off the spec the person actually authored
            raw = item.get("collage") if isinstance(item.get("collage"), dict) else item
            remembered = {str(sp.get("path") or "").replace("\\", "/"): sp for sp in raw.get("photos") or []
                          if isinstance(sp, dict)}
            for photo in collage["photos"]:
                path = str(photo.get("path") or "")
                merged = {**remembered.get(path.replace("\\", "/"), {}), "path": path, "name": photo.get("name") or ""}
                add(slide, label, str(photo.get("name") or path or ""), "collage photo", merged)
            background = str(collage.get("backgroundImage") or "")
            if background:
                add(slide, label, "background", "background picture", {"path": background, "name": ""})
            framed = str(item.get("frameBackgroundImage") or "")
            if framed and framed != background:
                add(slide, label, "frame background", "background picture", {"path": framed, "name": ""})
            continue
        if item.get("type") == "title":
            # a text frame with a picture behind it is a render dependency too — renderer.py opens
            # `frameBackgroundImage` exactly like any other file
            framed = str(item.get("frameBackgroundImage") or "")
            if framed:
                add(slide, label, "background", "background picture", {"path": framed, "name": ""})
            continue
        add(slide, label, None, "movie" if item.get("type") == "video" else "photo", item)
    for track in (project.get("soundtrack") or {}).get("tracks") or []:
        if isinstance(track, dict):
            add(None, "Soundtrack", None, "music", track)
    return refs


def _walk_names(settings: Settings, wanted: set[str], budget: int) -> tuple[dict[str, list[tuple[str, Any]]], bool, int]:
    """Every file below a mount whose name is one of `wanted`, one directory read at a time.

    Answers `{lowercased name: [("/mount/folder/file.jpg", stat)]}`, whether the budget ran out, and
    how many directory entries were read — the last one is what the popup says it looked at, so a
    person can tell a five-folder search from a five-thousand-file one.
    The paths come back in the project's own form — mount prefix included — because that is what a
    relink writes, and the stat travels with them because the match is name *plus* size *plus* time:
    re-statting a hundred candidates on a spinning NAS share is the slowest way to ask the question.
    """
    found: dict[str, list[tuple[str, Any]]] = {name: [] for name in wanted}
    queue: list[tuple[Path, str]] = [(root, key) for key, root in settings.media_roots.items()]
    seen = 0
    while queue:
        folder, mount = queue.pop(0)
        try:
            children = list(os.scandir(folder))
        except OSError:
            continue  # unreadable, unmounted or vanished mid-walk — `mounts` says which
        for child in children:
            seen += 1
            if seen >= budget:
                return found, True, seen
            if child.name.startswith("."):
                continue
            try:
                if child.is_dir(follow_symlinks=False):
                    rel = Path(child.path).relative_to(folder).as_posix()
                    queue.append((Path(child.path), f"{mount}/{rel}"))
                elif child.name.lower() in found:
                    rel = Path(child.path).relative_to(folder).as_posix()
                    found[child.name.lower()].append((f"/{mount}/{rel}", child.stat()))
            except OSError:
                continue  # a dangling symlink or an ACL hole is not an answer
    return found, False, seen


def _shared_tail(wanted: str, found: str) -> int:
    """How many folder names the two paths share, counting back from the file.

    The usual accident is the same folder tree reached from somewhere else — a volume
    remounted one level deeper, an archive prefix — and the tail says so.
    """
    a = [p for p in wanted.split("/") if p][:-1]
    b = [p for p in found.split("/") if p][:-1]
    shared = 0
    for x, y in zip(reversed(a), reversed(b)):
        if x.lower() != y.lower():
            break
        shared += 1
    return shared


def _candidates_for(ref: dict[str, Any], hits: list[tuple[str, Any]], roots: dict[str, str]) -> list[dict[str, Any]]:
    """The files that carry the missing name, best guess first.

    `same` answers "is this the file": the byte count matches and the timestamp matches, which is
    FotoMagico's rule and the only evidence a person can act on without opening anything. When the
    project remembered neither — everything saved before this — nothing can be promised, so every
    candidate says `same: false` and the popup shows the dates instead of asserting them.
    """
    name = PurePosixPath(ref["path"]).name or ref["name"]
    known = ref.get("bytes") is not None or ref.get("modified") is not None
    out = []
    for ui_path, stat in hits:
        if stat.st_size == 0:
            continue  # an empty file is not somewhere the missing one went
        mount = ui_path.split("/")[1] if ui_path.count("/") > 1 else ""
        size_ok = ref.get("bytes") is not None and int(stat.st_size) == int(ref["bytes"])
        time_ok = ref.get("modified") is not None and abs(float(stat.st_mtime) - float(ref["modified"])) <= MTIME_SLACK
        out.append({
            "path": ui_path,
            "root": mount,
            "name": PurePosixPath(ui_path).name,
            "size": int(stat.st_size),
            "modified": float(stat.st_mtime),
            "same": bool(size_ok and time_ok) if known else False,
            "score": (2 if size_ok else 0) + (2 if time_ok else 0) + min(_shared_tail(ref["path"], ui_path), 2),
        })
    out.sort(key=lambda c: (-c["score"], -int(c["same"]), c["path"]))
    for c in out:
        c.pop("score")
    return out[:8]


def media_report(settings: Settings, project: dict[str, Any], budget: int = WALK_BUDGET) -> dict[str, Any]:
    """The payload for `/api/media/check`: this project's own pre-flight.

    Everything the renderer will reach for, resolved now instead of minutes after the person
    presses Render. Only the broken references are searched for, so a healthy project costs a
    handful of `stat` calls and never walks a volume at all.
    """
    root_paths = {key: str(root) for key, root in settings.media_roots.items()}
    entries: list[dict[str, Any]] = []
    broken: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for ref in project_references(project):
        entry: dict[str, Any] = {"slide": ref["slide"], "item": ref["item"], "photo": ref["photo"],
                                 "kind": ref["kind"], "path": ref["path"], "ok": True, "reason": "",
                                 "candidates": []}
        entries.append(entry)
        try:
            target = source_path(settings, {"path": ref["path"], "name": ref["name"]})
        except UnsafePath as exc:
            entry["ok"], entry["reason"] = False, str(exc)
        except OSError as exc:
            entry["ok"], entry["reason"] = False, f"could not be opened: {exc}"
        else:
            try:
                if not target.is_file():
                    entry["ok"], entry["reason"] = False, "no file at this path"
                elif target.stat().st_size == 0:
                    # an empty file renders as a black frame, which is worse than an error: it is
                    # the half-hydrated NAS file, and the person needs to know before the MP4
                    entry["ok"], entry["reason"] = False, "the file is empty (0 bytes)"
                else:
                    entry["size"] = target.stat().st_size
            except OSError as exc:
                entry["ok"], entry["reason"] = False, f"could not be read: {exc}"
        if not entry["ok"]:
            broken.append((ref, entry))
    truncated = False
    searched = 0
    if broken:
        wanted = {PurePosixPath(ref["path"]).name.lower() or str(ref["name"]).lower() for ref, _ in broken}
        wanted.discard("")
        hits, truncated, searched = _walk_names(settings, wanted, budget)
        for ref, entry in broken:
            name = PurePosixPath(ref["path"]).name.lower() or str(ref["name"]).lower()
            entry["candidates"] = _candidates_for(ref, hits.get(name, []), root_paths)
    return {
        "checked": len(entries),
        "missing": len(broken),
        "recoverable": sum(1 for _, entry in broken if entry["candidates"]),
        "entries": entries,
        "mounts": {key: {"path": value, "mounted": Path(value).is_dir()} for key, value in root_paths.items()},
        "searched": searched,
        "truncated": truncated,
    }


def app_version(settings: Settings) -> str:
    """The app's own version string, read lazily so this module imports no web layer."""
    try:
        from .main import app  # imported here: main owns the FastAPI instance

        return str(app.version)
    except Exception:  # noqa: BLE001 - diagnostics must never fail because of the web layer
        return "unknown"
