import json
import re
import threading
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from tkinter import BooleanVar, StringVar, Tk, messagebox
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from upload_videos import (
    CHANNEL,
    DEFAULT_OWNER,
    DEFAULT_REPO,
    GITHUB_API,
    GitHubError,
    PAGES_OWNER,
    PAGES_REPO,
    TAG_PREFIX,
    UploadForm,
    delete_git_ref,
    delete_release,
    ensure_comment_issue,
    generate_embed_page,
    generate_share_page,
    get_default_branch,
    get_default_token,
    get_github_file_sha,
    get_releases,
    load_config,
    page_url,
    parse_tag,
    put_github_file,
    request_json,
    check_target,
)


APP_NAME = "MyTube Manager"


@dataclass
class ReleasePart:
    release: dict
    metadata: dict
    video_id: str
    title: str
    description: str
    hidden: bool
    segment_index: int
    segment_count: int
    segment_start: float
    segment_duration: float | None
    original_duration: float | None
    uploaded_at: str
    tag_name: str
    release_id: int
    release_url: str
    video_asset: dict | None
    thumbnail_asset: dict | None


@dataclass
class VideoRecord:
    video_id: str
    title: str
    description: str
    hidden: bool
    uploaded_at: str
    parts: list[ReleasePart]

    @property
    def first_part(self) -> ReleasePart:
        return sorted(self.parts, key=lambda part: part.segment_index)[0]

    @property
    def part_count(self) -> int:
        return max(max((part.segment_count for part in self.parts), default=1), len(self.parts))


def parse_metadata(body: str | None) -> dict:
    if not body:
        return {}
    match = re.search(r"<!--\s*[a-zA-Z]+tube:\s*(\{[\s\S]*?\})\s*-->", body)
    if not match:
        return {}
    try:
        parsed = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def visible_description(body: str | None) -> str:
    return re.sub(r"<!--\s*[a-zA-Z]+tube:\s*\{[\s\S]*?\}\s*-->", "", body or "").strip()


def clean_release_title(name: str, fallback: str) -> str:
    cleaned = re.sub(r"\s+\(part \d+/\d+\)\s*$", "", name or "").strip()
    return cleaned or fallback


def pick_assets(release: dict) -> tuple[dict | None, dict | None]:
    video_asset = None
    thumbnail_asset = None
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "").lower()
        content_type = str(asset.get("content_type") or "").lower()
        if not video_asset and (content_type.startswith("video/") or name.endswith((".mp4", ".webm", ".mov", ".m4v", ".ogv", ".ogg"))):
            video_asset = asset
        if not thumbnail_asset and name.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
            thumbnail_asset = asset
    return video_asset, thumbnail_asset


def release_to_part(release: dict) -> ReleasePart | None:
    parsed = parse_tag(str(release.get("tag_name") or ""), release.get("id"))
    if not parsed:
        return None

    metadata = parse_metadata(release.get("body"))
    video_asset, thumbnail_asset = pick_assets(release)
    video_id = str(metadata.get("id") or parsed["id"])
    title = str(metadata.get("title") or clean_release_title(str(release.get("name") or ""), video_id))
    description = str(metadata.get("description") if metadata.get("description") is not None else visible_description(release.get("body")))
    hidden = metadata.get("hidden") if isinstance(metadata.get("hidden"), bool) else parsed["hidden"]

    return ReleasePart(
        release=release,
        metadata=metadata,
        video_id=video_id,
        title=title,
        description=description,
        hidden=bool(hidden),
        segment_index=int(metadata.get("segmentIndex") or parsed["segment_index"] or 1),
        segment_count=int(metadata.get("segmentCount") or parsed["segment_count"] or 1),
        segment_start=float(metadata.get("segmentStart") or 0),
        segment_duration=float(metadata["segmentDuration"]) if metadata.get("segmentDuration") is not None else None,
        original_duration=float(metadata["originalDuration"]) if metadata.get("originalDuration") is not None else None,
        uploaded_at=str(metadata.get("uploadedAt") or release.get("published_at") or release.get("created_at") or ""),
        tag_name=str(release.get("tag_name") or ""),
        release_id=int(release["id"]),
        release_url=str(release.get("html_url") or ""),
        video_asset=video_asset,
        thumbnail_asset=thumbnail_asset,
    )


def group_releases(releases: list[dict]) -> list[VideoRecord]:
    grouped: dict[str, list[ReleasePart]] = {}
    for release in releases:
        part = release_to_part(release)
        if part:
            grouped.setdefault(part.video_id, []).append(part)

    videos: list[VideoRecord] = []
    for video_id, parts in grouped.items():
        parts.sort(key=lambda part: part.segment_index)
        first = parts[0]
        videos.append(
            VideoRecord(
                video_id=video_id,
                title=first.title,
                description=first.description,
                hidden=first.hidden,
                uploaded_at=first.uploaded_at,
                parts=parts,
            )
        )
    videos.sort(key=lambda video: video.uploaded_at, reverse=True)
    return videos


def display_date(value: str) -> str:
    return value[:10] if value else ""


def tag_for(video_id: str, hidden: bool, segment_index: int, segment_count: int) -> str:
    visibility = "hidden" if hidden else "public"
    if segment_count > 1:
        return f"{TAG_PREFIX}{video_id}/{visibility}/part-{segment_index:03d}-of-{segment_count:03d}"
    return f"{TAG_PREFIX}{video_id}/{visibility}"


def release_name_for(title: str, segment_index: int, segment_count: int) -> str:
    if segment_count > 1:
        return f"{title} (part {segment_index}/{segment_count})"
    return title


def body_for_part(part: ReleasePart, title: str, description: str, hidden: bool) -> str:
    metadata = dict(part.metadata)
    metadata.update(
        {
            "id": part.video_id,
            "hidden": hidden,
            "title": title,
            "description": description,
            "uploadedAt": metadata.get("uploadedAt") or part.uploaded_at,
            "createdBy": metadata.get("createdBy") or APP_NAME,
            "segmentIndex": part.segment_index,
            "segmentCount": part.segment_count,
            "segmentStart": part.segment_start,
            "segmentDuration": part.segment_duration,
            "originalDuration": part.original_duration,
        }
    )
    compact = json.dumps(metadata, ensure_ascii=True, separators=(",", ":")).replace(">", "\\u003e")
    return f"<!-- mytube:{compact} -->\n\n{description.strip()}"


def update_release_part(owner: str, repo: str, token: str, part: ReleasePart, title: str, description: str, hidden: bool, log) -> dict:
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/releases/{part.release_id}"
    new_tag = part.tag_name if hidden == part.hidden else tag_for(part.video_id, hidden, part.segment_index, part.segment_count)
    data = {
        "tag_name": new_tag,
        "name": release_name_for(title, part.segment_index, part.segment_count),
        "body": body_for_part(part, title, description, hidden),
        "draft": bool(part.release.get("draft", False)),
        "prerelease": bool(part.release.get("prerelease", False)),
    }
    log(f"Updating release part {part.segment_index}/{part.segment_count}: {part.video_id}")
    result = request_json("PATCH", url, token, data)
    if part.tag_name != new_tag:
        try:
            delete_git_ref(owner, repo, token, part.tag_name, log)
        except GitHubError as error:
            log(f"Warning: could not delete old tag {part.tag_name}: {error}")
    if not isinstance(result, dict):
        raise GitHubError("GitHub did not return updated release details.")
    return result


def publish_updated_pages(video: VideoRecord, owner: str, repo: str, token: str, title: str, description: str, hidden: bool, log) -> None:
    first = video.first_part
    if not first.video_asset:
        log("Skipping share page update: first release part has no video asset.")
        return

    branch = get_default_branch(PAGES_OWNER, PAGES_REPO, token)
    suffix = "-part-001" if first.segment_count > 1 else ""
    filename = f"{video.video_id}{suffix}.mp4"
    media_path = f"docs/media/{filename}"
    card_video_url = (
        page_url(f"media/{filename}")
        if not first.metadata.get("originalFirst") and get_github_file_sha(PAGES_OWNER, PAGES_REPO, media_path, token, branch)
        else str(first.video_asset.get("browser_download_url") or "")
    )
    form = UploadForm(
        owner=owner,
        repo=repo,
        token=token,
        video_path=Path("."),
        thumbnail_path=None,
        video_id=video.video_id,
        title=title,
        description=description,
        hidden=hidden,
        replace_existing=True,
        auto_compress=False,
        segment_long_videos=True,
        content_type=first.metadata.get("type", "video"),
        segment_index=first.segment_index,
        segment_count=first.segment_count,
        segment_start=first.segment_start,
        segment_duration=first.segment_duration,
        original_duration=first.original_duration,
    )
    release = dict(first.release)
    release["name"] = release_name_for(title, first.segment_index, first.segment_count)
    share_path = f"docs/watch/{video.video_id}/index.html"
    embed_path = f"docs/embed/{video.video_id}/index.html"
    preview = f"watch/{video.video_id}/preview.jpg"
    thumbnail = first.thumbnail_asset
    if get_github_file_sha(PAGES_OWNER, PAGES_REPO, "docs/"+preview, token, branch):
        thumbnail = {"browser_download_url":page_url(preview)}
    log(f"Updating share card page: {page_url(f'watch/{video.video_id}/')}")
    put_github_file(
        PAGES_OWNER,
        PAGES_REPO,
        share_path,
        token,
        branch,
        generate_share_page(form, release, first.video_asset, thumbnail, card_video_url),
        f"Update share page for {video.video_id}",
    )
    put_github_file(
        PAGES_OWNER,
        PAGES_REPO,
        embed_path,
        token,
        branch,
        generate_embed_page(form, card_video_url),
        f"Update share page for {video.video_id}",
    )


def delete_github_file(owner: str, repo: str, path: str, token: str, branch: str, message: str, log) -> None:
    sha = get_github_file_sha(owner, repo, path, token, branch)
    if not sha:
        return
    encoded_owner = urllib.parse.quote(owner, safe="")
    encoded_repo = urllib.parse.quote(repo, safe="")
    encoded_path = urllib.parse.quote(path, safe="/")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/contents/{encoded_path}"
    log(f"Deleting generated page file: {path}")
    request_json("DELETE", url, token, {"message": message, "sha": sha, "branch": branch})


def delete_video(owner: str, repo: str, token: str, video: VideoRecord, delete_pages: bool, log) -> None:
    for part in sorted(video.parts, key=lambda item: item.segment_index, reverse=True):
        delete_release(owner, repo, token, part.release_id, log)
        delete_git_ref(owner, repo, token, part.tag_name, log)

    if delete_pages:
        branch = get_default_branch(PAGES_OWNER, PAGES_REPO, token)
        message = f"Delete generated pages for {video.video_id}"
        delete_github_file(PAGES_OWNER, PAGES_REPO, f"docs/watch/{video.video_id}/index.html", token, branch, message, log)
        delete_github_file(PAGES_OWNER, PAGES_REPO, f"docs/watch/{video.video_id}/preview.jpg", token, branch, message, log)
        delete_github_file(PAGES_OWNER, PAGES_REPO, f"docs/embed/{video.video_id}/index.html", token, branch, message, log)
        delete_github_file(PAGES_OWNER, PAGES_REPO, f"docs/media/{video.video_id}.mp4", token, branch, message, log)


class MyTubeManager:
    def __init__(self) -> None:
        config = load_config()
        self.root = Tk()
        self.root.title(APP_NAME)
        self.root.geometry("980x680")

        self.owner = StringVar(value=config.get("owner", DEFAULT_OWNER))
        self.repo = StringVar(value=config.get("repo", DEFAULT_REPO))
        self.token = StringVar(value=get_default_token())
        self.video_id = StringVar(value="")
        self.title = StringVar(value="")
        self.hidden = BooleanVar(value=False)
        self.status = StringVar(value="Load videos to start.")
        self.delete_pages = BooleanVar(value=True)

        self.videos: list[VideoRecord] = []
        self.video_by_id: dict[str, VideoRecord] = {}
        self.selected_video: VideoRecord | None = None

        self.build_ui()

    def build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        top = ttk.Frame(self.root, padding=12)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        top.columnconfigure(3, weight=1)

        ttk.Label(top, text="Owner").grid(row=0, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.owner).grid(row=0, column=1, sticky="ew", padx=(6, 14))
        ttk.Label(top, text="Repo").grid(row=0, column=2, sticky="w")
        ttk.Entry(top, textvariable=self.repo).grid(row=0, column=3, sticky="ew", padx=(6, 14))
        ttk.Label(top, text="Token").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(top, textvariable=self.token, show="*").grid(row=1, column=1, columnspan=3, sticky="ew", padx=(6, 14), pady=(8, 0))
        ttk.Button(top, text="Refresh", command=self.refresh).grid(row=0, column=4, rowspan=2, sticky="ns")

        body = ttk.PanedWindow(self.root, orient="horizontal")
        body.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 8))

        list_frame = ttk.Frame(body)
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(list_frame, columns=("title", "visibility", "parts", "uploaded"), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="ID")
        self.tree.heading("title", text="Title")
        self.tree.heading("visibility", text="Visibility")
        self.tree.heading("parts", text="Parts")
        self.tree.heading("uploaded", text="Uploaded")
        self.tree.column("#0", width=180, minwidth=130)
        self.tree.column("title", width=240, minwidth=150)
        self.tree.column("visibility", width=80, minwidth=70)
        self.tree.column("parts", width=55, minwidth=45, anchor="center")
        self.tree.column("uploaded", width=95, minwidth=80)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        tree_scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self.select_video)
        body.add(list_frame, weight=3)

        details = ttk.Frame(body, padding=(12, 0, 0, 0))
        details.columnconfigure(1, weight=1)
        details.rowconfigure(3, weight=1)
        ttk.Label(details, text="Video ID").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(details, textvariable=self.video_id, state="readonly").grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Label(details, text="Title").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(details, textvariable=self.title).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Checkbutton(details, text="Hidden / unlisted", variable=self.hidden).grid(row=2, column=1, sticky="w", pady=4)
        ttk.Label(details, text="Description").grid(row=3, column=0, sticky="nw", pady=4)
        self.description = ScrolledText(details, height=12, wrap="word")
        self.description.grid(row=3, column=1, sticky="nsew", pady=4)

        actions = ttk.Frame(details)
        actions.grid(row=4, column=1, sticky="ew", pady=(10, 0))
        ttk.Button(actions, text="Save Changes", command=self.save_selected).grid(row=0, column=0, sticky="w")
        ttk.Button(actions, text="Delete Video", command=self.delete_selected).grid(row=0, column=1, sticky="w", padx=(8, 0))
        ttk.Checkbutton(actions, text="delete generated Pages files", variable=self.delete_pages).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))

        link_actions = ttk.Frame(details)
        link_actions.grid(row=5, column=1, sticky="ew", pady=(8, 0))
        ttk.Button(link_actions, text="Open Share Page", command=self.open_share_page).grid(row=0, column=0, sticky="w")
        ttk.Button(link_actions, text="Copy Watch URL", command=self.copy_watch_url).grid(row=0, column=1, sticky="w", padx=(8, 0))
        body.add(details, weight=2)

        bottom = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.columnconfigure(0, weight=1)
        ttk.Label(bottom, textvariable=self.status).grid(row=0, column=0, sticky="ew")
        self.log_box = ScrolledText(bottom, height=7, wrap="word")
        self.log_box.grid(row=1, column=0, sticky="ew", pady=(6, 0))

    def log(self, message: str) -> None:
        def append() -> None:
            self.log_box.insert("end", message + "\n")
            self.log_box.see("end")

        self.root.after(0, append)

    def set_status(self, message: str) -> None:
        self.root.after(0, lambda: self.status.set(message))

    def repo_settings(self) -> tuple[str, str, str]:
        owner = self.owner.get().strip()
        repo = self.repo.get().strip()
        check_target(owner, repo)
        token = self.token.get().strip()
        if not owner:
            raise ValueError("Owner is required.")
        if not repo:
            raise ValueError("Repo is required.")
        if not token:
            raise ValueError("Token is required. Use GITHUB_TOKEN, GH_TOKEN, GitHub CLI, Git credential helper, or paste one here.")
        return owner, repo, token

    def run_worker(self, work, done=None) -> None:
        def target() -> None:
            try:
                result = work()
            except Exception as error:
                message = str(error)
                self.log(f"Error: {message}")
                self.root.after(0, lambda: messagebox.showerror(APP_NAME, message))
                self.set_status(message)
                return
            if done:
                self.root.after(0, lambda: done(result))

        threading.Thread(target=target, daemon=True).start()

    def refresh(self) -> None:
        try:
            owner, repo, token = self.repo_settings()
        except ValueError as error:
            messagebox.showerror(APP_NAME, str(error))
            return

        def work() -> list[VideoRecord]:
            self.set_status("Loading MyTube items...")
            releases = get_releases(owner, repo, token)
            videos = group_releases(releases)
            self.log(f"Loaded {len(videos)} video record(s).")
            return videos

        self.run_worker(work, self.finish_refresh)

    def finish_refresh(self, videos: list[VideoRecord]) -> None:
        self.videos = videos
        self.video_by_id = {video.video_id: video for video in videos}
        self.tree.delete(*self.tree.get_children())
        for video in videos:
            self.tree.insert(
                "",
                "end",
                iid=video.video_id,
                text=video.video_id,
                values=(video.title, "hidden" if video.hidden else "public", video.part_count, display_date(video.uploaded_at)),
            )
        self.set_status(f"{len(videos)} video record(s) loaded.")

    def select_video(self, _event=None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        video = self.video_by_id.get(selection[0])
        if not video:
            return
        self.selected_video = video
        self.video_id.set(video.video_id)
        self.title.set(video.title)
        self.hidden.set(video.hidden)
        self.description.delete("1.0", "end")
        self.description.insert("1.0", video.description)
        self.set_status(f"Selected {video.video_id}.")

    def selected_or_error(self) -> VideoRecord | None:
        if not self.selected_video:
            messagebox.showerror(APP_NAME, "Select a video first.")
            return None
        return self.selected_video

    def collect_edits(self) -> tuple[str, str, bool] | None:
        title = self.title.get().strip()
        description = self.description.get("1.0", "end").strip()
        hidden = bool(self.hidden.get())
        if not title:
            messagebox.showerror(APP_NAME, "Title is required.")
            return None
        return title, description, hidden

    def save_selected(self) -> None:
        video = self.selected_or_error()
        edits = self.collect_edits()
        if not video or not edits:
            return
        title, description, hidden = edits
        try:
            owner, repo, token = self.repo_settings()
        except ValueError as error:
            messagebox.showerror(APP_NAME, str(error))
            return

        def work() -> None:
            updated_first_release = None
            for part in sorted(video.parts, key=lambda item: item.segment_index):
                updated = update_release_part(owner, repo, token, part, title, description, hidden, self.log)
                if part.segment_index == video.first_part.segment_index:
                    updated_first_release = updated
            if updated_first_release and not updated_first_release.get("draft"):
                updated = release_to_part(updated_first_release)
                if updated:
                    video.parts[0] = updated
                publish_updated_pages(video, owner, repo, token, title, description, hidden, self.log)
                form = UploadForm(
                    owner=owner,
                    repo=repo,
                    token=token,
                    video_path=Path("."),
                    thumbnail_path=None,
                    video_id=video.video_id,
                    title=title,
                    description=description,
                    hidden=hidden,
                    replace_existing=True,
                    auto_compress=False,
                    segment_long_videos=True,
                )
                ensure_comment_issue(form, updated_first_release, self.log)
            self.set_status(f"Saved {video.video_id}. Refreshing...")
            return None

        def done(_result) -> None:
            self.refresh()
            messagebox.showinfo(APP_NAME, "Video details updated.")

        self.run_worker(work, done)

    def delete_selected(self) -> None:
        video = self.selected_or_error()
        if not video:
            return
        if not messagebox.askyesno(
            APP_NAME,
            f"Delete {video.video_id}?\n\nThis deletes {len(video.parts)} GitHub release part(s). This cannot be undone.",
        ):
            return
        try:
            owner, repo, token = self.repo_settings()
        except ValueError as error:
            messagebox.showerror(APP_NAME, str(error))
            return

        def work() -> None:
            delete_video(owner, repo, token, video, self.delete_pages.get(), self.log)
            self.set_status(f"Deleted {video.video_id}. Refreshing...")
            return None

        def done(_result) -> None:
            self.selected_video = None
            self.video_id.set("")
            self.title.set("")
            self.description.delete("1.0", "end")
            self.refresh()
            messagebox.showinfo(APP_NAME, "Video deleted.")

        self.run_worker(work, done)

    def open_share_page(self) -> None:
        video = self.selected_or_error()
        if video:
            webbrowser.open(page_url(f"watch/{video.video_id}/"))

    def copy_watch_url(self) -> None:
        video = self.selected_or_error()
        if not video:
            return
        self.root.clipboard_clear()
        kind = video.first_part.metadata.get("type","video")
        direct = CHANNEL["site"]+f"?{kind}={urllib.parse.quote(video.video_id,safe='')}"
        self.root.clipboard_append(page_url(f"watch/{video.video_id}/") if kind in {"video","short"} and
                                   not video.first_part.metadata.get("scheduledAt") else direct)
        self.set_status("Watch URL copied to clipboard.")

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    MyTubeManager().run()
