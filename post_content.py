import json
import threading
import time
import urllib.parse
from dataclasses import dataclass
from tkinter import BooleanVar, StringVar, Tk, messagebox
from tkinter import ttk

from upload_videos import (
    APP_NAME,
    DEFAULT_OWNER,
    DEFAULT_REPO,
    GITHUB_API,
    TAG_PREFIX,
    delete_git_ref,
    delete_release,
    get_default_token,
    get_releases,
    initialize_empty_repository,
    load_config,
    automatic_video_id,
    normalize_video_id,
    parse_tag,
    request_json,
    check_target,
)


@dataclass
class ContentForm:
    owner: str
    repo: str
    token: str
    content_type: str
    content_id: str
    title: str
    body: str
    hidden: bool
    replace_existing: bool
    playlist_items: list[str]

    @property
    def visibility(self) -> str:
        return "hidden" if self.hidden else "public"

    @property
    def tag_name(self) -> str:
        return f"{TAG_PREFIX}{self.content_id}/{self.visibility}"


def content_metadata(form: ContentForm) -> str:
    metadata = {
        "id": form.content_id,
        "type": form.content_type,
        "hidden": form.hidden,
        "title": form.title,
        "description": form.body,
        "uploadedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "createdBy": APP_NAME,
    }
    if form.content_type == "playlist":
        metadata["items"] = form.playlist_items
    compact = json.dumps(metadata, ensure_ascii=True, separators=(",", ":")).replace(">", "\\u003e")
    return f"<!-- mytube:{compact} -->\n\n{form.body.strip()}"


def find_existing(owner: str, repo: str, token: str, content_id: str) -> list[dict]:
    matches: list[dict] = []
    for release in get_releases(owner, repo, token):
        parsed = parse_tag(str(release.get("tag_name") or ""), release.get("id"))
        if parsed and parsed["id"] == content_id:
            matches.append(release)
    return matches


def create_content_release(form: ContentForm, log) -> dict:
    initialize_empty_repository(form.owner, form.repo, form.token, log)
    existing = find_existing(form.owner, form.repo, form.token, form.content_id)
    if existing and not form.replace_existing:
        raise RuntimeError("A release already exists for this id. Enable Replace existing to overwrite it.")
    for release in existing:
        delete_release(form.owner, form.repo, form.token, int(release["id"]), log)
        delete_git_ref(form.owner, form.repo, form.token, str(release.get("tag_name") or ""), log)

    encoded_owner = urllib.parse.quote(form.owner, safe="")
    encoded_repo = urllib.parse.quote(form.repo, safe="")
    url = f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/releases"
    log(f"Creating {form.content_type}: {form.tag_name}")
    result = request_json("POST", url, form.token, {
        "tag_name": form.tag_name,
        "name": form.title,
        "body": content_metadata(form),
        "draft": False,
        "prerelease": False,
    })
    if not isinstance(result, dict):
        raise RuntimeError("GitHub did not return release details.")
    ensure_content_issue(form, result, log)
    return result


def ensure_content_issue(form: ContentForm, release: dict, log) -> None:
    term = f"{form.content_type}:{form.content_id}"
    query = urllib.parse.quote(f'repo:{form.owner}/{form.repo} is:issue "{term}" in:title')
    result = request_json("GET", f"{GITHUB_API}/search/issues?q={query}", form.token)
    if isinstance(result, dict) and any(issue.get("title") == term and
                                       issue.get("user", {}).get("login", "").lower() == form.owner.lower()
                                       for issue in result.get("items", [])):
        return
    encoded_owner = urllib.parse.quote(form.owner, safe="")
    encoded_repo = urllib.parse.quote(form.repo, safe="")
    request_json("POST", f"{GITHUB_API}/repos/{encoded_owner}/{encoded_repo}/issues", form.token, {
        "title": term,
        "body": f"Comments for {form.title}\n\nRelease: {release.get('html_url', '')}",
    })
    log(f"Created comment thread: {term}")


class ContentPoster:
    def __init__(self, content_type: str) -> None:
        if content_type not in {"post", "playlist"}:
            raise ValueError("content_type must be post or playlist.")
        self.content_type = content_type
        config = load_config()
        self.root = Tk()
        self.root.title(f"MyTube {content_type.title()} Poster")
        self.root.minsize(680, 560)

        self.owner = StringVar(value=config.get("owner", DEFAULT_OWNER))
        self.repo = StringVar(value=config.get("repo", DEFAULT_REPO))
        self.token = StringVar(value=get_default_token())
        self.content_id = StringVar(value="")
        self.title = StringVar(value="")
        self.hidden = BooleanVar(value=False)
        self.replace_existing = BooleanVar(value=False)
        self.status = StringVar(value="Ready")

        self.build_ui()

    def build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        frame = ttk.Frame(self.root, padding=16)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(1, weight=1)

        row = 0
        for label, variable in [("Owner", self.owner), ("Repo", self.repo), ("Token", self.token)]:
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=4)
            ttk.Entry(frame, textvariable=variable, show="*" if label == "Token" else "").grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
            row += 1

        ttk.Label(frame, text="ID").grid(row=row, column=0, sticky="w", pady=4)
        id_row = ttk.Frame(frame)
        id_row.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
        id_row.columnconfigure(0, weight=1)
        ttk.Entry(id_row, textvariable=self.content_id).grid(row=0, column=0, sticky="ew")
        ttk.Button(id_row, text="Slugify", command=lambda: self.content_id.set(normalize_video_id(self.content_id.get()))).grid(row=0, column=1, padx=(8, 0))
        row += 1

        ttk.Label(frame, text="Title").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.title).grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
        row += 1

        ttk.Label(frame, text="Body").grid(row=row, column=0, sticky="nw", pady=4)
        self.body = __import__("tkinter").Text(frame, height=9, wrap="word", undo=True)
        self.body.grid(row=row, column=1, sticky="nsew", padx=(8, 0), pady=4)
        frame.rowconfigure(row, weight=1)
        row += 1

        ttk.Label(frame, text="Playlist IDs").grid(row=row, column=0, sticky="nw", pady=4)
        self.playlist_items = __import__("tkinter").Text(frame, height=5, wrap="word", undo=True)
        self.playlist_items.grid(row=row, column=1, sticky="nsew", padx=(8, 0), pady=4)
        if self.content_type != "playlist":
            self.playlist_items.configure(state="disabled")
        row += 1

        options = ttk.Frame(frame)
        options.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=(8, 4))
        ttk.Checkbutton(options, text="Hidden / unlisted", variable=self.hidden).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(options, text="Replace existing id", variable=self.replace_existing).grid(row=0, column=1, sticky="w", padx=(18, 0))
        row += 1

        self.post_button = ttk.Button(frame, text=f"Post {self.content_type.title()}", command=self.start_post)
        self.post_button.grid(row=row, column=1, sticky="w", padx=(8, 0), pady=(12, 6))
        row += 1
        ttk.Label(frame, textvariable=self.status).grid(row=row, column=0, columnspan=2, sticky="ew", pady=4)
        row += 1
        self.log_box = __import__("tkinter").Text(frame, height=7, wrap="word")
        self.log_box.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
        self.log_box.configure(state="disabled")

    def log(self, message: str) -> None:
        self.root.after(0, self.append_log, message)

    def append_log(self, message: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", message + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self.status.set(message)

    def read_form(self) -> ContentForm:
        owner = self.owner.get().strip()
        repo = self.repo.get().strip()
        check_target(owner, repo)
        token = self.token.get().strip()
        title = self.title.get().strip()
        body = self.body.get("1.0", "end").strip()
        content_id = automatic_video_id(self.content_id.get(), title, body.splitlines()[0] if body else self.content_type)
        playlist_items = [normalize_video_id(line) for line in self.playlist_items.get("1.0", "end").splitlines()]
        playlist_items = [item for item in playlist_items if item]
        if not owner or not repo or not token:
            raise ValueError("Owner, repo, and token are required.")
        if not title:
            raise ValueError("Title is required.")
        if not body and self.content_type == "post":
            raise ValueError("Post body is required.")
        if self.content_type == "playlist" and not playlist_items:
            raise ValueError("Playlist needs at least one video/short id.")
        self.content_id.set(content_id)
        return ContentForm(owner, repo, token, self.content_type, content_id, title, body, self.hidden.get(), self.replace_existing.get(), playlist_items)

    def start_post(self) -> None:
        try:
            form = self.read_form()
        except ValueError as error:
            messagebox.showerror(f"MyTube {self.content_type.title()} Poster", str(error))
            return
        self.post_button.configure(state="disabled")
        self.append_log("Starting post.")
        threading.Thread(target=self.post_worker, args=(form,), daemon=True).start()

    def post_worker(self, form: ContentForm) -> None:
        try:
            release = create_content_release(form, self.log)
            url = release.get("html_url", "release created")
            self.root.after(0, lambda: messagebox.showinfo(f"MyTube {form.content_type.title()} Poster", f"Posted:\n{url}"))
        except Exception as error:
            message = str(error)
            self.log(f"Error: {message}")
            self.root.after(0, lambda: messagebox.showerror(f"MyTube {form.content_type.title()} Poster", message))
        finally:
            self.root.after(0, lambda: self.post_button.configure(state="normal"))

    def run(self) -> None:
        self.root.mainloop()
