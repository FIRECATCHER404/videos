import base64
from mytube_config import CHANNEL, check_target
import http.client
import math
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from fractions import Fraction
from functools import lru_cache
from transfer import Transfer, Cancelled, run_media
import html
import io
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from tkinter import BooleanVar, StringVar, Tk, Toplevel, PhotoImage, filedialog, messagebox
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText


APP_NAME = "MyTube Uploader"
DEFAULT_OWNER = CHANNEL["owner"]
DEFAULT_REPO = CHANNEL["repo"]
TAG_PREFIX = "mytube/v1/"
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v", ".ogv", ".ogg"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
CAPTION_EXTENSIONS = {".vtt"}
GITHUB_API = "https://api.github.com"
GITHUB_UPLOADS = "https://uploads.github.com"
PAGES_OWNER = DEFAULT_OWNER
PAGES_REPO = DEFAULT_REPO
PAGES_SITE_BASE = CHANNEL["pages"]
PAGES_DEFAULT_IMAGE = PAGES_SITE_BASE + "preview.svg"
PAGES_MAX_VIDEO_BYTES = 95 * 1024 * 1024
PAGES_TARGET_VIDEO_BYTES = 42 * 1024 * 1024
PAGES_UPLOAD_VIDEO_BYTES = 48 * 1024 * 1024
PAGES_AUDIO_BITRATE_KBPS = 64
PAGES_MIN_VIDEO_BITRATE_KBPS = 220
PAGES_MAX_VIDEO_BITRATE_KBPS = 2200
RELEASE_MAX_ASSET_BYTES = (2 * 1024 * 1024 * 1024) - (5 * 1024 * 1024)
RELEASE_TARGET_BYTES = int(1.85 * 1024 * 1024 * 1024)
RELEASE_AUDIO_BITRATE_KBPS = 128
RELEASE_MIN_VIDEO_BITRATE_KBPS = 800
RELEASE_MAX_VIDEO_BITRATE_KBPS = 12000
SEGMENT_SECONDS = 20 * 60


class GitHubError(RuntimeError):
    pass


@dataclass
class UploadForm:
    owner: str
    repo: str
    token: str
    video_path: Path
    thumbnail_path: Path | None
    video_id: str
    title: str
    description: str
    hidden: bool
    replace_existing: bool
    auto_compress: bool
    segment_long_videos: bool
    content_type: str = "video"
    chapters: list[dict] | None = None
    captions_path: Path | None = None
    captions_label: str = "English"
    captions_lang: str = "en"
    scheduled_at: str | None = None
    draft: bool = False
    segment_index: int = 1
    segment_count: int = 1
    segment_start: float = 0.0
    segment_duration: float | None = None
    original_duration: float | None = None
    quick_publish: bool = False
    auto_thumbnail: bool = True
    thumbnail_time: float | None = None
    original_first: bool = False
    transfer: Transfer | None = None

    @property
    def visibility(self) -> str:
        return "hidden" if self.hidden else "public"

    @property
    def tag_name(self) -> str:
        if self.segment_count > 1:
            return f"{TAG_PREFIX}{self.video_id}/{self.visibility}/part-{self.segment_index:03d}-of-{self.segment_count:03d}"
        return f"{TAG_PREFIX}{self.video_id}/{self.visibility}"


def normalize_video_id(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"\s+", "-", value)
    value = re.sub(r"[^a-z0-9-]", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip(".-_")
    return value[:80]


def automatic_video_id(*candidates: str) -> str:
    for candidate in candidates:
        video_id = normalize_video_id(candidate)
        if video_id:
            return video_id
    return time.strftime("%Y-%m-%d-%H-%M-%S", time.localtime())


def parse_timestamp_seconds(value: str) -> float | None:
    value = value.strip()
    if not value:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return float(value)
    parts = value.split(":")
    if len(parts) not in {2, 3}:
        return None
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        return None
    if len(numbers) == 2:
        minutes, seconds = numbers
        return minutes * 60 + seconds
    hours, minutes, seconds = numbers
    return hours * 3600 + minutes * 60 + seconds


def parse_chapters_text(value: str) -> list[dict]:
    chapters: list[dict] = []
    for raw_line in value.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = re.match(r"^(\d+(?::\d{1,2}){1,2}|\d+(?:\.\d+)?)\s+(.+)$", line)
        if not match:
            raise ValueError(f"Chapter line must look like '0:00 Intro': {line}")
        start = parse_timestamp_seconds(match.group(1))
        title = match.group(2).strip()
        if start is None or start < 0 or not title:
            raise ValueError(f"Invalid chapter line: {line}")
        chapters.append({"start": round(start, 3), "title": title})
    chapters.sort(key=lambda chapter: chapter["start"])
    return chapters


def parse_local_datetime_to_utc(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Scheduled publish time is required.")
    formats = ["%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"]
    parsed = None
    for date_format in formats:
        try:
            parsed = datetime.strptime(value, date_format)
            break
        except ValueError:
            pass
    if parsed is None:
        raise ValueError("Use scheduled time format YYYY-MM-DD HH:MM.")
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def github_error_message(error: urllib.error.HTTPError) -> str:
    detail = error.read().decode("utf-8", errors="replace")
    if not detail:
        return error.reason
    try:
        parsed = json.loads(detail)
    except json.JSONDecodeError:
        return detail

    message = parsed.get("message") or detail
    errors = parsed.get("errors")
    if isinstance(errors, list) and errors:
        parts: list[str] = []
        for item in errors:
            if not isinstance(item, dict):
                parts.append(str(item))
                continue
            field = ".".join(str(part) for part in item.get("field", []) if part) if isinstance(item.get("field"), list) else item.get("field")
            code = item.get("code")
            item_message = item.get("message")
            resource = item.get("resource")
            detail_bits = [str(bit) for bit in (resource, field, code, item_message) if bit]
            if detail_bits:
                parts.append(": ".join(detail_bits))
        if parts:
            message = f"{message} ({'; '.join(parts)})"
    return message


def guess_content_type(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    if guessed:
        return guessed
    if path.suffix.lower() in VIDEO_EXTENSIONS:
        return "video/mp4"
    return "application/octet-stream"


def format_size(bytes_count: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    size = float(bytes_count)
    unit_index = 0
    while size >= 1024 and unit_index < len(units) - 1:
        size /= 1024
        unit_index += 1
    digits = 0 if size >= 10 or unit_index == 0 else 1
    return f"{size:.{digits}f} {units[unit_index]}"


def get_gh_cli_token() -> str:
    command_options = {
        "capture_output": True,
        "text": True,
        "timeout": 10,
        "check": False,
    }
    if os.name == "nt":
        command_options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        result = subprocess.run(["gh", "auth", "token"], **command_options)
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def get_git_credential_token() -> str:
    command_options = {
        "input": "protocol=https\nhost=github.com\n\n",
        "env": {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
        "capture_output": True,
        "text": True,
        "timeout": 10,
        "check": False,
    }
    if os.name == "nt":
        command_options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        result = subprocess.run(["git", "credential", "fill"], **command_options)
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        return ""
    if result.returncode != 0:
        return ""

    credentials: dict[str, str] = {}
    for line in result.stdout.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            credentials[key.strip().lower()] = value.strip()
    return credentials.get("password", "")


def get_default_token() -> str:
    return (
        os.environ.get("GITHUB_TOKEN", "").strip()
        or os.environ.get("GH_TOKEN", "").strip()
        or get_gh_cli_token()
        or get_git_credential_token()
    )


def request_json(method: str, url: str, token: str, data: dict | None = None) -> dict | list | None:
    body = None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "MyTube-Uploader",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read()
            if not payload:
                return None
            return json.loads(payload.decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise GitHubError(f"GitHub {error.code}: {github_error_message(error)}") from error
    except urllib.error.URLError as error:
        raise GitHubError(f"Network error: {error.reason}") from error


def upload_asset(upload_url_template: str, token: str, path: Path, log,
                 transfer: Transfer | None = None, release_api: str | None = None) -> dict:
    transfer = transfer or Transfer()
    url = upload_url_template.split("{", 1)[0] + "?" + urllib.parse.urlencode({"name": path.name})
    size = path.stat().st_size
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "Content-Type": guess_content_type(path),
        "Content-Length": str(size),
        "User-Agent": "MyTube-Uploader",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    for attempt in range(3):
        transfer.check()
        log(f"Uploading {path.name} ({format_size(size)})")
        stream = transfer.chunks(path)
        request = urllib.request.Request(url, data=stream, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                result = json.loads(response.read())
            if result.get("size") != size or result.get("state") != "uploaded":
                raise GitHubError(f"GitHub did not confirm all bytes of {path.name}.")
            return result
        except urllib.error.HTTPError as error:
            message = f"GitHub {error.code}: {github_error_message(error)}"
            if error.code not in (408, 429, 500, 502, 503, 504):
                raise GitHubError(message) from error
        except (OSError, http.client.HTTPException) as error:
            message = f"Network error: {error}"
        finally:
            stream.close()
        transfer.check()
        if not release_api or attempt == 2:
            raise GitHubError(message)
        log(f"{message}. Checking the staged upload before retrying.")
        transfer.stop.wait(2 ** attempt)
        transfer.check()
        # A lost response can mean the complete upload is already on the draft.
        assets = request_json("GET", release_api + "/assets", token)
        for asset in assets:
            if asset["name"] != path.name:
                continue
            if asset["state"] == "uploaded" and asset["size"] == size:
                return asset
            if asset["state"] == "starter":
                base = release_api.rsplit("/", 1)[0]
                request_json("DELETE", f"{base}/assets/{int(asset['id'])}", token)


def get_releases(owner: str, repo: str, token: str) -> list[dict]:
    releases: list[dict] = []
    for page in range(1, 21):
        encoded_owner = urllib.parse.quote(owner, safe="")
        encoded_repo = urllib.parse.quote(repo, safe="")
        url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/releases?per_page=100&page={page}"
        batch = request_json("GET", url, token)
        if not isinstance(batch, list):
            break
        releases.extend(batch)
        if len(batch) < 100:
            break
    return releases


def get_default_branch(owner: str, repo: str, token: str) -> str:
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}"
    result = request_json("GET", url, token)
    if isinstance(result, dict):
        branch = str(result.get("default_branch") or "").strip()
        if branch:
            return branch
    return "main"


def repository_has_branch(owner: str, repo: str, token: str) -> bool:
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/branches?per_page=1"
    result = request_json("GET", url, token)
    return isinstance(result, list) and bool(result)


def initialize_empty_repository(owner: str, repo: str, token: str, log) -> None:
    if repository_has_branch(owner, repo, token):
        return

    branch = get_default_branch(owner, repo, token)
    readme = "# MyTube videos\n\nThis repository stores MyTube video releases.\n"
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/contents/README.md"
    data = {
        "message": "Initialize MyTube videos repo",
        "content": base64.b64encode(readme.encode("utf-8")).decode("ascii"),
        "branch": branch,
    }
    log("Repository is empty; creating initial README commit.")
    try:
        request_json("PUT", url, token, data)
    except GitHubError as error:
        message = str(error).lower()
        if "already_exists" not in message and "already exists" not in message:
            raise


def get_github_file_sha(owner: str, repo: str, path: str, token: str, branch: str) -> str | None:
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    encoded_path = urllib.parse.quote(path, safe="/")
    encoded_branch = urllib.parse.quote(branch, safe="")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/contents/{encoded_path}?ref={encoded_branch}"
    try:
        result = request_json("GET", url, token)
    except GitHubError as error:
        if "GitHub 404" in str(error):
            return None
        raise
    if isinstance(result, dict):
        sha = result.get("sha")
        return str(sha) if sha else None
    return None


def put_github_file(owner: str, repo: str, path: str, token: str, branch: str, content: str, message: str) -> None:
    put_github_file_bytes(owner, repo, path, token, branch, content.encode("utf-8"), message)


def put_github_file_bytes(owner: str, repo: str, path: str, token: str, branch: str, content: bytes, message: str) -> None:
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    encoded_path = urllib.parse.quote(path, safe="/")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/contents/{encoded_path}"
    data = {
        "message": message,
        "content": base64.b64encode(content).decode("ascii"),
        "branch": branch,
    }
    sha = get_github_file_sha(owner, repo, path, token, branch)
    if sha:
        data["sha"] = sha
    request_json("PUT", url, token, data)


def page_url(path: str) -> str:
    return urllib.parse.urljoin(PAGES_SITE_BASE, path)


def ffmpeg_command_options() -> dict:
    options = {
        "capture_output": True,
        "text": True,
        "errors": "replace",
        "timeout": 7200,
        "check": False,
    }
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    return options


def ffprobe_command_options() -> dict:
    options = {
        "capture_output": True,
        "text": True,
        "timeout": 60,
        "check": False,
    }
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    return options


@lru_cache(maxsize=96)
def _probe(path: Path, size: int, mtime: int) -> dict:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise GitHubError("Install ffprobe to read duration, dimensions and codecs.")
    result = subprocess.run([
        ffprobe, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate",
        "-of", "json", str(path),
    ], **ffprobe_command_options())
    try:
        info = json.loads(result.stdout)
        streams = info["streams"]
        video = next(s for s in streams if s.get("codec_type") == "video")
        duration = float(info["format"]["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError
        return {**video, "duration": duration,
                "audio": [s.get("codec_name") for s in streams if s.get("codec_type") == "audio"]}
    except (ValueError, KeyError, TypeError, StopIteration) as error:
        raise GitHubError(f"Could not read video details for {path.name}. Check the file and ffprobe.") from error


def probe_video(path: Path) -> dict:
    stat = path.stat()
    return _probe(path.resolve(), stat.st_size, stat.st_mtime_ns)


def get_video_duration_seconds(path: Path) -> float:
    return probe_video(path)["duration"]


def get_video_fps(path: Path) -> float | None:
    try:
        return float(Fraction(probe_video(path)["r_frame_rate"]))
    except (KeyError, ValueError, ZeroDivisionError):
        return None


def get_video_dimensions(path: Path) -> tuple[int, int] | None:
    info = probe_video(path)
    if info.get("width") and info.get("height"):
        return int(info["width"]), int(info["height"])
    return None


def browser_mp4(path: Path) -> bool:
    if path.suffix.lower() != ".mp4" or not shutil.which("ffprobe"):
        return False
    info = probe_video(path)
    return (info["codec_name"] == "h264" and info.get("pix_fmt") in {"yuv420p", "yuvj420p"}
            and all(codec == "aac" for codec in info["audio"]))


def make_thumbnail(form: UploadForm, folder: Path, log) -> Path | None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or (not form.auto_thumbnail and form.thumbnail_time is None):
        return None
    frame = folder / f"{form.video_id}-thumbnail.jpg"
    duration = form.original_duration or 0
    times = [form.thumbnail_time] if form.thumbnail_time is not None else [min(90, duration * .16), 0]
    for time_sec in dict.fromkeys(times):
        command = [ffmpeg, "-y", "-ss", str(time_sec), "-i", str(form.video_path),
                   "-an", "-frames:v", "1", "-vf", "scale=960:-1", "-q:v", "3", str(frame)]
        result = run_media(command, ffmpeg_command_options(), form.transfer)
        if not result.returncode and frame.is_file() and frame.stat().st_size:
            log(f"Generated a thumbnail at {time_sec:.1f} seconds.")
            return frame
    if form.thumbnail_time is not None:
        raise GitHubError("Could not extract the chosen thumbnail. Pick a different frame.")
    log("Warning: ffmpeg could not generate a thumbnail.")
    return None


def preview_frame(path: Path, second: float) -> bytes:
    width, height = get_video_dimensions(path) or (512, 288)
    scale = min(512 / width, 288 / height)
    command = [shutil.which("ffmpeg"), "-loglevel", "error", "-ss", str(second),
               "-i", str(path), "-an", "-frames:v", "1", "-vf",
               f"scale={int(width * scale)}:{int(height * scale)}",
               "-f", "image2pipe", "-vcodec", "png", "-"]
    options = ffmpeg_command_options()
    options.pop("errors", None)  # errors=... enables text mode even if text=False
    options.update(text=False, timeout=20)
    result = subprocess.run(command, **options)
    if result.returncode or not result.stdout:
        raise GitHubError("Could not load that frame. Try a different position.")
    return result.stdout


def even_dimension(value: float) -> int:
    return max(2, int(value) // 2 * 2)


def web_scale_filter(path: Path) -> str | None:
    dimensions = get_video_dimensions(path)
    if not dimensions:
        return None
    width, height = dimensions
    max_width = 1920
    max_height = 1080
    if width <= max_width and height <= max_height:
        return None
    scale = min(max_width / width, max_height / height)
    return f"scale={even_dimension(width * scale)}:{even_dimension(height * scale)}"


def pages_scale_filter(path: Path, video_kbps: int) -> str:
    dimensions = get_video_dimensions(path)
    if video_kbps < 500:
        max_width, max_height = 640, 360
    elif video_kbps < 900:
        max_width, max_height = 854, 480
    else:
        max_width, max_height = 1280, 720
    if not dimensions:
        return f"scale={max_width}:{max_height}"
    width, height = dimensions
    scale = min(1.0, max_width / width, max_height / height)
    return f"scale={even_dimension(width * scale)}:{even_dimension(height * scale)}"


def release_video_bitrate_kbps(path: Path) -> int:
    duration = get_video_duration_seconds(path)
    total_kbps = int((RELEASE_TARGET_BYTES * 8 / duration) / 1000)
    video_kbps = total_kbps - RELEASE_AUDIO_BITRATE_KBPS
    return max(RELEASE_MIN_VIDEO_BITRATE_KBPS, min(video_kbps, RELEASE_MAX_VIDEO_BITRATE_KBPS))


def compress_release_video(form: UploadForm, temp_dir: tempfile.TemporaryDirectory, log) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        raise GitHubError("Video is over 2 GiB. Install ffmpeg/ffprobe or choose a smaller file.")

    filters: list[str] = []
    scale_filter = web_scale_filter(form.video_path)
    if scale_filter:
        filters.append(scale_filter)
    fps = get_video_fps(form.video_path)
    if fps and fps > 60:
        filters.append("fps=60")

    output_path = Path(temp_dir.name) / f"{form.video_id}-compressed.mp4"
    base_video_kbps = release_video_bitrate_kbps(form.video_path)
    attempts = [base_video_kbps, max(RELEASE_MIN_VIDEO_BITRATE_KBPS, int(base_video_kbps * 0.72))]

    for index, video_kbps in enumerate(attempts, start=1):
        command = [
            ffmpeg,
            "-y",
            "-i",
            str(form.video_path),
        ]
        if filters:
            command.extend(["-vf", ",".join(filters)])
        command.extend([
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-b:v",
            f"{video_kbps}k",
            "-maxrate",
            f"{max(video_kbps, int(video_kbps * 1.4))}k",
            "-bufsize",
            f"{max(video_kbps * 2, 1600)}k",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-strict",
            "-2",
            "-b:a",
            f"{RELEASE_AUDIO_BITRATE_KBPS}k",
            "-movflags",
            "+faststart",
            str(output_path),
        ])

        log(f"Auto-compressing video for upload, pass {index}: target video bitrate {video_kbps} kbps.")
        result = run_media(command, ffmpeg_command_options(), form.transfer)
        if result.returncode != 0 or not output_path.is_file():
            detail = (result.stderr or result.stdout or "ffmpeg failed").strip()
            raise GitHubError(f"Auto-compression failed: {detail[-700:]}")

        output_size = output_path.stat().st_size
        log(f"Compressed video size: {format_size(output_size)}.")
        if output_size <= RELEASE_MAX_ASSET_BYTES:
            return output_path

    raise GitHubError("Auto-compression result is still over GitHub's 2 GiB release asset limit.")


def prepare_release_video(form: UploadForm, log) -> tuple[Path, tempfile.TemporaryDirectory | None]:
    size = form.video_path.stat().st_size
    if size <= RELEASE_MAX_ASSET_BYTES:
        return form.video_path, None
    if not form.auto_compress:
        raise GitHubError(f"Video is {format_size(size)}, which is over GitHub's 2 GiB release asset limit.")

    log(f"Video is {format_size(size)}, over GitHub's 2 GiB release asset limit.")
    temp_dir = tempfile.TemporaryDirectory(prefix="mytube-release-")
    try:
        return compress_release_video(form, temp_dir, log), temp_dir
    except Exception:
        temp_dir.cleanup()
        raise


def split_video_segments(form: UploadForm, temp_dir: tempfile.TemporaryDirectory, duration: float, log) -> list[UploadForm]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise GitHubError("ffmpeg is required to split videos over 20 minutes.")

    segment_count = max(1, int((duration + SEGMENT_SECONDS - 0.001) // SEGMENT_SECONDS))
    segment_forms: list[UploadForm] = []
    log(f"Video is {duration / 60:.1f} minutes; splitting into {segment_count} release parts.")

    for index in range(segment_count):
        start = index * SEGMENT_SECONDS
        segment_duration = min(SEGMENT_SECONDS, max(0.1, duration - start))
        output_path = Path(temp_dir.name) / f"{form.video_id}-part-{index + 1:03d}.mp4"
        copy_command = [
            ffmpeg,
            "-y",
            "-ss",
            f"{start:.3f}",
            "-i",
            str(form.video_path),
            "-t",
            f"{segment_duration:.3f}",
            "-c",
            "copy",
            "-avoid_negative_ts",
            "make_zero",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        log(f"Creating segment {index + 1}/{segment_count}: {segment_duration / 60:.1f} minutes.")
        result = run_media(copy_command, ffmpeg_command_options(), form.transfer)
        if result.returncode != 0 or not output_path.is_file() or output_path.stat().st_size <= 0:
            log(f"Fast segment copy failed for part {index + 1}; re-encoding that segment.")
            reencode_command = [
                ffmpeg,
                "-y",
                "-ss",
                f"{start:.3f}",
                "-i",
                str(form.video_path),
                "-t",
                f"{segment_duration:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-strict",
                "-2",
                "-b:a",
                "160k",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
            result = run_media(reencode_command, ffmpeg_command_options(), form.transfer)
        if result.returncode != 0 or not output_path.is_file() or output_path.stat().st_size <= 0:
            detail = (result.stderr or result.stdout or "ffmpeg failed").strip()
            raise GitHubError(f"Video splitting failed on segment {index + 1}: {detail[-700:]}")
        segment_forms.append(
            replace(
                form,
                video_path=output_path,
                segment_index=index + 1,
                segment_count=segment_count,
                segment_start=start,
                segment_duration=segment_duration,
                original_duration=duration,
            )
        )

    return segment_forms


def prepare_upload_forms(form: UploadForm, log) -> tuple[list[UploadForm], tempfile.TemporaryDirectory | None]:
    if not form.segment_long_videos and not shutil.which("ffprobe"):
        return [form], None
    duration = get_video_duration_seconds(form.video_path)
    if form.segment_long_videos and duration > SEGMENT_SECONDS:
        temp_dir = tempfile.TemporaryDirectory(prefix="mytube-segments-")
        try:
            return split_video_segments(form, temp_dir, duration, log), temp_dir
        except Exception:
            temp_dir.cleanup()
            raise
    return [replace(form, segment_duration=duration, original_duration=duration)], None


def create_discord_video_copy(form: UploadForm, log) -> bytes | None:
    ffmpeg = shutil.which("ffmpeg")
    path = form.video_path
    if path.stat().st_size <= PAGES_UPLOAD_VIDEO_BYTES and browser_mp4(path):
        w, height = get_video_dimensions(path) or (0, 0)
        fps = get_video_fps(path)
        if 0 < w <= 1280 and 0 < height <= 720 and fps and fps <= 30:
            log("Reusing web-ready MP4 without re-encoding.")
            return path.read_bytes()
    if not ffmpeg:
        if form.video_path.suffix.lower() == ".mp4" and form.video_path.stat().st_size <= PAGES_UPLOAD_VIDEO_BYTES:
            return form.video_path.read_bytes()
        log("Skipping Discord video copy: ffmpeg is not installed and the source is too large for a Pages media copy.")
        return None

    with tempfile.TemporaryDirectory(prefix="mytube-discord-") as temp_dir:
        output_path = Path(temp_dir) / f"{form.video_id}.mp4"
        duration = get_video_duration_seconds(form.video_path)
        target_bytes = PAGES_TARGET_VIDEO_BYTES
        total_kbps = int((target_bytes * 8 / max(duration, 1)) / 1000)
        video_kbps = max(
            PAGES_MIN_VIDEO_BITRATE_KBPS,
            min(PAGES_MAX_VIDEO_BITRATE_KBPS, total_kbps - PAGES_AUDIO_BITRATE_KBPS),
        )
        scale_filter = pages_scale_filter(form.video_path, video_kbps)
        command = [
            ffmpeg,
            "-y",
            "-i",
            str(form.video_path),
            "-vf",
            scale_filter,
            "-pix_fmt", "yuv420p",
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-b:v",
            f"{video_kbps}k",
            "-maxrate",
            f"{max(video_kbps, int(video_kbps * 1.25))}k",
            "-bufsize",
            f"{max(video_kbps * 2, 800)}k",
            "-c:a",
            "aac",
            "-strict",
            "-2",
            "-b:a",
            f"{PAGES_AUDIO_BITRATE_KBPS}k",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        log(f"Creating browser-safe video copy at about {video_kbps} kbps.")
        result = run_media(command, ffmpeg_command_options(), form.transfer)
        if result.returncode != 0 or not output_path.is_file():
            detail = (result.stderr or result.stdout or "ffmpeg failed").strip()
            log(f"Warning: could not create Discord video copy: {detail[-500:]}")
            return None
        if output_path.stat().st_size > PAGES_UPLOAD_VIDEO_BYTES:
            log("Warning: Discord video copy is too large to upload through the GitHub API; browser playback may not work until a Pages media copy is added.")
            return None
        return output_path.read_bytes()


def pages_media_filename(form: UploadForm) -> str:
    if form.segment_count > 1:
        return f"{form.video_id}-part-{form.segment_index:03d}.mp4"
    return f"{form.video_id}.mp4"


def publish_discord_video_copy(form: UploadForm, branch: str, log) -> str | None:
    video_bytes = create_discord_video_copy(form, log)
    if not video_bytes:
        return None

    filename = pages_media_filename(form)
    path = f"docs/media/{filename}"
    log(f"Publishing browser-safe video copy: {page_url(f'media/{filename}')}")
    put_github_file_bytes(
        PAGES_OWNER,
        PAGES_REPO,
        path,
        form.token,
        branch,
        video_bytes,
        f"Add Discord video copy for {form.video_id}",
    )
    return page_url(f"media/{filename}")


def generate_embed_page(form: UploadForm, video_url: str) -> str:
    video_url = html.escape(video_url, quote=True)
    title = html.escape(form.title, quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <style>
    html, body {{
      width: 100%;
      height: 100%;
      margin: 0;
      background: #000;
    }}
    video {{
      width: 100%;
      height: 100%;
      display: block;
      object-fit: contain;
      background: #000;
    }}
  </style>
</head>
<body>
  <video controls autoplay playsinline>
    <source src="{video_url}" type="video/mp4">
  </video>
</body>
</html>
"""


def format_share_date(release: dict) -> str:
    raw = str(release.get("published_at") or release.get("created_at") or "")
    if raw:
        try:
            parsed = time.strptime(raw[:19], "%Y-%m-%dT%H:%M:%S")
            return time.strftime("%b %d, %Y", parsed)
        except ValueError:
            pass
    return time.strftime("%b %d, %Y", time.gmtime())


def generate_share_page(form: UploadForm, release: dict, video_asset: dict, thumbnail_asset: dict | None, card_video_url: str) -> str:
    width,height = (720,1280) if form.content_type=="short" else (1280,720)
    if form.video_path.is_file() and shutil.which("ffprobe"):
        try:
            info = probe_video(form.video_path)
            width,height = int(info["width"]),int(info["height"])
            if height>720 or width>1280:
                scale = min(1280/width,720/height)
                width,height = max(2,round(width*scale/2)*2), max(2,round(height*scale/2)*2)
        except (GitHubError,KeyError,ValueError,TypeError,OSError):
            pass
    title = html.escape(form.title, quote=True)
    description = html.escape(form.description or f"Watch {form.title} from {CHANNEL['name']}.", quote=True)
    body_description = html.escape(form.description or "No description.", quote=False)
    video_id = html.escape(form.video_id, quote=True)
    uploaded = html.escape(format_share_date(release), quote=True)
    video_url = html.escape(card_video_url, quote=True)
    image_url = html.escape(
        str((thumbnail_asset or {}).get("browser_download_url") or PAGES_DEFAULT_IMAGE),
        quote=True,
    )
    share_url = html.escape(page_url(f"watch/{form.video_id}/"), quote=True)
    query_key = "short" if form.content_type == "short" else "video"
    app_url = html.escape(CHANNEL["site"] + f"?{query_key}={urllib.parse.quote(form.video_id, safe='')}", quote=True)
    embed_url = html.escape(page_url(f"embed/{form.video_id}/"), quote=True)

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} - {html.escape(CHANNEL["title"])}</title>
  <meta name="description" content="{description}">
  <link rel="canonical" href="{share_url}">
  <meta property="og:site_name" content="{html.escape(CHANNEL['title'], quote=True)}">
  <meta property="og:type" content="video.other">
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{description}">
  <meta property="og:url" content="{share_url}">
  <meta property="og:image" content="{image_url}">
  <meta property="og:video" content="{video_url}">
  <meta property="og:video:secure_url" content="{video_url}">
  <meta property="og:video:type" content="video/mp4">
  <meta property="og:video:width" content="{width}">
  <meta property="og:video:height" content="{height}">
  <meta name="twitter:card" content="player">
  <meta name="twitter:title" content="{title}">
  <meta name="twitter:description" content="{description}">
  <meta name="twitter:image" content="{image_url}">
  <meta name="twitter:player" content="{embed_url}">
  <meta name="twitter:player:width" content="{width}">
  <meta name="twitter:player:height" content="{height}">
  <style>
    :root {{
      color-scheme: dark;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #11130f;
      color: #f4f1e8;
    }}
    body {{
      max-width: 980px;
      margin: 0 auto;
      padding: 24px;
    }}
    video {{
      width: 100%;
      aspect-ratio: 16 / 9;
      display: block;
      border: 1px solid #f4f1e8;
      border-radius: 8px;
      background: #000;
    }}
    h1 {{
      margin: 18px 0 8px;
      font-size: clamp(1.7rem, 5vw, 3rem);
      letter-spacing: 0;
    }}
    p {{
      color: #b2aea3;
      line-height: 1.5;
    }}
    .actions {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      margin-top: 18px;
    }}
    a {{
      display: inline-flex;
      min-height: 38px;
      align-items: center;
      justify-content: center;
      border: 1px solid #f4f1e8;
      border-radius: 7px;
      padding: 0 12px;
      color: inherit;
      text-decoration: none;
      background: #1c201b;
      box-shadow: 2px 2px 0 #f4f1e8;
    }}
  </style>
</head>
<body>
  <video controls playsinline poster="{image_url}">
    <source src="{video_url}" type="video/mp4">
  </video>
  <h1>{title}</h1>
  <p>{body_description}</p>
  <p>Uploaded {uploaded}</p>
  <div class="actions">
    <a id="watch" href="{app_url}">Open in MyTube</a>
    <a href="{video_url}">Direct Video</a>
  </div>
  <script>
    if (window.top===window) location.replace(document.getElementById("watch").href);
  </script>
</body>
</html>
"""


def publish_share_pages(
    form: UploadForm,
    release: dict,
    video_asset: dict,
    thumbnail_asset: dict | None,
    log,
    branch: str | None = None,
    card_video_url: str | None = None,
) -> None:
    branch = branch or get_default_branch(PAGES_OWNER, PAGES_REPO, form.token)
    release_video_url = str(video_asset.get("browser_download_url") or "")
    card_video_url = card_video_url or publish_discord_video_copy(form, branch, log) or release_video_url
    share_path = f"docs/watch/{form.video_id}/index.html"
    embed_path = f"docs/embed/{form.video_id}/index.html"
    if form.thumbnail_path and form.thumbnail_path.is_file():
        try:
            from PIL import Image, ImageOps
            with Image.open(form.thumbnail_path) as original:
                img = ImageOps.exif_transpose(original)
                img.thumbnail((1280,1280),Image.Resampling.LANCZOS)
                preview = io.BytesIO()
                img.convert("RGB").save(preview,format="JPEG",quality=87)
            put_github_file_bytes(PAGES_OWNER,PAGES_REPO,f"docs/watch/{form.video_id}/preview.jpg",
                                  form.token,branch,preview.getvalue(),f"Add preview for {form.video_id}")
            thumbnail_asset = {"browser_download_url":page_url(f"watch/{form.video_id}/preview.jpg")}
        except (ImportError,GitHubError,OSError,ValueError) as error:
            log(f"Using the original thumbnail for sharing. {error}")
    message = f"Add share page for {form.video_id}"
    log(f"Publishing share card page: {page_url(f'watch/{form.video_id}/')}")
    put_github_file(
        PAGES_OWNER,
        PAGES_REPO,
        share_path,
        form.token,
        branch,
        generate_share_page(form, release, video_asset, thumbnail_asset, card_video_url),
        message,
    )
    put_github_file(
        PAGES_OWNER,
        PAGES_REPO,
        embed_path,
        form.token,
        branch,
        generate_embed_page(form, card_video_url),
        message,
    )


def ensure_comment_issue(form: UploadForm, release: dict, log) -> None:
    term = f"video:{form.video_id}"
    query = urllib.parse.quote(f'repo:{form.owner}/{form.repo} is:issue "{term}" in:title')
    search_url = f"{GITHUB_API}/search/issues?q={query}"
    result = request_json("GET", search_url, form.token)
    matches = [issue for issue in result.get("items", []) if issue.get("title") == term
               and issue.get("user", {}).get("login", "").lower() == form.owner.lower()]
    if matches:
        issue_url = matches[0].get("html_url")
        if issue_url:
            log(f"Comment thread exists: {issue_url}")
        return

    encoded_owner = urllib.parse.quote(form.owner, safe="")
    encoded_repo = urllib.parse.quote(form.repo, safe="")
    issue_url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/issues"
    body = (
        f"Comments for {page_url(f'watch/{form.video_id}/')}\n\n"
        f"Release: {release.get('html_url', '')}"
    )
    issue = request_json("POST", issue_url, form.token, {
        "title": f"video:{form.video_id}",
        "body": body,
    })
    if isinstance(issue, dict) and issue.get("html_url"):
        log(f"Created comment thread: {issue['html_url']}")


def parse_tag(tag_name: str, release_id: int | None = None) -> dict | None:
    if tag_name.startswith(TAG_PREFIX):
        rest = tag_name[len(TAG_PREFIX):]
    elif release_id in CHANNEL.get("legacyReleases", []) and "/v1/" in tag_name:
        rest = tag_name.split("/v1/", 1)[1]
    else:
        return None
    parts = rest.split("/")
    if len(parts) not in {2, 3} or parts[1] not in {"public", "hidden"}:
        return None
    segment_index = 1
    segment_count = 1
    if len(parts) == 3:
        match = re.fullmatch(r"part-(\d+)-of-(\d+)", parts[2])
        if not match:
            return None
        segment_index = int(match.group(1))
        segment_count = int(match.group(2))
        if segment_index < 1 or segment_count < 1 or segment_index > segment_count:
            return None
    return {
        "id": parts[0],
        "visibility": parts[1],
        "hidden": parts[1] == "hidden",
        "segment_index": segment_index,
        "segment_count": segment_count,
    }


def find_existing_releases(form: UploadForm, releases: list[dict]) -> list[dict]:
    matches: list[dict] = []
    for release in releases:
        parsed = parse_tag(release.get("tag_name", ""), release.get("id"))
        if parsed and parsed["id"] == form.video_id:
            matches.append(release)
    return matches


def metadata_body(form: UploadForm) -> str:
    metadata = {
        "id": form.video_id,
        "type": form.content_type,
        "hidden": form.hidden,
        "title": form.title,
        "description": form.description,
        "uploadedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "createdBy": APP_NAME,
        "scheduledAt": form.scheduled_at,
        "chapters": form.chapters or [],
        "captions": [{
            "assetName": form.captions_path.name,
            "label": form.captions_label or "Captions",
            "lang": form.captions_lang or "en",
        }] if form.captions_path else [],
        "segmentIndex": form.segment_index,
        "segmentCount": form.segment_count,
        "segmentStart": form.segment_start,
        "segmentDuration": form.segment_duration,
        "originalDuration": form.original_duration,
        "originalFirst": form.original_first,
    }
    # Keep compact captions same-origin for browsers that block release tracks.
    if form.captions_path and form.segment_index == 1 and form.captions_path.stat().st_size <= 40000:
        vtt = form.captions_path.read_text(encoding="utf-8-sig")
        if len(json.dumps(metadata)) + len(form.description) + len(json.dumps(vtt)) < 62000:
            metadata["captions"][0]["vtt"] = vtt
    compact = json.dumps(metadata, ensure_ascii=True, separators=(",", ":")).replace(">", "\\u003e")
    visible_description = form.description.strip()
    return f"<!-- mytube:{compact} -->\n\n{visible_description}"


def create_release(form: UploadForm, log, staging_tag: str | None = None) -> dict:
    encoded_owner = urllib.parse.quote(form.owner, safe="")
    encoded_repo = urllib.parse.quote(form.repo, safe="")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/releases"
    release_data = {
        "tag_name": staging_tag or form.tag_name,
        "name": form.title if form.segment_count == 1 else f"{form.title} (part {form.segment_index}/{form.segment_count})",
        "body": metadata_body(form),
        "draft": form.draft,
        "prerelease": False,
    }
    log(f"Creating release: {form.tag_name}")
    result = request_json("POST", url, form.token, release_data)
    if not isinstance(result, dict):
        raise GitHubError("GitHub did not return release details.")
    return result


def delete_release(owner: str, repo: str, token: str, release_id: int, log) -> None:
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/releases/{release_id}"
    log("Deleting existing release with the same video id.")
    request_json("DELETE", url, token)


def delete_git_ref(owner: str, repo: str, token: str, tag_name: str, log) -> None:
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    encoded_ref = urllib.parse.quote(f"tags/{tag_name}", safe="/")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/git/refs/{encoded_ref}"
    log("Deleting existing tag reference.")
    try:
        request_json("DELETE", url, token)
    except GitHubError as error:
        if "404" not in str(error):
            raise


def validate_files(form: UploadForm) -> None:
    if not form.video_path.is_file():
        raise GitHubError("Video file does not exist.")
    if form.video_path.stat().st_size <= 0:
        raise GitHubError("Video file is empty.")
    if form.video_path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise GitHubError("Choose a video file ending in mp4, webm, mov, m4v, ogv, or ogg.")
    if form.thumbnail_path and form.thumbnail_path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise GitHubError("Thumbnail must be jpg, jpeg, png, webp, or gif.")
    if form.thumbnail_path and (not form.thumbnail_path.is_file() or form.thumbnail_path.stat().st_size <= 0):
        raise GitHubError("Thumbnail file is missing or empty.")
    if form.captions_path and form.captions_path.suffix.lower() not in CAPTION_EXTENSIONS:
        raise GitHubError("Captions must be a WebVTT .vtt file.")
    if form.captions_path and (not form.captions_path.is_file() or form.captions_path.stat().st_size <= 0):
        raise GitHubError("Captions file is missing or empty.")
    if form.captions_path:
        with form.captions_path.open(encoding="utf-8-sig") as stream:
            if not stream.readline(128).strip().startswith("WEBVTT"):
                raise GitHubError("Captions must start with WEBVTT and use UTF-8.")


def prepare_preview(part: UploadForm, path: Path, log) -> Path | None:
    """Run in a single background encoder while the originals are being sent."""
    try:
        if part.original_first:
            return None
        data = create_discord_video_copy(part, log)
        if data:
            path.write_bytes(data)
            return path
    except (GitHubError, OSError, subprocess.SubprocessError) as error:
        log(f"Warning: no browser copy for part {part.segment_index}: {error}")
    return None


def publish_extras(uploaded, previews, log):
    first, release, asset, thumbnail = uploaded[0]
    card_url = asset["browser_download_url"]
    try:
        ensure_comment_issue(first, release, log)
    except (GitHubError, OSError) as error:
        log(f"Warning: could not create the comment thread: {error}")
    try:
        branch = get_default_branch(PAGES_OWNER, PAGES_REPO, first.token)
        # Contents writes must stay serial, since all of them advance the same branch.
        for (part, *_), preview in zip(uploaded, previews):
            path = preview.result()
            if not path:
                continue
            filename = pages_media_filename(part)
            try:
                log(f"Publishing browser copy {filename}")
                put_github_file_bytes(PAGES_OWNER, PAGES_REPO, f"docs/media/{filename}",
                                      first.token, branch, path.read_bytes(),
                                      f"Add browser copy for {part.video_id}")
                if part.segment_index == 1:
                    card_url = page_url(f"media/{filename}")
            except (GitHubError, OSError) as error:
                log(f"Warning: browser copy was not published: {error}")
        publish_share_pages(first, release, asset, thumbnail, log, branch, card_url)
        log("Discord share link (after Pages deploys) "+page_url(f"watch/{first.video_id}/"))
    except (GitHubError, OSError) as error:
        log(f"Warning: upload succeeded but share pages were not published: {error}")


def stage_and_publish(form, parts, existing, folder, log):
    transfer = form.transfer
    repo_url = f"{GITHUB_API}/repos/{urllib.parse.quote(form.owner, safe='')}/{urllib.parse.quote(form.repo, safe='')}"
    staged = []
    uploaded = []
    previews = []
    assets = [p.video_path for p in parts]
    assets += [path for path in (form.thumbnail_path, form.captions_path) if path]
    transfer.begin(assets)
    committing = False
    try:
        with ThreadPoolExecutor(max_workers=2) as uploads, ThreadPoolExecutor(max_workers=1) as encoder:
            jobs = []
            try:
                for part in parts:
                    transfer.check()
                    # A draft must not be visible to the scheduled publishing Action
                    # until every asset is present. Use unique, temporary draft tags.
                    tag = f"mytube-staging-{uuid.uuid4().hex}"
                    release = create_release(replace(part, draft=True, scheduled_at=None), log, tag)
                    api = f"{repo_url}/releases/{int(release['id'])}"
                    staged.append(api)
                    if not release.get("upload_url"):
                        raise GitHubError("GitHub did not provide an upload URL.")

                    def submit(path, url=release["upload_url"], api_url=api):
                        return uploads.submit(upload_asset, url, form.token, path, log, transfer, api_url)

                    video = submit(part.video_path)
                    thumbnail = captions = None
                    if part.segment_index == 1:
                        if form.thumbnail_path:
                            thumbnail = submit(form.thumbnail_path)
                        if form.captions_path:
                            captions = submit(form.captions_path)
                    jobs.append((part, release, video, thumbnail, captions))
                    if not form.draft:
                        target = folder / pages_media_filename(part)
                        previews.append(encoder.submit(prepare_preview, part, target, log))
                for part, release, video, thumbnail, captions in jobs:
                    if captions:
                        captions.result()
                    uploaded.append((part, release, video.result(), thumbnail.result() if thumbnail else None))
                for preview in previews:
                    preview.result()
                transfer.check()
            except Exception:
                transfer.stop.set()
                raise

        # No cancellation after the commit begins. Keep all successfully staged
        # files for manual recovery if GitHub fails during the final swap.
        committing = True
        log("Finalizing releases. All asset sizes verified.")
        for old in existing:
            delete_release(form.owner, form.repo, form.token, old["id"], log)
            delete_git_ref(form.owner, form.repo, form.token, old["tag_name"], log)
        for i in reversed(range(len(uploaded))):
            part, draft, asset, thumb = uploaded[i]
            published = request_json("PATCH", staged[i], form.token, {
                "tag_name": part.tag_name, "draft": form.draft, "body": metadata_body(part),
            })
            # Draft URLs can still contain the temporary tag. Use the
            # published release's canonical URLs for embeds and share cards.
            final = {a["id"]: a for a in published.get("assets", [])}
            asset = final.get(asset["id"], asset)
            if thumb:
                thumb = final.get(thumb["id"], thumb)
            uploaded[i] = (part, published, asset, thumb)
        if form.draft:
            log("Scheduled drafts are ready for the publishing Action.")
        else:
            publish_extras(uploaded, previews, log)
        return uploaded[0][1]
    except Exception:
        if committing:
            log("Finalization was interrupted. Check Releases before retrying: " + ", ".join(staged))
        else:
            for api in staged:
                try:
                    request_json("DELETE", api, form.token)
                except Exception as error:
                    log(f"Warning: could not remove staging draft {api}: {error}")
        raise


def upload_video(form: UploadForm, log, transfer: Transfer | None = None) -> dict:
    validate_files(form)
    transfer = transfer or Transfer()
    form = replace(form, transfer=transfer)
    transfer.check()
    initialize_empty_repository(form.owner, form.repo, form.token, log)
    existing = find_existing_releases(form, get_releases(form.owner, form.repo, form.token))
    if existing and not form.replace_existing:
        raise GitHubError("This ID already exists. Choose a new ID or enable replacement.")
    if existing and form.draft:
        raise GitHubError("Choose a new ID for a scheduled upload to keep the current video live.")

    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="mytube-upload-")))
        if not form.thumbnail_path and (form.auto_thumbnail or form.thumbnail_time is not None):
            duration = get_video_duration_seconds(form.video_path) if shutil.which("ffprobe") else 0
            thumbnail = make_thumbnail(replace(form, original_duration=duration), folder, log)
            form = replace(form, thumbnail_path=thumbnail)
        parts, segments = prepare_upload_forms(form, log)
        if segments:
            stack.callback(segments.cleanup)
        prepared = []
        for part in parts:
            transfer.check()
            path, compressed = prepare_release_video(part, log)
            if compressed:
                stack.callback(compressed.cleanup)
            original_first = form.draft or (form.quick_publish and browser_mp4(path))
            if original_first and not form.draft:
                log("Quick publish: using the compatible release MP4 directly.")
            elif form.quick_publish and not form.draft:
                log("Creating a browser copy for this format.")
            part = replace(part, video_path=path, original_first=original_first,
                           captions_path=form.captions_path if part.segment_index == 1 else None,
                           thumbnail_path=form.thumbnail_path if part.segment_index == 1 else None)
            if len(metadata_body(part)) > 65000:
                raise GitHubError("Description and chapters are too long. Shorten them before publishing.")
            prepared.append(part)
        release = stage_and_publish(form, prepared, existing, folder, log)

    log("Upload complete.")
    return release


def load_config() -> dict:
    return {"owner":DEFAULT_OWNER, "repo":DEFAULT_REPO}


class MyTubeUploader:
    def __init__(self, default_content_type: str = "video", scheduled_mode: bool = False) -> None:
        self.scheduled_mode = scheduled_mode
        self.root = Tk()
        self.root.title(("MyTube Scheduled Upload" if scheduled_mode else APP_NAME) + " | " + CHANNEL["title"])
        self.root.minsize(840, 605)
        self.root.geometry("960x660")

        config = load_config()
        self.owner = StringVar(value=config.get("owner", DEFAULT_OWNER))
        self.repo = StringVar(value=config.get("repo", DEFAULT_REPO))
        self.token = StringVar(value=os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN", ""))
        self.content_type = StringVar(value=default_content_type)
        self.video_path = StringVar(value="")
        self.thumbnail_path = StringVar(value="")
        self.captions_path = StringVar(value="")
        self.captions_label = StringVar(value="English")
        self.captions_lang = StringVar(value="en")
        self.video_id = StringVar(value="")
        self.title = StringVar(value="")
        self.hidden = BooleanVar(value=False)
        self.replace_existing = BooleanVar(value=False)
        self.auto_compress = BooleanVar(value=True)
        self.segment_long_videos = BooleanVar(value=True)
        self.scheduled_at = StringVar(value="")
        self.status = StringVar(value="Ready")

        self.build_ui()
        for variable in (self.thumbnail_time, self.thumbnail_path, self.video_path):
            variable.trace_add("write", self.update_file_info)
        if not self.token.get():
            threading.Thread(target=self.find_token, daemon=True).start()

    def find_token(self):
        token = get_default_token()
        if token:
            self.root.after(0, lambda: self.token.set(token) if not self.token.get() else None)

    def build_ui(self) -> None:
        self.jobs = {}
        self.selected = None
        self.busy = False
        self.cancel_requested = threading.Event()
        self.active_transfer = None
        self.quick_publish = BooleanVar(value=False)
        self.auto_thumbnail = BooleanVar(value=True)
        self.thumbnail_time = StringVar()
        self.transfer_text = StringVar()
        self.file_info = StringVar(value="Add one or more videos to get started.")
        self.defaults = {
            "title": "", "video_id": "", "video_path": "", "thumbnail_path": "",
            "captions_path": "", "captions_label": "English", "captions_lang": "en",
            "content_type": self.content_type.get(), "hidden": False, "replace_existing": False,
            "scheduled_at": "", "thumbnail_time": "",
        }
        root = self.root
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        style = ttk.Style(root)
        style.configure("Treeview", rowheight=29)
        style.configure("TNotebook.Tab", padding=(11, 6))
        top = ttk.Frame(root, padding=(16, 12))
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="MyTube", font=("Segoe UI", 17, "bold")).pack(side="left")
        subtitle = "Scheduled uploads" if self.scheduled_mode else "Uploader"
        ttk.Label(top, text=subtitle, font=("Segoe UI", 12)).pack(side="left", padx=10)
        self.add_button = ttk.Button(top, text="+  Add videos", command=self.choose_video)
        self.add_button.pack(side="right", ipadx=12, ipady=4)
        ttk.Button(top, text="Channel setup", command=self.open_setup).pack(side="right",ipady=4)
        ttk.Button(top, text="Channel pictures", command=self.open_pictures).pack(side="right", padx=10, ipady=4)
        main = ttk.Frame(root, padding=(16, 0))
        main.grid(row=1, column=0, sticky="nsew")
        main.columnconfigure(1, weight=1)
        main.rowconfigure(0, weight=1)
        left = ttk.Frame(main)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        left.rowconfigure(0, weight=1)
        self.queue = ttk.Treeview(left, columns=("status",), selectmode="browse", height=9)
        self.queue.heading("#0", text="Upload queue", anchor="w")
        self.queue.heading("status", text="Status", anchor="w")
        self.queue.column("#0", width=165, minwidth=75)
        self.queue.column("status", width=84, minwidth=65)
        self.queue.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.queue.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.queue.configure(yscrollcommand=scroll.set)
        self.queue.bind("<<TreeviewSelect>>", self.select_job)
        row = ttk.Frame(left)
        row.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.remove_button = ttk.Button(row, text="Remove", command=self.remove_job)
        self.remove_button.pack(side="left")
        ttk.Button(row, text="Copy share link", command=self.copy_link).pack(side="right")
        self.tabs = ttk.Notebook(main)
        self.tabs.grid(row=0, column=1, sticky="nsew")
        self.edit_tabs = []
        def tab(title):
            pane = ttk.Frame(self.tabs, padding=12)
            pane.columnconfigure(1, weight=1)
            self.tabs.add(pane, text=title)
            return pane

        def field(pane, index, label, variable, browse=None, secret=False):
            ttk.Label(pane, text=label).grid(row=index, column=0, sticky="w", pady=5)
            line = ttk.Frame(pane)
            line.grid(row=index, column=1, sticky="ew", padx=(10, 0), pady=5)
            line.columnconfigure(0, weight=1)
            ttk.Entry(line, textvariable=variable, width=22, show="*" if secret else "").grid(row=0, column=0, sticky="ew", ipady=2)
            if browse:
                def clear():
                    variable.set("")
                    if variable is self.thumbnail_path:
                        self.thumbnail_time.set("")
                if variable is self.thumbnail_path:
                    ttk.Button(line,text="Pick frame",command=self.pick_frame).grid(row=0,column=1,padx=(5,0))
                ttk.Button(line, text="Browse", command=browse).grid(row=0, column=2, padx=(5, 0))
                ttk.Button(line, text="Clear", width=6, command=clear).grid(row=0, column=3, padx=(5, 0))

        def hint(pane, index, text):
            ttk.Label(pane, text=text, wraplength=440, foreground="#555555").grid(
                row=index, column=0, columnspan=2, sticky="w", pady=7)

        details = tab("Details")
        field(details, 0, "File", self.video_path)
        field(details, 1, "Title", self.title)
        field(details, 2, "Video ID", self.video_id)
        self.add_label(details, "Section", 3)
        ttk.Combobox(details, textvariable=self.content_type, values=("video","short"), state="readonly").grid(
            row=3, column=1, sticky="ew", padx=(10, 0), pady=4)
        self.add_label(details, "Description", 4)
        self.description = self.build_text(details, 4, 5)
        details.rowconfigure(4, weight=1)
        field(details, 5, "Thumbnail", self.thumbnail_path, self.choose_thumbnail)
        options = ttk.Frame(details)
        options.grid(row=6, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Checkbutton(options, text="Unlisted (anyone with the link)", variable=self.hidden).pack(side="left")
        if not self.scheduled_mode:
            ttk.Checkbutton(options, text="Replace existing ID", variable=self.replace_existing).pack(side="left", padx=12)
        else:
            field(details, 7, "Publish at", self.scheduled_at)
            hint(details, 8, "Local time in YYYY-MM-DD HH:MM format")
        ttk.Label(details, textvariable=self.file_info, wraplength=440).grid(row=9, column=0, columnspan=2, sticky="w", pady=4)

        extras = tab("Captions & chapters")
        field(extras, 0, "WebVTT", self.captions_path, self.choose_captions)
        field(extras, 1, "Caption label", self.captions_label)
        field(extras, 2, "Language", self.captions_lang)
        self.add_label(extras, "Chapters", 3)
        self.chapters = self.build_text(extras, 3, 7)
        hint(extras, 4, "Enter a timestamp and chapter title on each line, e.g. 0:00 Intro")

        settings = tab("Settings")
        field(settings, 0, "Owner", self.owner)
        field(settings, 1, "Repository", self.repo)
        field(settings, 2, "GitHub token", self.token, secret=True)
        hint(settings, 3, "Settings apply to the whole queue. The token is never saved by MyTube.")
        for index, (variable, label) in enumerate([
            (self.auto_thumbnail, "Generate missing thumbnails from the video"),
            (self.segment_long_videos, "Split videos longer than 20 minutes"),
            (self.auto_compress, "Compress parts over the release size limit"),
            (self.quick_publish, "Quick publish compatible MP4 files"),
        ], start=4):
            if self.scheduled_mode and variable is self.quick_publish:
                continue
            ttk.Checkbutton(settings, text=label, variable=variable).grid(row=index, column=0, columnspan=2, sticky="w", pady=5)
        hint(settings, 8, "Scheduled drafts use release playback without public Pages copies." if self.scheduled_mode else
             "Quick publish skips the smaller Pages video. Viewers stream the full release and Discord playback may be unavailable.")
        self.activity = tab("Activity")
        self.activity.columnconfigure(0, weight=1)
        self.activity.rowconfigure(0, weight=1)
        self.log_box = ScrolledText(self.activity, width=30, height=8, wrap="word", state="disabled")
        self.log_box.grid(row=0, column=0, sticky="nsew")
        self.edit_tabs = [details, extras, settings]

        foot = ttk.Frame(root, padding=(16, 12))
        foot.grid(row=2, column=0, sticky="ew")
        foot.columnconfigure(0, weight=1)
        ttk.Label(foot, textvariable=self.status, width=1, anchor="w").grid(row=0, column=0, sticky="ew")
        self.progress = ttk.Progressbar(foot, maximum=100)
        self.progress.grid(row=1, column=0, sticky="ew", pady=5)
        ttk.Label(foot, textvariable=self.transfer_text).grid(row=2, column=0, sticky="w")
        self.cancel_button = ttk.Button(foot, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_button.grid(row=0, column=1, rowspan=3, padx=10, ipady=6)
        self.upload_button = ttk.Button(foot, text="Schedule queue" if self.scheduled_mode else "Upload queue", command=self.start_upload)
        self.upload_button.grid(row=0, column=2, rowspan=3, ipady=6, ipadx=8)
        root.bind("<Control-o>", lambda event:self.choose_video() if not self.busy else None)

    def open_setup(self):
        import sys
        subprocess.Popen([sys.executable, str(Path(__file__).with_name("setup_channel.py"))],
                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))

    def open_pictures(self):
        if not DEFAULT_OWNER:
            messagebox.showinfo(APP_NAME,"Run setup_channel.py to create your channel first.")
            return
        try:
            from channel_art import PictureEditor
        except ModuleNotFoundError as error:
            if error.name != "PIL":
                raise
            messagebox.showerror(APP_NAME, "Channel pictures needs Pillow. Install with python -m pip install Pillow")
            return
        PictureEditor(self.root, self.token.get())

    def close(self):
        if self.busy:
            self.cancel()
            self.append_log("Please wait for the current request to finish before closing.")
        else:
            self.root.destroy()

    def add_files(self, paths):
        if self.busy or not paths:
            return
        self.stash()
        ids = []
        for filename in paths:
            path = Path(filename)
            title = path.stem.replace("_", " ").replace("-", " ").strip()
            key = self.queue.insert("", "end", text=title, values=("Ready",))
            self.jobs[key] = {**self.defaults, "title": title, "video_id": automatic_video_id(title),
                              "video_path": str(path), "description": "", "chapters": ""}
            ids.append(key)
        self.show_job(ids[0])
        self.tabs.select(0)

    def stash(self):
        if self.selected not in self.jobs or self.busy:
            return
        record = self.jobs[self.selected]
        for name in self.defaults:
            record[name] = getattr(self,name).get()
        for name in ("description", "chapters"):
            record[name] = getattr(self,name).get("1.0","end-1c")
        self.queue.item(self.selected, text=record["title"] or "Untitled")

    def show_job(self, key):
        self.selected = key
        record = self.jobs.get(key, self.defaults)
        for name in self.defaults:
            getattr(self,name).set(record[name])
        for name in ("description", "chapters"):
            box = getattr(self,name)
            box.delete("1.0","end")
            box.insert("1.0",record.get(name,""))
            box.edit_reset()
        if key:
            self.queue.selection_set(key)
            self.queue.see(key)

    def update_file_info(self, *args):
        path = Path(self.video_path.get())
        try:
            if not path.is_file():
                self.file_info.set("Add videos to the queue.")
                return
            info = f"{path.name}   /   {format_size(path.stat().st_size)}"
        except (ValueError, OSError):
            self.file_info.set("Choose a video file.")
            return
        if self.thumbnail_time.get() and not self.thumbnail_path.get():
            info += f"   /   Thumbnail at {float(self.thumbnail_time.get()):.2f}s"
        self.file_info.set(info)

    def select_job(self, event=None):
        selection = self.queue.selection()
        if not selection or selection[0] == self.selected or self.busy:
            return
        self.stash()
        self.show_job(selection[0])

    def remove_job(self):
        if self.selected and not self.busy:
            self.queue.delete(self.selected)
            del self.jobs[self.selected]
            self.show_job(next(iter(self.jobs), None))

    def copy_link(self):
        if not self.selected:
            return
        self.stash()
        key = self.queue.selection()[0] if self.queue.selection() else self.selected
        data = self.jobs[key]
        video_id = automatic_video_id(data["video_id"],data["title"])
        self.root.clipboard_clear()
        self.root.clipboard_append(CHANNEL["site"] + f"?{data['content_type']}={video_id}" if self.scheduled_mode
                                   else page_url(f"watch/{video_id}/"))
        self.status.set("Link copied. The share preview is ready after GitHub Pages deploys.")

    def choose_video(self):
        paths = filedialog.askopenfilenames(title="Add videos", filetypes=[
            ("Video files", "*.mp4 *.webm *.mov *.m4v *.ogv *.ogg"), ("All files", "*.*")])
        self.add_files(paths)

    def pick_frame(self):
        path = Path(self.video_path.get())
        if not path.is_file() or not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            messagebox.showerror(APP_NAME, "Choose a video and make sure ffmpeg and ffprobe are available.")
            return
        try:
            duration = get_video_duration_seconds(path)
        except GitHubError as error:
            messagebox.showerror(APP_NAME, str(error))
            return
        dialog = Toplevel(self.root)
        dialog.title("Choose a thumbnail")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        box = ttk.Frame(dialog, padding=14)
        box.pack()
        preview = ttk.Frame(box, width=512, height=288)
        preview.pack()
        image = ttk.Label(preview, text="Loading frame…")
        image.place(relx=.5, rely=.5, anchor="center")
        position = StringVar()
        slider = ttk.Scale(box, from_=0, to=max(0.001, duration-.06), length=512)
        slider.pack(pady=10)
        slider.set(float(self.thumbnail_time.get() or min(duration*.16, 90)))
        ttk.Label(box, textvariable=position).pack(side="left")
        def use_frame():
            self.thumbnail_path.set("")
            self.thumbnail_time.set(f"{slider.get():.3f}")
            dialog.destroy()
        use = ttk.Button(box, text="Use this frame", command=use_frame, state="disabled")
        use.pack(side="right")
        ttk.Button(box, text="Cancel", command=dialog.destroy).pack(side="right", padx=8)
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        # Allow only one decoder at a time. Coalesce seeks during dragging.
        pending = None
        running = False

        def show(second, data, error):
            nonlocal running
            running = False
            if not dialog.winfo_exists():
                return
            if second != slider.get():
                schedule()
                return
            if error:
                image.configure(image="", text=error)
                return
            image.photo = PhotoImage(master=dialog, data=data)
            image.configure(image=image.photo, text="")
            use.configure(state="normal")

        def fetch(second):
            try:
                frame = preview_frame(path, second)
                self.root.after(0, show, second, frame, None)
            except (OSError, GitHubError, subprocess.SubprocessError) as error:
                self.root.after(0, show, second, None, str(error))

        def launch():
            nonlocal running, pending
            pending = None
            if not running:
                running = True
                threading.Thread(target=fetch, args=(slider.get(),), daemon=True).start()

        def schedule(*args):
            nonlocal pending
            position.set(f"{slider.get():.2f}s  /  {duration:.2f}s")
            use.configure(state="disabled")
            if pending:
                dialog.after_cancel(pending)
            pending = dialog.after(160, launch)

        slider.configure(command=schedule)
        schedule()

    def add_label(self, frame: ttk.Frame, text: str, row: int) -> None:
        ttk.Label(frame, text=text).grid(row=row, column=0, sticky="w", pady=4)

    def build_text(self, frame: ttk.Frame, row: int, height: int = 6):
        text = __import__("tkinter").Text(frame, height=height, width=30, wrap="word", undo=True, font=("Segoe UI", 10))
        text.grid(row=row, column=1, sticky="nsew", padx=(8, 0), pady=4)
        frame.rowconfigure(row, weight=1 if height > 6 else 0)
        return text

    def choose_thumbnail(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose thumbnail",
            filetypes=[
                ("Image files", "*.jpg *.jpeg *.png *.webp *.gif"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.thumbnail_path.set(path)
            self.thumbnail_time.set("")

    def choose_captions(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose WebVTT captions",
            filetypes=[
                ("WebVTT captions", "*.vtt"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.captions_path.set(path)

    def slugify_id(self) -> None:
        self.video_id.set(normalize_video_id(self.video_id.get()))

    def log(self, message: str) -> None:
        self.root.after(0, self.append_log, message)

    def append_log(self, message: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"{message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self.status.set(message)

    def start_upload(self) -> None:
        if self.busy:
            return
        if not self.jobs:
            if not self.video_path.get():
                self.choose_video()
                return
            self.selected = self.queue.insert("", "end", text=self.title.get(), values=("Ready",))
            self.jobs[self.selected] = {}
            self.queue.selection_set(self.selected)
        self.stash()
        batch = []
        seen = set()
        try:
            for key in self.jobs:
                if self.queue.set(key,"status") == "Done":
                    continue
                self.show_job(key)
                form = self.read_form()
                validate_files(form)
                self.jobs[key]["video_id"] = form.video_id
                if form.video_id in seen:
                    raise ValueError(f"Two queued videos have the same ID: {form.video_id}")
                seen.add(form.video_id)
                batch.append((key, form))
        except (ValueError, GitHubError, OSError) as error:
            self.tabs.select(2 if not self.token.get().strip() else 0)
            messagebox.showerror(APP_NAME, str(error))
            return
        if not batch:
            self.status.set("All uploads finished. Add more videos to continue.")
            return
        replacements = [form.video_id for _,form in batch if form.replace_existing]
        if replacements and not messagebox.askyesno(APP_NAME, "Replace existing releases for these IDs?\n" + "\n".join(replacements)):
            return
        self.cancel_requested.clear()
        self.tabs.select(self.activity)
        self.set_busy(True)
        for key, _ in batch:
            self.queue.set(key, "status", "Queued")
        threading.Thread(target=self.upload_worker, args=(batch,), daemon=True).start()

    def set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for tab in self.edit_tabs:
            self.tabs.tab(tab, state=state)
        for button in (self.upload_button,self.add_button,self.remove_button):
            button.configure(state=state)
        self.cancel_button.configure(state="normal" if busy else "disabled")

    def cancel(self):
        self.cancel_requested.set()
        if self.active_transfer:
            self.active_transfer.stop.set()
        self.cancel_button.configure(state="disabled")
        self.append_log("Stopping after the current request. Finalizing releases will finish first.")

    def show_progress(self, sent, total, rate):
        percent = sent * 100 / max(1,total)
        eta = int((total-sent)/max(1,rate))
        self.progress["value"] = percent
        self.transfer_text.set(f"Release assets   {percent:.0f}%    {format_size(sent)} / {format_size(total)}    "
                               f"{format_size(rate)}/s    {eta//60}:{eta%60:02d} left")

    def begin_job(self, key, message):
        self.queue.selection_set(key)
        self.queue.see(key)
        self.queue.set(key, "status", "Uploading")
        self.progress["value"] = 0
        self.transfer_text.set("Preparing files...")
        self.append_log(message)

    def finish_batch(self, summary):
        self.set_busy(False)
        self.append_log(summary)
        self.transfer_text.set("")
        self.select_job()

    def read_form(self) -> UploadForm:
        owner = self.owner.get().strip()
        repo = self.repo.get().strip()
        token = self.token.get().strip()
        video_path = Path(self.video_path.get().strip())
        thumbnail_raw = self.thumbnail_path.get().strip()
        thumbnail_path = Path(thumbnail_raw) if thumbnail_raw else None
        captions_raw = self.captions_path.get().strip()
        captions_path = Path(captions_raw) if captions_raw else None
        title = self.title.get().strip()
        description = self.description.get("1.0", "end").strip()
        video_id = automatic_video_id(self.video_id.get(), title, video_path.stem)
        content_type = self.content_type.get().strip() or "video"
        chapters = parse_chapters_text(self.chapters.get("1.0", "end"))
        scheduled_at = parse_local_datetime_to_utc(self.scheduled_at.get()) if self.scheduled_mode else None

        check_target(owner,repo)
        if not owner:
            raise ValueError("Owner is required.")
        if not repo:
            raise ValueError("Repo is required.")
        if not token:
            raise ValueError(
                "Token is required. Paste one here, set GITHUB_TOKEN/GH_TOKEN, "
                "install/sign into GitHub CLI, or sign into Git's GitHub credential helper."
            )
        if not video_path.is_file():
            raise ValueError("Choose a video file that exists.")
        if thumbnail_path and not thumbnail_path.is_file():
            raise ValueError("Thumbnail file does not exist.")
        if captions_path and not captions_path.is_file():
            raise ValueError("Captions file does not exist.")
        if content_type not in {"video", "short"}:
            raise ValueError("Section must be video or short.")
        if not title:
            raise ValueError("Title is required.")
        if self.scheduled_mode and scheduled_at:
            scheduled_time = datetime.strptime(scheduled_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if scheduled_time <= datetime.now(timezone.utc):
                raise ValueError("Scheduled publish time must be in the future.")

        self.video_id.set(video_id)
        return UploadForm(
            owner=owner,
            repo=repo,
            token=token,
            video_path=video_path,
            thumbnail_path=thumbnail_path,
            video_id=video_id,
            title=title,
            description=description,
            hidden=self.hidden.get(),
            replace_existing=self.replace_existing.get(),
            auto_compress=self.auto_compress.get(),
            segment_long_videos=self.segment_long_videos.get(),
            content_type=content_type,
            chapters=chapters,
            captions_path=captions_path,
            captions_label=self.captions_label.get().strip() or "English",
            captions_lang=self.captions_lang.get().strip() or "en",
            scheduled_at=scheduled_at,
            draft=self.scheduled_mode,
            auto_thumbnail=self.auto_thumbnail.get(),
            thumbnail_time=float(self.thumbnail_time.get()) if self.thumbnail_time.get() and not thumbnail_path else None,
            quick_publish=self.quick_publish.get(),
        )

    def upload_worker(self, batch) -> None:
        completed = failed = 0
        for index, (key, form) in enumerate(batch, 1):
            def progress(sent, total, rate):
                self.root.after(0, self.show_progress, sent, total, rate)

            self.active_transfer = Transfer(progress)
            if self.cancel_requested.is_set():
                self.root.after(0, self.queue.set, key, "status", "Ready")
                continue
            self.root.after(0, self.begin_job, key, f"[{index}/{len(batch)}] {form.title}")
            try:
                release = upload_video(form, self.log, self.active_transfer)
                self.log(release.get("html_url", "Release created."))
                completed += 1
                status = "Done"
            except Cancelled as error:
                status = "Cancelled"
                self.log(str(error))
            except Exception as error:
                failed += 1
                self.log(f"Error for {form.title}: {error}")
                status = "Failed"
            self.root.after(0, self.queue.set, key, "status", status)
        self.active_transfer = None
        summary = f"{completed} completed, {failed} failed."
        if self.cancel_requested.is_set():
            summary += " Queue stopped."
        self.root.after(0, self.finish_batch, summary)

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    MyTubeUploader().run()
