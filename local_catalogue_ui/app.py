from __future__ import annotations

import asyncio
import logging
import json
import os
import re
import shlex
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Lock, Thread
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from examples.download_profile import (
    CollectedProfile,
    ProfileExport,
    Progress,
    collect_profile,
    fetch_profile_posts,
    instagram_client,
)
from instagrapi.exceptions import (
    ChallengeRequired,
    ClientForbiddenError,
    ClientLoginRequired,
    ClientThrottledError,
    ClientUnauthorizedError,
    FeedbackRequired,
    LoginRequired,
    PleaseWaitFewMinutes,
    PrivateAccount,
    RateLimitError,
    UserNotFound,
)
from scripts.prepare_instagram_profile_import import (
    CurationFailure,
    CatalogueExport,
    curate_export,
    find_profile,
    image_extension,
    load_curation_env,
)


WORKSPACE = Path(__file__).resolve().parents[1]
UI_DIR = Path(__file__).resolve().parent
MAX_POSTS = 100
FINDER_REVEAL_SCRIPT = """
function run(argv) {
    ObjC.import("AppKit");
    const file = $.NSURL.fileURLWithPath($(argv[0]));
    $.NSWorkspace.sharedWorkspace.activateFileViewerSelectingURLs($.NSArray.arrayWithObject(file));
}
""".strip()
logger = logging.getLogger(__name__)


class DisplayError(Exception):
    """An error with a message written for the browser."""


class InstagramSessionError(DisplayError):
    pass


SESSION_ERRORS = (
    InstagramSessionError, LoginRequired, ClientLoginRequired, ChallengeRequired,
    ClientForbiddenError, ClientUnauthorizedError,
)


class ProfileRequest(BaseModel):
    url: str = Field(max_length=1024)


class PostsRequest(BaseModel):
    count: int = Field(ge=1, le=MAX_POSTS, strict=True)
    include_videos: bool = Field(default=False, strict=True)


def profile_username(url: str) -> str:
    message = "Enter an Instagram profile URL, such as https://www.instagram.com/yourstore/."
    try:
        parsed = urlsplit(url.strip())
        valid = (
            parsed.scheme == "https"
            and parsed.netloc.lower() in {"instagram.com", "www.instagram.com", "m.instagram.com"}
        )
    except ValueError as error:
        raise DisplayError(message) from error
    match = re.fullmatch(r"/([A-Za-z0-9._]{1,30})/?", parsed.path)
    if not valid or not match:
        raise DisplayError(message)
    username = match.group(1)
    reserved = {
        ".", "..", "about", "accounts", "api", "developer", "direct", "explore",
        "legal", "p", "reel", "reels", "stories", "tv",
    }
    if username.lower() in reserved:
        raise DisplayError(message)
    return username


@dataclass
class Job:
    id: str
    directory: Path
    profile: CollectedProfile | None = None
    export: ProfileExport | None = None
    catalogue: CatalogueExport | None = None
    running: bool = False
    stage: str = "profile"
    message: str = ""
    completed: int | None = None
    total: int | None = None
    error: str | None = None
    needs_login: bool = False
    revision: int = 0

    def snapshot(self) -> dict:
        profile = None
        if self.profile:
            fields = self.profile.metadata
            profile = {
                "username": fields["username"],
                "name": fields["full_name"],
                "bio": fields["biography"],
                "posts": fields["media_count"],
                "has_photo": bool(fields["profile_pic"]),
            }
        export = None
        if self.export:
            export = {
                "posts": self.export.posts,
                "photos": self.export.photos,
                "videos": self.export.videos,
                "skipped_videos": self.export.skipped_videos,
            }
        catalogue = None
        if self.catalogue:
            catalogue = {
                "zip_path": str(self.catalogue.output) if self.catalogue.output else None,
                "products": self.catalogue.products,
                "default_prices": self.catalogue.default_prices,
            }
        return {
            "id": self.id,
            "profile": profile,
            "export": export,
            "catalogue": catalogue,
            "running": self.running,
            "stage": self.stage,
            "message": self.message,
            "completed": self.completed,
            "total": self.total,
            "error": self.error,
            "login_commands": login_commands() if self.needs_login else None,
            "revision": self.revision,
        }


Work = Callable[[Progress], CollectedProfile | ProfileExport | CatalogueExport]


def job_error(error: Exception, stage: str) -> str:
    if isinstance(error, (DisplayError, CurationFailure)):
        return str(error)
    if isinstance(error, SESSION_ERRORS):
        return "Instagram could not use the saved session. Refresh your Instagram session locally and try again."
    if isinstance(error, UserNotFound):
        return "Instagram could not find that profile. Check the URL and try again."
    if isinstance(error, PrivateAccount):
        return "The saved Instagram session does not have access to this private profile."
    if isinstance(error, (PleaseWaitFewMinutes, RateLimitError, ClientThrottledError, FeedbackRequired)):
        return "Instagram limited the request. Wait and try again."
    if stage == "catalogue":
        return "Catalogue generation failed. Check the model settings or try again. The downloaded posts are still saved."
    return "Instagram did not complete the request. Check the connection and try again."


class Jobs:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.jobs: dict[str, Job] = {}
        self.lock = Lock()
        self.active = False

    def new(self, work: Callable[[Job, Progress], CollectedProfile]) -> dict:
        with self.lock:
            self.require_idle()
            job_id = uuid4().hex
            job = Job(job_id, self.output_dir / job_id)
            self.jobs[job_id] = job
            return self.start(job, "profile", "Looking up the profile…", lambda progress: work(job, progress))

    def restore(self, job_id: str) -> Job | None:
        if not re.fullmatch(r"[0-9a-f]{32}", job_id):
            return None
        folder = self.output_dir / job_id
        if not folder.is_dir() or folder.is_symlink():
            return None
        try:
            manifest, data = find_profile(folder, None)
            if manifest.parent.resolve() != folder.resolve():
                return None
            fields = data["profile"]
            posts = data["posts"]
            if not isinstance(fields, dict) or not isinstance(posts, list):
                return None
            files = [str(f) for post in posts for f in post.get("files", [])]
            videos = sum(Path(f).suffix.lower() == ".mp4" for f in files)
            export = ProfileExport(manifest, len(posts), len(files) - videos, videos, int(data.get("skipped_videos", 0)))
            job = Job(job_id, folder, profile=CollectedProfile("", fields), export=export,
                      stage="posts", message="Saved posts restored. Generate ZIP to continue.")
            return job
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def get(self, job_id: str) -> Job:
        job = self.jobs.get(job_id)
        if job is None:
            job = self.restore(job_id)
            if job is None:
                raise HTTPException(404, "This saved job is unavailable.")
            self.jobs[job_id] = job
        return job

    def snapshot(self, job_id: str) -> dict:
        with self.lock:
            return self.get(job_id).snapshot()

    def require_idle(self) -> None:
        if self.active:
            raise HTTPException(409, "Another operation is running. Wait for it to finish and try again.")

    def start(
        self,
        job: Job,
        stage: Literal["profile", "posts", "catalogue"],
        message: str,
        work: Work,
    ) -> dict:
        # Called with the registry lock held by the route that validated the transition.
        self.active = job.running = True
        job.stage, job.message, job.error = stage, message, None
        job.needs_login = False
        job.completed = job.total = None
        job.revision += 1
        worker = Thread(target=self.run, args=(job, stage, work), daemon=True)
        worker.start()
        return job.snapshot()

    def run(self, job: Job, stage: str, work: Work) -> None:
        def update(message: str, completed: int | None, total: int | None) -> None:
            with self.lock:
                job.message, job.completed, job.total = message, completed, total
                job.revision += 1

        result = None
        error_message = None
        needs_login = False
        try:
            result = work(update)
        except Exception as error:
            error_message = job_error(error, stage)
            needs_login = isinstance(error, SESSION_ERRORS)
            logger.warning("Job %s failed during %s (%s): %s", job.id, stage, type(error).__name__, str(error) if isinstance(error, CurationFailure) else "Details withheld")
        with self.lock:
            if isinstance(result, CollectedProfile):
                job.profile = result
                job.message = "Profile ready."
            elif isinstance(result, ProfileExport):
                job.export = result
                job.message = "Post export ready."
            elif isinstance(result, CatalogueExport):
                job.catalogue = result
                job.message = "Catalogue ZIP ready." if result.output else "No products qualified for a ZIP. See the curation report."
            job.error = error_message
            job.needs_login = needs_login
            job.running = self.active = False
            job.revision += 1

    def owned_file(self, job_id: str, artifact: Literal["photo", "report", "zip"]) -> Path:
        with self.lock:
            job = self.get(job_id)
            path = None
            if artifact == "photo" and job.profile and job.profile.metadata["profile_pic"]:
                path = Path(job.profile.metadata["profile_pic"])
            elif artifact == "report" and job.catalogue:
                path = job.catalogue.report
            elif artifact == "zip" and job.catalogue:
                path = job.catalogue.output
            if path:
                try:
                    candidate = path.resolve(strict=True)
                    if candidate.is_relative_to(job.directory) and candidate.is_file():
                        return candidate
                except (OSError, RuntimeError):
                    pass
            raise HTTPException(404, "This file is missing or is no longer available.")


def configured_session_path() -> Path:
    return Path(os.environ.get("IG_SESSION_FILE", "ig_settings.json")).expanduser()


def login_commands() -> tuple[str, str]:
    settings = shlex.quote(str(configured_session_path()))
    command = f".venv/bin/python examples/diagnose_login.py --settings {settings} --relogin"
    return command, f"{command} --two-factor"


def saved_client():
    session_path = configured_session_path()
    if not session_path.is_absolute():
        session_path = WORKSPACE / session_path
    if not session_path.is_file():
        raise InstagramSessionError("No Instagram session is set up. Create the local session before collecting a profile.")
    try:
        return instagram_client(session_path)
    except (OSError, ValueError) as error:
        raise InstagramSessionError("The saved Instagram session could not be read. Refresh it locally and try again.") from error


def generate_catalogue(directory: Path, manifest: Path, progress: Progress) -> CatalogueExport:
    load_curation_env()
    if not os.getenv("LLM_MODELS", "").strip(" ,"):
        raise DisplayError("Set LLM_MODELS in scripts/instagram-import.env before generating a ZIP.")
    if "groq.com" in os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1") and not os.getenv("LLM_API_KEY"):
        raise DisplayError("Set the Groq API key in scripts/instagram-import.env before generating a ZIP.")
    path, data = find_profile(directory, str(manifest))
    return curate_export(
        directory, path, data,
        chunk_size=int(os.getenv("LLM_CHUNK_SIZE", "5")),
        delay=float(os.getenv("LLM_DELAY_SECONDS", "2")),
        retries=int(os.getenv("LLM_MAX_RETRIES", "3")),
        progress=progress,
    )


def verify_origin(request: Request) -> None:
    expected = "http://" + request.headers.get("host", "")
    if request.headers.get("origin") != expected:
        raise HTTPException(403, "This action must come from the local catalogue page.")


def create_app(output_dir: Path = WORKSPACE / "downloads" / "ui") -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.mount("/static", StaticFiles(directory=UI_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=UI_DIR / "templates")
    jobs = Jobs(output_dir.resolve())

    @app.middleware("http")
    async def browser_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def page(request: Request):
        return templates.TemplateResponse(request, "index.html", {"max_posts": MAX_POSTS})

    @app.post("/api/jobs", status_code=202)
    def new_job(body: ProfileRequest, request: Request):
        verify_origin(request)
        try:
            username = profile_username(body.url)
        except DisplayError as error:
            raise HTTPException(422, str(error)) from error
        return jobs.new(lambda job, _: collect_profile(saved_client(), username, job.directory))

    @app.get("/api/saved-jobs")
    def saved_jobs():
        if not jobs.output_dir.exists():
            return []
        saved = []
        for folder in jobs.output_dir.iterdir():
            job = jobs.restore(folder.name)
            if job and job.profile and job.export:
                saved.append({"id": job.id, "username": job.profile.metadata.get("username", "Unknown"),
                              "posts": job.export.posts, "modified": folder.stat().st_mtime})
        return sorted(saved, key=lambda item: item["modified"], reverse=True)

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        return jobs.snapshot(job_id)

    @app.get("/api/jobs/{job_id}/events", response_class=EventSourceResponse, dependencies=[Depends(jobs.snapshot)])
    async def job_events(job_id: str):
        revision = -1
        while True:
            snapshot = jobs.snapshot(job_id)
            if snapshot["revision"] != revision:
                revision = snapshot["revision"]
                yield ServerSentEvent(data=snapshot, event="snapshot", id=str(revision))
            if not snapshot["running"]:
                return
            await asyncio.sleep(0.2)

    @app.post("/api/jobs/{job_id}/posts", status_code=202)
    def fetch_posts(job_id: str, body: PostsRequest, request: Request):
        verify_origin(request)
        with jobs.lock:
            jobs.require_idle()
            job = jobs.get(job_id)
            profile = job.profile
            if profile is None or job.export is not None:
                raise HTTPException(409, "Collect a profile before fetching its posts.")
            return jobs.start(
                job, "posts", "Listing recent posts…",
                lambda progress: fetch_profile_posts(
                    saved_client(), profile, job.directory, body.count,
                    include_videos=body.include_videos, progress=progress,
                ),
            )

    @app.post("/api/jobs/{job_id}/catalogue", status_code=202)
    def catalogue(job_id: str, request: Request):
        verify_origin(request)
        with jobs.lock:
            jobs.require_idle()
            job = jobs.get(job_id)
            export = job.export
            if export is None or job.catalogue is not None:
                raise HTTPException(409, "Fetch posts before generating a catalogue.")
            return jobs.start(
                job, "catalogue", "Preparing the model batches…",
                lambda progress: generate_catalogue(job.directory, export.manifest, progress),
            )

    @app.get("/api/jobs/{job_id}/photo")
    def photo(job_id: str):
        path = jobs.owned_file(job_id, "photo")
        with path.open("rb") as file:
            extension = image_extension(file.read(12))
        if extension is None:
            raise HTTPException(404, "No preview photo is available.")
        return FileResponse(path, media_type="image/jpeg" if extension == "jpg" else f"image/{extension}")

    @app.get("/api/jobs/{job_id}/report")
    def report(job_id: str):
        path = jobs.owned_file(job_id, "report")
        return FileResponse(path, filename=path.name, media_type="application/json")

    @app.post("/api/jobs/{job_id}/reveal")
    def reveal(job_id: str, request: Request):
        verify_origin(request)
        path = jobs.owned_file(job_id, "zip")
        try:
            subprocess.run(
                ["/usr/bin/osascript", "-l", "JavaScript", "-e", FINDER_REVEAL_SCRIPT, str(path)],
                check=True, timeout=10, capture_output=True,
            )
        except (subprocess.SubprocessError, OSError) as error:
            raise HTTPException(500, "Finder could not show the file. Copy its path from the page.") from error
        return {"shown": True}

    return app


app = create_app()
