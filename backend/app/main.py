"""Slideshow API and production single-page application server."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

import mimetypes

from .config import settings
from .collage import normalize_collage
from .database import Database
from .media import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, UnsafePath, browse, create_media_folder, delete_media_entry, mounted_path, safe_path, source_path
from .project_files import ProjectFileExistsError, ReadOnlyMountError, project_file_info, write_project_file
from .renderer import OutputExistsError, Renderer
from .transition_previews import PreviewUnavailable, TransitionPreviewCache, slugify
from .text_effect_previews import TextEffectPreviewCache
from .diagnostics import diagnose, media_report
from .font_registry import fonts_status
from .job_recovery import recover_jobs
from .uploads import UploadRejected, store_upload, uploads_status
from .filmstrips import FilmstripUnavailable, build_filmstrip
from .video_preview import PreviewUnavailable as VideoPreviewUnavailable, build_video_preview

logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)

db = Database(settings.database_path)
renderer = Renderer(db, settings)
transition_previews = TransitionPreviewCache(settings, renderer)
text_effect_previews = TextEffectPreviewCache(settings, renderer)


class ProjectPayload(BaseModel):
    """Flexible envelope; payload_json guarantees lossless future settings."""
    model_config = ConfigDict(extra="allow")
    schemaVersion: int = 1
    project: dict[str, Any]
    media: list[dict[str, Any]] = Field(default_factory=list)
    textDefaults: dict[str, Any] = Field(default_factory=dict)
    soundtrack: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    timeline: dict[str, Any] = Field(default_factory=dict)
    # Project-wide editor defaults: ``slideSeconds`` (hold of every new photo /
    # text frame) and ``transitionSeconds`` (length of every new transition).
    defaults: dict[str, Any] = Field(default_factory=dict)


class JobRequest(BaseModel):
    kind: Literal["preview", "render"] = "render"
    overwrite: bool = False
    # Preview only: restrict the proxy to these media ids (storyline order is
    # kept). Empty/None means the whole project, as before.
    mediaIds: list[int | str] | None = None
    # ``standard`` keeps every selected hold and the soundtrack. ``fast`` keeps
    # text-bearing holds plus transition handles, and omits audio; the latter
    # is deliberately an explicit choice because it is a diagnostic preview,
    # not a final-programme render.
    previewMode: Literal["standard", "fast"] = "standard"


class TransitionPreviewRequest(BaseModel):
    outgoing: dict[str, Any]
    incoming: dict[str, Any]
    transition: str = "Fade"
    duration: float = Field(default=1.0, ge=0.1, le=10)
    textDefaults: dict[str, Any] = Field(default_factory=dict)
    transitionParams: dict[str, Any] | None = None
    transitionEasing: str | None = None
    transitionReverse: int | None = None


class MediaFolderPayload(BaseModel):
    """A folder to create below the writable uploads volume."""
    root: Literal["uploads"] = "uploads"
    path: str = ""
    name: str


def validate_mount_references(payload: dict[str, Any]) -> None:
    try:
        mounted_path(settings, str(payload.get("output", {}).get("path", "/output")))
    except UnsafePath as exc:
        raise HTTPException(422, f"Invalid output path: {exc}") from exc
    for item in payload.get("media", []):
        if item.get("type") in ("title", "collage"):
            # A collage (photo slide with a photo set) validates its photos
            # here so a missing file fails the request, not minutes later
            # during the render.
            collage = normalize_collage(item)
            if collage is not None:
                for photo in collage["photos"]:
                    try:
                        src = source_path(settings, photo)
                        if not src.is_file():
                            raise HTTPException(422, f"Collage photo is missing: {photo.get('name') or photo['path']}")
                    except UnsafePath as exc:
                        raise HTTPException(422, f"Invalid collage photo path for {photo.get('name','photo')}: {exc}") from exc
                bg = str(collage.get("backgroundImage") or "")
                if bg:
                    try:
                        src = source_path(settings, {"path": bg, "name": ""})
                        if not src.is_file():
                            raise HTTPException(422, f"Collage background picture is missing: {bg}")
                    except UnsafePath as exc:
                        # Not "the shape is wrong": name the mounts and the fix, because
                        # a missing prefix is invisible in the editor (the preview strips
                        # it, the endpoint does not) and the old wording blamed the path.
                        mounts = ", ".join(f"/{key}" for key in settings.media_roots)
                        raise HTTPException(
                            422,
                            f"Collage background “{bg}” is not a picture in this library — it must "
                            f"be a file under {mounts}. Open the slide's background picker and "
                            f"choose the picture again.",
                        ) from exc
            continue
        try:
            source_path(settings, item)
        except UnsafePath as exc:
            raise HTTPException(422, f"Invalid media path for {item.get('name','item')}: {exc}") from exc
    for track in payload.get("soundtrack", {}).get("tracks", []):
        try:
            source_path(settings, track)
        except UnsafePath as exc:
            raise HTTPException(422, f"Invalid soundtrack path for {track.get('name','track')}: {exc}") from exc


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    settings.work_dir.mkdir(parents=True, exist_ok=True)
    settings.preview_dir.mkdir(parents=True, exist_ok=True)
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    db.initialize()
    log.info("Database ready at %s", settings.database_path)
    # A row the instance before this one left in a non-terminal status can never
    # settle: its cancel event lived in memory and died with the process, so the
    # queue polls a frozen progress bar and POST /api/jobs/<id>/cancel answers 409
    # "Job is not running". Clear those rows, and stop any FFmpeg the old instance
    # left encoding into the work directory, before the first status poll arrives.
    recover_jobs(db, settings, log=log)
    # Fill the ffmpeg/Quick Sync capability caches in the background so
    # /api/health answers instantly and never spawns a probe itself.
    renderer.warm_capabilities()
    yield
    renderer.pool.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title="Slideshow", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["*"], allow_headers=["*"])


@app.get("/api/ping")
async def ping() -> dict[str, str]:
    """Liveness probe for Docker/Portainer health checks.

    Deliberately dependency-free — no subprocess, no database, no locks — and
    async so it runs directly on the event loop: even while a render
    saturates the CPUs this answers in milliseconds. The richer /api/health
    report is meant for the UI, not for probes.
    """
    return {"status": "ok", "version": app.version}


@app.get("/api/health")
def health() -> dict[str, Any]:
    capabilities = renderer.capabilities()
    return {"status": "ok", "database": str(settings.database_path), "capabilities": capabilities,
            "uploads": uploads_status(settings), "version": app.version,
            # `revision` tells a user which commit they are actually running —
            # "untracked" means a build without CI's stamp, not an old image.
            # `fonts` is the one glance that says whether a caption can find its
            # face at all, which is what a missing-text report turns on.
            "revision": settings.revision[:12] or "untracked", "fonts": fonts_status(settings.fonts_dir)}


@app.get("/api/diagnose")
def diagnose_route(root: str = "", path: str = "") -> dict[str, Any]:
    """One answer for "the render is fine but the picture is wrong" — see app/diagnostics.py.

    `root`/`path` optionally describe one specific file, e.g. `?root=output&path=movie.mp4`
    for what the render produced or `?root=videos&path=holiday.mp4` for what went into it:
    FFmpeg's own reading of its streams, its colour description, and whether it decodes to
    the end. Everything else is the environment the answer depends on — which build, which
    encoder it verified, whether the fonts and free space are there, and how many generated
    files are sitting in the caches.
    """
    return diagnose(settings, renderer, fonts_status(settings.fonts_dir), root=root, path=path)


@app.get("/api/projects")
def list_projects() -> list[dict[str, Any]]:
    return db.list_projects()


@app.post("/api/projects", status_code=201)
def create_project(payload: ProjectPayload) -> dict[str, Any]:
    value = payload.model_dump(mode="json")
    validate_mount_references(value)
    return db.save_project(value)


@app.get("/api/projects/{project_id}")
def get_project(project_id: int) -> dict[str, Any]:
    project = db.get_project(project_id)
    if not project: raise HTTPException(404, "Project not found")
    return project


@app.put("/api/projects/{project_id}")
def update_project(project_id: int, payload: ProjectPayload) -> dict[str, Any]:
    value = payload.model_dump(mode="json")
    validate_mount_references(value)
    try: return db.save_project(value, project_id)
    except KeyError as exc: raise HTTPException(404, str(exc)) from exc


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: int) -> dict[str, bool]:
    if not db.delete_project(project_id): raise HTTPException(404, "Project not found")
    return {"deleted": True}


@app.delete("/api/projects")
def delete_all_projects() -> dict[str, bool]:
    """Delete all projects from the database."""
    def _wipe() -> None:
        with db.connect(write=True) as conn:
            conn.execute("DELETE FROM projects")
    db._run_with_busy_retry(_wipe)
    return {"deleted": True}


class ProjectFileSave(BaseModel):
    """Where to put a project file, and the snapshot to put in it."""
    root: Literal["photos", "videos", "music", "output"] = "output"
    folder: str = ""
    filename: str = ""
    overwrite: bool = False
    project: ProjectPayload


@app.get("/api/project-files")
def read_project_file(root: str = Query(pattern="^(photos|videos|music|output)$"), path: str = "") -> dict[str, Any]:
    """Read one saved project file.

    Any mount may be *read* — a project kept next to the photos opens fine —
    and the snapshot comes back exactly as it was written, so the editor can
    hand it to the same code path that loads a SQLite row.
    """
    try: return project_file_info(settings, root, path)
    except UnsafePath as exc: raise HTTPException(400, f"Invalid project path: {exc}") from exc
    except FileNotFoundError as exc: raise HTTPException(404, f"Project file not found: {exc}") from exc
    except PermissionError as exc: raise HTTPException(403, str(exc)) from exc
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc


@app.post("/api/project-files", status_code=201)
def save_project_file(payload: ProjectFileSave) -> dict[str, Any]:
    """Save the project as a file on a writable mount (`/output`).

    The database row is written by the caller (`PUT/POST /api/projects`) — a
    project file is an extra portable copy, not a replacement for SQLite. The
    write is atomic, the filename cannot escape its folder, and an existing file
    is only replaced when `overwrite` is set (otherwise 409 `project_exists`,
    the same shape the render uses for an existing MP4).
    """
    snapshot = payload.project.model_dump(mode="json")
    validate_mount_references(snapshot)
    try:
        return write_project_file(settings, payload.root, payload.folder, payload.filename, snapshot, payload.overwrite)
    except UnsafePath as exc: raise HTTPException(400, f"Invalid destination: {exc}") from exc
    except ReadOnlyMountError as exc: raise HTTPException(403, str(exc)) from exc
    except ProjectFileExistsError as exc:
        raise HTTPException(409, detail={"code": "project_exists", "path": exc.ui_path}) from exc
    except FileNotFoundError as exc: raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc: raise HTTPException(403, str(exc)) from exc
    except OSError as exc: raise HTTPException(500, f"Could not write the project file: {exc}") from exc
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc


@app.post("/api/cleanup")
def cleanup_temporary_files() -> dict[str, Any]:
    """Clear all temporary files (work dir, preview dir) and jobs."""
    import shutil
    deleted_files = 0
    deleted_dirs = 0

    # Stop every active renderer before removing its per-job work directory.
    # This is especially important when "New project" invokes cleanup while a
    # preview or final render is still running.
    for job_id in tuple(renderer.cancel_events):
        renderer.cancel(job_id)

    # Delete work directory contents
    if settings.work_dir.exists():
        for item in settings.work_dir.iterdir():
            try:
                if item.is_dir():
                    shutil.rmtree(item)
                    deleted_dirs += 1
                else:
                    item.unlink()
                    deleted_files += 1
            except Exception as e:
                log.warning(f"Could not delete {item}: {e}")
    
    # Delete preview directory contents
    if settings.preview_dir.exists():
        for item in settings.preview_dir.iterdir():
            try:
                if item.is_dir():
                    shutil.rmtree(item)
                    deleted_dirs += 1
                else:
                    item.unlink()
                    deleted_files += 1
            except Exception as e:
                log.warning(f"Could not delete {item}: {e}")
    
    # Delete all jobs from database
    def _wipe_jobs() -> None:
        with db.connect(write=True) as conn:
            conn.execute("DELETE FROM render_jobs")
    db._run_with_busy_retry(_wipe_jobs)

    return {
        "deleted_files": deleted_files,
        "deleted_dirs": deleted_dirs,
        "work_dir": str(settings.work_dir),
        "preview_dir": str(settings.preview_dir),
    }


@app.post("/api/output/clear")
@app.delete("/api/output")
def clear_output_directory(path: str = Query(default="/output")) -> dict[str, Any]:
    """Delete all contents inside the output directory (or a subfolder inside /output)."""
    import shutil
    try:
        target = mounted_path(settings, path)
    except UnsafePath as exc:
        raise HTTPException(400, f"Invalid output path: {exc}") from exc

    try:
        resolved_target = target.resolve()
        resolved_output = settings.output_dir.resolve()
        if resolved_target != resolved_output and resolved_output not in resolved_target.parents:
            raise HTTPException(403, "Target path is outside the output directory")
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc

    if not target.exists():
        return {"deleted_files": 0, "deleted_dirs": 0, "path": str(target)}

    deleted_files = 0
    deleted_dirs = 0

    if target.is_dir():
        for item in list(target.iterdir()):
            try:
                if item.is_dir():
                    shutil.rmtree(item)
                    deleted_dirs += 1
                else:
                    item.unlink()
                    deleted_files += 1
            except Exception as e:
                log.warning(f"Could not delete {item}: {e}")
    elif target.is_file():
        try:
            target.unlink()
            deleted_files += 1
        except Exception as e:
            log.warning(f"Could not delete {target}: {e}")

    return {
        "deleted_files": deleted_files,
        "deleted_dirs": deleted_dirs,
        "path": str(target),
    }


@app.get("/api/media/browse")
def browse_media(root: str = Query(pattern="^(photos|videos|music|output|uploads)$"), path: str = "", folders: bool = False,
                 projects: bool = False) -> dict[str, Any]:
    """List one folder of a mount.

    `folders=true` is the output-destination picker, `projects=true` the project
    picker (folders plus saved `.json` projects — the only mode that lists files
    on the output root).
    """
    try: return browse(settings, root, path, folders_only=folders, project_files=projects)
    except UnsafePath as exc: raise HTTPException(400, str(exc)) from exc
    except FileNotFoundError as exc: raise HTTPException(404, f"Folder not found: {exc}") from exc
    except PermissionError as exc: raise HTTPException(403, str(exc)) from exc


class MediaCheckPayload(BaseModel):
    """The live editor state, for a pre-flight of what *this* project names."""
    model_config = ConfigDict(extra="allow")
    media: list[dict[str, Any]] = Field(default_factory=list)
    soundtrack: dict[str, Any] = Field(default_factory=dict)


@app.post("/api/media/check")
def media_check_route(payload: MediaCheckPayload) -> dict[str, Any]:
    """Pre-flight the open project: which of its files are still there, and where a moved one went.

    Today a renamed folder or an unmounted volume is discovered by the render job, as a 422 a
    person reads *after* waiting for FFmpeg to start. This is the same question asked before that:
    every path the project names (`media[].path`, a collage's photos and background, the soundtrack's
    tracks) resolved through the same `source_path` the renderer uses, so the answer cannot disagree
    with the render it predicts.

    Missing references come back with `candidates[]` — other files on the mounts with the same name,
    ranked by the byte count and the modification time the project remembers, which is FotoMagico's
    relink rule and the only evidence that identifies a moved file rather than a namesake. The
    search is one bounded walk shared by all the missing names, and it happens only when something
    is missing: a healthy project costs a few `stat` calls.

    Nothing is written. The popup that shows this applies a relink by editing the item, which the
    person then saves like any other change.
    """
    return media_report(settings, payload.model_dump(mode="json"))


@app.get("/api/media/check")
def media_check_saved(project: int) -> dict[str, Any]:
    """The same pre-flight for a stored project, by id — for a check nobody has to open it for."""
    row = db.get_project(project)
    if not row:
        raise HTTPException(404, "Project not found")
    return media_report(settings, row)


@app.post("/api/media/folders", status_code=201)
def create_upload_folder(payload: MediaFolderPayload) -> dict[str, Any]:
    """Create a destination folder for files uploaded from the local device.

    The browser can read every configured mount, but local uploads are kept in
    the dedicated writable uploads volume. Keeping this endpoint uploads-only
    preserves the read-only boundary around the user's photo/video/music
    shares.
    """
    try:
        entry = create_media_folder(settings.uploads_dir, payload.path, payload.name)
    except UnsafePath as exc:
        raise HTTPException(400, f"Invalid folder: {exc}") from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, f"Parent folder not found: {exc}") from exc
    except FileExistsError as exc:
        raise HTTPException(409, "A file or folder with that name already exists") from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, f"Could not create the folder: {exc}") from exc
    return {"root": "uploads", "entry": entry}


@app.delete("/api/media")
def delete_media(root: str = Query(pattern="^(uploads)$"), path: str = "") -> dict[str, Any]:
    """Delete one file or folder inside /uploads.

    The uploads volume is the only writable media mount — photos/videos/music
    are :ro. Deleting the root itself is forbidden; directories are removed
    recursively. Used by the upload popup's delete button.
    """
    try:
        target = delete_media_entry(settings, root, path)
    except UnsafePath as exc:
        raise HTTPException(400, f"Invalid path: {exc}") from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, f"File or folder not found: {exc}") from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, f"Could not delete: {exc}") from exc
    return {"deleted": True, "root": root, "path": path, "target": str(target)}


class MediaDeleteBatch(BaseModel):
    root: Literal["uploads"] = "uploads"
    paths: list[str]


@app.post("/api/media/delete-batch")
def delete_media_batch(payload: MediaDeleteBatch) -> dict[str, Any]:
    """Delete several files/folders inside /uploads at once.

    Used by the upload browser's “select then delete” flow. Each path is
    validated independently; failures are reported per-item but do not abort
    the whole batch. Paths are sorted deepest-first so a file inside a folder
    that is also selected is removed before its parent — deleting the parent
    first would make the child “not found”.
    """
    deleted: list[str] = []
    errors: list[dict[str, str]] = []
    # Deepest first (more slashes, longer path)
    ordered = sorted(payload.paths, key=lambda p: (p.count('/'), len(p)), reverse=True)
    deleted_set: set[str] = set()
    for rel in ordered:
        # If a parent of this path was already deleted, treat as already gone
        # rather than an error — the folder's rmtree removed it.
        if any(rel == parent or rel.startswith(parent.rstrip('/') + '/') for parent in deleted_set):
            deleted.append(rel)
            continue
        try:
            delete_media_entry(settings, payload.root, rel)
            deleted.append(rel)
            deleted_set.add(rel)
        except UnsafePath as exc:
            errors.append({"path": rel, "error": str(exc)})
        except FileNotFoundError:
            # If parent already deleted, count as deleted; otherwise report
            if any(rel.startswith(parent.rstrip('/') + '/') for parent in deleted_set):
                deleted.append(rel)
            else:
                errors.append({"path": rel, "error": "Not found"})
        except PermissionError as exc:
            errors.append({"path": rel, "error": str(exc)})
        except OSError as exc:
            errors.append({"path": rel, "error": f"Could not delete: {exc}"})
    return {"deleted": deleted, "errors": errors}


@app.post("/api/media/upload")
async def upload_media(files: list[UploadFile] = File(...), folder: str = Form(default="")) -> dict[str, Any]:
    """Store photos/movies uploaded from the GUI device into the uploads root.

    Each file is sanitised, de-duplicated, size-capped and verified with
    ffprobe before it is kept; rejected files leave nothing behind. ``folder``
    is an optional relative path below /uploads, selected by the media picker.
    The returned entries use the media-browser shape, so the frontend adds them
    to the storyline exactly like files picked from a mount.
    """
    added: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for file in files:
        try:
            # Disk writes and the ffprobe verification block; keep them off the
            # event loop so progress polling and the rest of the API stay
            # responsive during a multi-GB movie upload.
            added.append(await run_in_threadpool(store_upload, settings, file.filename or "", file.file, folder))
        except UploadRejected as exc:
            errors.append({"name": file.filename or "file", "error": str(exc)})
        except OSError as exc:
            log.exception("Upload of %s failed", file.filename)
            errors.append({"name": file.filename or "file", "error": f"Could not store the file: {exc.strerror or exc}"})
        finally:
            await file.close()
    return {"added": added, "errors": errors}


STREAMABLE_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | AUDIO_EXTENSIONS


@app.get("/api/media/probe")
def probe_media(root: str = Query(pattern="^(photos|videos|uploads)$"), path: str = "") -> dict[str, Any]:
    """Read video metadata server-side, including formats browsers cannot decode.

    Casio EX-Z11 movies are Motion JPEG/PCM in an AVI container. FFmpeg can
    render those files, but most current browsers cannot even read their
    duration, so the media picker uses this endpoint as its metadata fallback.
    """
    try: target = safe_path(settings.media_roots[root], path)
    except (UnsafePath, KeyError) as exc: raise HTTPException(400, f"Invalid media path: {exc}") from exc
    if not target.is_file(): raise HTTPException(404, "Media file not found")
    if target.suffix.lower() not in VIDEO_EXTENSIONS: raise HTTPException(415, "File is not a supported video")
    if target.stat().st_size == 0: raise HTTPException(422, "File is empty (0 bytes)")
    try:
        result = subprocess.run(
            [settings.ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(target)],
            capture_output=True, text=True, timeout=settings.ffprobe_timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(503, f"Could not inspect video metadata: {exc}") from exc
    if result.returncode:
        raise HTTPException(422, "FFmpeg could not read this video")
    try: duration = float(json.loads(result.stdout).get("format", {}).get("duration", 0))
    except (TypeError, ValueError, json.JSONDecodeError): duration = 0
    if duration <= 0: raise HTTPException(422, "Video duration is unavailable")
    return {"duration": duration}


@app.get("/api/media/filmstrip")
def media_filmstrip(root: str = Query(pattern="^(photos|videos|uploads)$"), path: str = "",
                    count: int = Query(default=10, ge=4, le=16), width: int = Query(default=160, ge=80, le=480)) -> FileResponse:
    """One wide JPEG of N frames from a movie, for the movie editor's strip.

    Rendered once per file (cache key includes size and mtime) and cached on
    the config volume; the fallback for containers the browser cannot decode,
    where the editor cannot grab frames from the stream itself.
    """
    try:
        sprite = build_filmstrip(settings, root, path, count=count, width=width)
    except FilmstripUnavailable as exc:
        status = 404 if "not found" in str(exc) else 422
        raise HTTPException(status, str(exc)) from exc
    return FileResponse(sprite, media_type="image/jpeg", filename=f"{sprite.stem}.jpg", content_disposition_type="inline",
                    headers=REVALIDATED_HEADERS)


@app.get("/api/media/loudness")
def media_loudness(root: str = Query(pattern="^(music|videos|photos)$"), path: str = "", start: float = Query(default=0, ge=0), end: float = Query(default=0, ge=0)) -> dict[str, Any]:
    """Measure integrated loudness (EBU R128) of an audio file's kept region.

    Used by the Soundtracks pane to show which songs are louder or quieter
    before rendering. `start`/`end` mirror the track editor's cut points.
    """
    try: target = safe_path(settings.media_roots[root], path)
    except (UnsafePath, KeyError) as exc: raise HTTPException(400, f"Invalid media path: {exc}") from exc
    if not target.is_file(): raise HTTPException(404, "Media file not found")
    if target.suffix.lower() not in AUDIO_EXTENSIONS | VIDEO_EXTENSIONS: raise HTTPException(415, "File has no supported audio")
    if target.stat().st_size == 0: raise HTTPException(422, "File is empty (0 bytes)")
    from .renderer import track_edit_filter
    edit = track_edit_filter({"trimStart": start, "trimEnd": end})
    stats = renderer.measure_loudness(target, -14.0, edit_filter=edit)
    if not stats or abs(stats["input_i"]) > 1e6:
        raise HTTPException(422, "Could not measure loudness (silent or unreadable audio)")
    return {"integrated": round(stats["input_i"], 1), "truePeak": round(stats["input_tp"], 1), "range": round(stats["input_lra"], 1)}


# Beat analysis is pure reads of a file's audio — cache it so toggling beat
# sync on and off (or re-opening the collage editor) never re-decodes a song.
_beats_cache: dict[tuple[str, int, int], list[float]] = {}


@app.get("/api/media/beats")
def media_beats(root: str = Query(pattern="^(music|videos|photos)$"), path: str = "") -> dict[str, Any]:
    """Onset (beat) times of an audio file — the data behind collage beat sync.

    Used by the collage editor to snap photo arrivals to the music: the
    editor maps these file-local times onto the slide's own clock and stores
    the result in the collage spec (so the render needs no audio analysis).
    """
    try: target = safe_path(settings.media_roots[root], path)
    except (UnsafePath, KeyError) as exc: raise HTTPException(400, f"Invalid media path: {exc}") from exc
    if not target.is_file(): raise HTTPException(404, "Media file not found")
    if target.suffix.lower() not in AUDIO_EXTENSIONS | VIDEO_EXTENSIONS: raise HTTPException(415, "File has no supported audio")
    if target.stat().st_size == 0: raise HTTPException(422, "File is empty (0 bytes)")
    stat = target.stat()
    key = (str(target), stat.st_mtime_ns, stat.st_size)
    beats = _beats_cache.get(key)
    if beats is None:
        beats = renderer.detect_beats(target)
        if len(_beats_cache) > 32:
            _beats_cache.clear()
        _beats_cache[key] = beats
    return {"beats": beats, "count": len(beats)}


# The waveform lane of the karaoke editor decodes the same audio over and over
# while the user drags, so it is cached exactly like the beat data is.
_waveform_cache: dict[tuple[str, int, int, int, float, float], dict[str, Any]] = {}


@app.get("/api/media/waveform")
def media_waveform(root: str = Query(pattern="^(music|videos|photos)$"), path: str = "",
                   buckets: int = Query(default=800, ge=8, le=4000),
                   start: float = Query(default=0.0, ge=0.0), length: float = Query(default=0.0, ge=0.0)) -> dict[str, Any]:
    """Peak envelope of a media file's own audio, for a waveform timing lane.

    `start`/`length` limit the analysis to the kept part of a clip, which is
    what the karaoke editor asks for: a two-hour movie is not worth decoding at
    8 kHz to time forty sentences inside a 90-second cut. Returns empty peaks
    for a file with no audio track, so the editor keeps the strip without the
    lane instead of failing.
    """
    try: target = safe_path(settings.media_roots[root], path)
    except (UnsafePath, KeyError) as exc: raise HTTPException(400, f"Invalid media path: {exc}") from exc
    if not target.is_file(): raise HTTPException(404, "Media file not found")
    if target.suffix.lower() not in AUDIO_EXTENSIONS | VIDEO_EXTENSIONS: raise HTTPException(415, "File has no supported audio")
    if target.stat().st_size == 0: raise HTTPException(422, "File is empty (0 bytes)")
    stat = target.stat()
    key = (str(target), stat.st_mtime_ns, stat.st_size, buckets, round(start, 2), round(length, 2))
    cached = _waveform_cache.get(key)
    if cached is not None:
        return cached
    data = renderer.waveform(target, buckets, start, length)
    if len(_waveform_cache) > 24:
        _waveform_cache.clear()
    _waveform_cache[key] = data
    return data


@app.get("/api/media/cropdetect")
def media_cropdetect(
    root: str = Query(pattern="^(photos|videos|uploads)$"),
    path: str = "",
    rotation: int = Query(default=0),
    seconds: float = Query(default=4.0, ge=0.5, le=30.0),
) -> dict[str, Any]:
    """One-click "remove the black bars": let FFmpeg propose a crop rectangle.

    `cropdetect` scans the first frames for near-black borders — letterboxed
    movies, scanned photos with a dark edge, a slide filmed off a projector.
    The rectangle comes back as fractions of the picture **after** the item's
    quarter turn (`rotation` is applied before detecting, so width and height
    swap for 90/270), which is the same space the crop editor works in: the
    proposal can be dropped straight into `item.crop.rect`.

    Nothing is written: this only measures. The editor still decides.
    """
    try: target = safe_path(settings.media_roots[root], path)
    except (UnsafePath, KeyError) as exc: raise HTTPException(400, f"Invalid media path: {exc}") from exc
    if not target.is_file(): raise HTTPException(404, "Media file not found")
    if target.suffix.lower() not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
        raise HTTPException(415, "File is not a supported picture or movie")
    if target.stat().st_size == 0: raise HTTPException(422, "File is empty (0 bytes)")
    from .picture_crop import cropdetect_command, parse_cropdetect
    command = cropdetect_command(settings.ffmpeg_bin, str(target), rotation, seconds)
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=settings.ffprobe_timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(503, f"Could not scan this file for bars: {exc}") from exc
    detected = parse_cropdetect(result.stderr or "", rotation)
    if detected is None:
        # cropdetect stays silent when every frame is dark or nothing decodes.
        raise HTTPException(422, "FFmpeg could not measure this file — set the crop by hand")
    return detected


@app.get("/api/media/file")
def media_file(root: str = Query(pattern="^(photos|videos|music|uploads)$"), path: str = "") -> FileResponse:
    """Stream a media file from a read-only mount for thumbnails, lightbox, and MP3 preview.

    Filenames may contain spaces, underscores, dashes, parentheses and other
    ordinary characters — they are not sanitized. The response is inline so
    ``<img>``/``<video>``/``<audio>`` tags can display it (attachment would
    hide thumbnails in several browsers).
    """
    try: target = safe_path(settings.media_roots[root], path)
    except (UnsafePath, KeyError) as exc: raise HTTPException(400, f"Invalid media path: {exc}") from exc
    try:
        is_file = target.is_file()
        size = target.stat().st_size if is_file else 0
    except PermissionError as exc:
        raise HTTPException(403, f"No permission to read this file: {target.name}") from exc
    if not is_file: raise HTTPException(404, "Media file not found")
    if target.suffix.lower() not in STREAMABLE_EXTENSIONS: raise HTTPException(403, "File type is not streamable")
    if size == 0:
        # A 0-byte file streams an empty body, which shows up in the UI as a
        # silently broken thumbnail/lightbox. Fail loudly so the frontend can
        # render a clear "unavailable" placeholder instead.
        raise HTTPException(422, "File is empty (0 bytes) — remove or replace it")
    return FileResponse(
        target,
        headers=REVALIDATED_HEADERS,
        media_type=mimetypes.guess_type(target.name)[0] or "application/octet-stream",
        filename=target.name,
        content_disposition_type="inline",
    )


@app.get("/api/media/preview")
def media_preview(root: str = Query(pattern="^(photos|videos|uploads)$"), path: str = "", width: int = Query(default=640, ge=160, le=1280)) -> FileResponse:
    """Browser-playable H.264 proxy for a movie the browser cannot decode.

    The original file (e.g. a 640×480 29.97 fps AVI/WMV/MPEG-PS such as the
    3800 kbps mono 44.1 kHz sample in the bug report) may use a codec that
    FFmpeg can decode but ``<video>`` cannot.  This endpoint returns a small
    H.264/AAC MP4 transcoded from the source, cached under the config volume
    like the filmstrip.  The frontend falls back to it when the native stream
    errors, so the movie can still be previewed and trimmed.
    """
    try:
        preview = build_video_preview(settings, root, path, width=width)
    except VideoPreviewUnavailable as exc:
        status = 404 if "not found" in str(exc).lower() else 422
        raise HTTPException(status, str(exc)) from exc
    return FileResponse(preview, media_type="video/mp4", filename=preview.name, content_disposition_type="inline",
                    headers=REVALIDATED_HEADERS)


@app.get("/api/transition-previews/status")
def transition_preview_status() -> dict[str, Any]:
    """Which catalogue entries already have a cached example clip.

    The picker calls this once when it opens so it can show placeholders for
    clips that are still missing instead of firing 191 requests at once.
    """
    return transition_previews.status()


@app.post("/api/transition-previews/build")
def transition_preview_build() -> dict[str, Any]:
    """Start (or report on) a background pass that renders every missing clip."""
    return transition_previews.build_all()


@app.delete("/api/transition-previews")
def transition_preview_clear() -> dict[str, Any]:
    """Drop every cached clip so the catalogue can be re-rendered."""
    transition_previews.clear()
    return transition_previews.status()


@app.get("/api/transition-previews/{slug}")
def transition_preview_file(slug: str) -> FileResponse:
    """Cached example clip for a transition label, rendered on first request.

    ``slug`` is the slugs of the friendly UI label (``GL · Angular`` ->
    ``gl-angular``); a trailing ``.mp4`` is accepted and ignored.
    """
    name = slug[:-4] if slug.lower().endswith(".mp4") else slug
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", name or ""):
        raise HTTPException(404, "Unknown transition preview")
    entry = next((x for x in transition_previews.catalogue() if x["slug"] == name), None)
    if not entry:
        raise HTTPException(404, "Unknown transition preview")
    try:
        path = transition_previews.ensure(entry["label"], entry["params"])
    except PreviewUnavailable as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - a failed probe must not 500 the picker
        log.exception("Could not build a preview for %s", entry["label"])
        raise HTTPException(500, f"Could not render preview: {exc}") from exc
    return FileResponse(path, media_type="video/mp4", filename=f"{name}.mp4", content_disposition_type="inline",
                    headers=REVALIDATED_HEADERS)


@app.get("/api/text-effects/status")
def text_effect_preview_status() -> dict[str, Any]:
    """Which text effects already have a cached example clip."""
    return text_effect_previews.status()


@app.post("/api/text-effects/build")
def text_effect_preview_build() -> dict[str, Any]:
    """Start (or report on) a background pass that renders every missing clip."""
    return text_effect_previews.build_all()


@app.delete("/api/text-effects")
def text_effect_preview_clear() -> dict[str, Any]:
    """Drop every cached example so the catalogue can be re-rendered."""
    text_effect_previews.clear()
    return text_effect_previews.status()


@app.get("/api/text-effects/{slug}")
def text_effect_preview_file(slug: str) -> FileResponse:
    """Cached example clip for a text effect (registry v2 id), rendered on first use."""
    name = slug[:-4] if slug.lower().endswith(".mp4") else slug
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", name or ""):
        raise HTTPException(404, "Unknown text-effect preview")
    entry = next((x for x in text_effect_previews.catalogue() if x["slug"] == name), None)
    if not entry:
        raise HTTPException(404, "Unknown text-effect preview")
    try:
        path = text_effect_previews.ensure(entry["slug"])
    except PreviewUnavailable as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - a failed render must not 500 the picker
        log.exception("Could not build a text-effect preview for %s", entry["label"])
        raise HTTPException(500, f"Could not render preview: {exc}") from exc
    return FileResponse(path, media_type="video/mp4", filename=f"{name}.mp4", content_disposition_type="inline",
                    headers=REVALIDATED_HEADERS)


@app.post("/api/transitions/preview")
def transition_preview(request: TransitionPreviewRequest) -> FileResponse:
    """Render an authoritative two-clip transition sample at 360p.

    The sample is the transition alone: the renderer drops the hold of every
    `previewTrim` item, so the clip is exactly as long as the requested
    duration and starts and ends on the crossfade — no static picture on
    either side.  The sources are still cut to short handles, which keeps
    this interactive even when either one is a long movie or camera AVI.
    """
    import threading
    import uuid

    handle = max(1.0, request.duration)
    media = [dict(request.outgoing), dict(request.incoming)]
    preview_params = request.transitionParams or {}
    preview_easing = request.transitionEasing
    preview_reverse = request.transitionReverse
    media[0].update(duration=handle, transition=request.transition, transitionTime=request.duration, previewTrim=True, transitionParams=preview_params, transitionEasing=preview_easing, transitionReverse=preview_reverse)
    media[1].update(duration=handle, previewTrim=True)
    payload = {
        "id": "transition",
        "project": {"name": "Transition preview"},
        # The per-item previewTrim flags make this authoritative transition-only
        # output; fast mode also prevents any accidental soundtrack/audio work if
        # the renderer gains another preview input in the future.
        "previewMode": "fast",
        "media": media,
        "textDefaults": request.textDefaults,
        "soundtrack": {"tracks": [], "policy": "Play once, then silence"},
        "output": {"encoder": "CPU · x264"},
    }
    validate_mount_references({**payload, "output": {"path": "/output"}})
    token = uuid.uuid4().hex
    work = settings.work_dir / f"transition-{token}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        output = renderer.render(payload, "preview", work, threading.Event(), lambda _p, _s: None)
    except Exception as exc:
        # Interim segment files are no longer needed once the render stops.
        shutil.rmtree(work, ignore_errors=True)
        log.exception("Transition preview failed")
        raise HTTPException(422, f"Could not render transition preview: {exc}") from exc
    # The proxy MP4 is served straight from preview_dir; its interim segments
    # in the work dir are temporary and can be removed right away.
    shutil.rmtree(work, ignore_errors=True)
    return FileResponse(output, media_type="video/mp4", filename="transition-preview.mp4", content_disposition_type="inline",
                    headers=REVALIDATED_HEADERS)


# Characters no common filesystem accepts in a file name — the same rule as
# src/projectName.ts, so a downloaded preview is called what the project is
# called and survives a copy to a phone, a share or a USB stick.
_ILLEGAL_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_EDGE_NAME = re.compile(r"^[\s.\-]+|[\s.\-]+$")


def preview_download_name(project_name: str, job_id: str) -> str:
    """Attachment filename for a proxy-preview download.

    The preview file on disk carries a job hash (``project-7-preview-ab12.mp4``);
    the save dialog gets ``<project name> (preview).mp4`` instead. Final renders
    keep their on-disk name — the user chose it in the Output panel.
    """
    text = _EDGE_NAME.sub("", _ILLEGAL_NAME.sub("-", str(project_name or "")).strip()).replace("..", "-")
    text = _EDGE_NAME.sub("", text[:80])
    stem = text or "slideshow"
    # The job suffix keeps two previews of same-named projects distinguishable.
    return f"{stem} (preview {job_id[:6]}).mp4"


@app.post("/api/projects/{project_id}/jobs", status_code=202)
def create_job(project_id: int, request: JobRequest) -> dict[str, Any]:
    try:
        return renderer.submit(
            project_id,
            request.kind,
            overwrite=request.overwrite,
            media_ids=request.mediaIds,
            preview_mode=request.previewMode,
        )
    except KeyError as exc: raise HTTPException(404, "Project not found") from exc
    except OutputExistsError as exc:
        raise HTTPException(409, detail={"code": "output_exists", "path": str(exc)}) from exc


@app.get("/api/jobs")
def list_jobs(project_id: int | None = None) -> list[dict[str, Any]]:
    jobs = db.list_jobs(project_id)
    for job in jobs:
        if job.get("output_path"):
            # A stat per finished row is local-disk cheap; it saves the GUI a
            # HEAD round-trip per tile and catches cleared/pruned files.
            job["fileAvailable"] = Path(job["output_path"]).is_file()
    return jobs


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    try:
        job = db.get_job(job_id)
    except Exception as exc:
        # Never surface a raw sqlite lock as a 500 to the progress poller —
        # the client retries every second and a transient lock should just
        # wait, not abort the whole render UX.
        log.warning("get_job(%s) failed: %s", job_id, exc)
        raise HTTPException(503, "Database temporarily unavailable; retry shortly") from exc
    if not job: raise HTTPException(404, "Render job not found")
    if job.get("output_path"):
        job["fileUrl"] = f"/api/jobs/{job_id}/file"
        # Pruned previews and cleared output folders leave rows whose file is
        # gone; the queue shows a re-render action instead of a dead link.
        job["fileAvailable"] = Path(job["output_path"]).is_file()
    return job


@app.post("/api/jobs/{job_id}/cancel", status_code=202)
def cancel_job(job_id: str) -> dict[str, str]:
    if not renderer.cancel(job_id): raise HTTPException(409, "Job is not running")
    # The row, not a fixed word: a job that had not started yet is cancelled outright,
    # and answering "cancelling" for a row that already says "cancelled" makes a client
    # wait for a stop that has nothing left to do. The GUI polls /api/jobs anyway.
    return {"status": (db.get_job(job_id) or {}).get("status") or "cancelling"}


@app.api_route("/api/jobs/{job_id}/file", methods=["GET", "HEAD"])
def job_file(job_id: str) -> FileResponse:
    job = db.get_job(job_id)
    if not job or not job.get("output_path"): raise HTTPException(404, "Output is not available")
    path = Path(job["output_path"]).resolve()
    allowed = [settings.output_dir.resolve(), settings.preview_dir.resolve()]
    if not any(path == root or root in path.parents for root in allowed): raise HTTPException(403, "Output path is outside an allowed root")
    if not path.is_file(): raise HTTPException(404, "Output file is missing")
    filename = path.name
    if job.get("kind") == "preview":
        # The on-disk preview name is "project-<id>-preview-<hash>.mp4"; the
        # browser's save dialog gets the project's name instead.
        project = db.get_project(job["project_id"]) if job.get("project_id") is not None else None
        name = str((project or {}).get("project", {}).get("name") or "")
        filename = preview_download_name(name, job_id)
    return FileResponse(path, media_type="video/mp4", filename=filename, headers=REVALIDATED_HEADERS)


@app.get("/api/jobs/{job_id}/log")
def job_log(job_id: str) -> dict[str, str]:
    job = db.get_job(job_id)
    if not job: raise HTTPException(404, "Render job not found")
    path = settings.work_dir / job_id / "ffmpeg.log"
    return {"log": path.read_text(encoding="utf-8", errors="replace")[-100_000:] if path.exists() else "No FFmpeg output yet."}


# The production image copies the Vite build here. API routes are registered
# first so the SPA fallback never shadows them.
#
# `SHELL_HEADERS` is the difference between a release nobody sees and one every-
# body sees. Everything Vite rebuilds is named after a hash of its contents, so
# `/assets/*` may be cached forever — but `index.html` is the file that *points at*
# those names, and its URL never changes while its meaning changes with every
# image. Starlette sends no `Cache-Control` at all, which leaves a browser free to
# apply heuristic freshness to it and serve the previous shell for as long as it
# likes: the app then keeps painting the old bundle, and a redeploy looks like it
# never arrived. `no-cache` means "ask first, every time" — the answer is usually a
# 304, and the file itself is small. The same reasoning covers the unhashed
# `public/` files the fallback serves (`/fonts/*.ttf`, the icons): replaced in a
# new image under the same name, so they must be revalidated too.
SHELL_HEADERS = {"Cache-Control": "no-cache"}

# The same arithmetic bites anything whose *file* can be replaced while its URL stays
# the same: a cached example clip in a gallery after the cache regenerated it, a movie
# re-uploaded under its own name, a job's output file written again. `no-cache` keeps
# the 304 fast path (Starlette already sends `etag` and `last-modified`, and a
# `Range` request is unaffected) while removing the browser's licence to answer from
# its own arithmetic — which is how "I rendered again and got exactly the same broken
# file" can be true even though the bytes on the volume changed.
REVALIDATED_HEADERS = {"Cache-Control": "no-cache"}
static_dir = Path(os.getenv("STATIC_DIR", "/app/static"))
if static_dir.exists():
    app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        candidate = (static_dir / path).resolve()
        if candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate, headers=SHELL_HEADERS)
        return FileResponse(static_dir / "index.html", headers=SHELL_HEADERS)
