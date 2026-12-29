import json
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import time
import urllib.parse
from dataclasses import dataclass
from tkinter import BooleanVar, StringVar, Tk, messagebox
from tkinter import ttk, filedialog
from picture_tools import picture_problem, preview_photo

from upload_videos import (
    APP_NAME, CHANNEL, GitHubError, upload_asset,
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


MAX_IMAGES = 6


def image_name(index):
    return f"photo-{index:02d}.webp"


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
    photos: tuple[tuple[Path,str],...] = ()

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
    if form.photos:
        metadata["images"] = [{"assetName":image_name(i),"alt":alt[:300]} for i,(_,alt) in enumerate(form.photos,1)]
    compact = json.dumps(metadata, ensure_ascii=True, separators=(",", ":")).replace(">", "\\u003e")
    return f"<!-- mytube:{compact} -->\n\n{form.body.strip()}"


def find_existing(owner: str, repo: str, token: str, content_id: str) -> list[dict]:
    matches: list[dict] = []
    for release in get_releases(owner, repo, token):
        parsed = parse_tag(str(release.get("tag_name") or ""), release.get("id"))
        if parsed and parsed["id"] == content_id:
            matches.append(release)
    return matches


def prepare_image(path, size):
    from PIL import Image, ImageOps
    with Image.open(path, formats=("JPEG", "PNG", "WEBP", "BMP", "GIF")) as source:
        if source.width * source.height > 50_000_000:
            raise ValueError(f"{path.name} exceeds 50 megapixels.")
        source.draft("RGB",size)
        pixels = ImageOps.exif_transpose(source)
        pixels.thumbnail(size, Image.Resampling.LANCZOS)
        image = pixels.convert("RGBA")
        image.info.clear()
        return image


def create_content_release(form: ContentForm, log) -> dict:
    if form.photos and (form.content_type!="post" or len(form.photos)>MAX_IMAGES):
        raise ValueError(f"Attach up to {MAX_IMAGES} images to a post.")
    body = content_metadata(form)
    if len(body)>65000:
        raise ValueError("Shorten the post before publishing.")
    url = f"{GITHUB_API}/repos/{form.owner}/{form.repo}/releases"
    with tempfile.TemporaryDirectory(prefix="mytube-post-") as folder:
        paths = []
        for index,(source,_) in enumerate(form.photos,1):
            path = Path(folder)/image_name(index)
            image = prepare_image(source,(2048,2048))
            image.save(path,format="WEBP",quality=88,method=4)
            paths.append(path)
        initialize_empty_repository(form.owner,form.repo,form.token,log)
        existing = find_existing(form.owner,form.repo,form.token,form.content_id)
        if existing and not form.replace_existing:
            raise RuntimeError("This ID is already in use. Change it or enable Replace existing.")
        log(f"Preparing {form.content_type} with {len(paths)} images.")
        draft = request_json("POST",url,form.token,{
            "tag_name":"mytube-staging-"+uuid.uuid4().hex,
            "name":form.title,"body":body,"draft":True,"prerelease":False,
        })
        api = url+"/"+str(int(draft["id"]))
        try:
            if paths:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    tasks = [pool.submit(upload_asset,draft["upload_url"],form.token,path,log,
                                         release_api=api) for path in paths]
                    for task in tasks:
                        task.result()
        except Exception:
            try:
                request_json("DELETE",api,form.token)
            except Exception as exc:
                log(f"Could not remove the unfinished draft. {exc}")
            raise
        # The existing post stays public until every replacement asset is verified.
        for release in existing:
            delete_release(form.owner,form.repo,form.token,int(release["id"]),log)
            delete_git_ref(form.owner,form.repo,form.token,release["tag_name"],log)
        result = request_json("PATCH",api,form.token,{"tag_name":form.tag_name,"draft":False})
    try:
        ensure_content_issue(form,result,log)
    except (GitHubError,OSError) as exc:
        log(f"Published, but comment setup failed. {exc}")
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
        self.root.title(f"MyTube / Create {content_type}")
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
        self.body = __import__("tkinter").Text(frame, height=6, wrap="word", undo=True)
        self.body.grid(row=row, column=1, sticky="nsew", padx=(8, 0), pady=4)
        frame.rowconfigure(row, weight=1)
        row += 1

        self.playlist_items = None
        if self.content_type=="playlist":
            ttk.Label(frame, text="Playlist IDs").grid(row=row, column=0, sticky="nw", pady=4)
            self.playlist_items = __import__("tkinter").Text(frame, height=5, wrap="word", undo=True)
            self.playlist_items.grid(row=row,column=1,sticky="nsew",padx=(8,0),pady=4)
        else:
            self.build_images(frame,row)
        row += 1

        options = ttk.Frame(frame)
        options.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=(8, 4))
        ttk.Checkbutton(options, text="Hidden / unlisted", variable=self.hidden).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(options, text="Replace existing id", variable=self.replace_existing).grid(row=0, column=1, sticky="w", padx=(18, 0))
        row += 1

        self.post_button = ttk.Button(frame, text=f"Publish {self.content_type}", command=self.start_post)
        self.post_button.grid(row=row, column=1, sticky="w", padx=(8, 0), pady=(12, 6))
        row += 1
        ttk.Label(frame, textvariable=self.status).grid(row=row, column=0, columnspan=2, sticky="ew", pady=4)
        row += 1
        self.log_box = __import__("tkinter").Text(frame, height=4, wrap="word")
        self.log_box.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
        self.log_box.configure(state="disabled")

    def build_images(self, frame, row):
        self.photos = []
        self.selected = 0
        self.alt = StringVar()
        ttk.Label(frame,text="Images").grid(row=row,column=0,sticky="nw",pady=5)
        group = ttk.Frame(frame)
        group.grid(row=row,column=1,sticky="ew",padx=(8,0),pady=4)
        group.columnconfigure(0,weight=1)
        self.preview = ttk.Frame(group)
        self.preview.grid(row=0,column=0,sticky="w",pady=(0,3))
        buttons = ttk.Frame(group)
        buttons.grid(row=1,column=0,sticky="w")
        self.image_buttons = []
        for title,action in [("Add images...",self.add_images),("Move left",lambda:self.shift(-1)),
                             ("Move right",lambda:self.shift(1)),("Remove",self.remove_image)]:
            button = ttk.Button(buttons,text=title,command=action)
            button.pack(side="left",padx=(0,5))
            self.image_buttons.append(button)
        self.alt_entry = ttk.Entry(group,textvariable=self.alt)
        self.alt_entry.grid(row=2,column=0,sticky="ew",pady=4)
        self.help = ttk.Label(group)
        self.help.grid(row=3,column=0,sticky="w")
        self.render_images()

    def remember_alt(self):
        if self.photos:
            self.photos[self.selected][1]=self.alt.get().strip()[:300]

    def render_images(self):
        for child in self.preview.winfo_children():
            child.destroy()
        count = len(self.photos)
        for i,(_,_,preview) in enumerate(self.photos):
            button = ttk.Button(self.preview,image=preview,command=lambda index=i:self.select_image(index))
            button.pack(side="left",padx=(0,4))
            if i==self.selected:
                button.state(["pressed"])
        self.alt.set(self.photos[self.selected][1] if count else "")
        self.alt_entry.configure(state="normal" if count else "disabled")
        for button,enabled in zip(self.image_buttons,(count<MAX_IMAGES,self.selected>0,self.selected<count-1,count)):
            button.configure(state="normal" if enabled else "disabled")
        self.help.configure(text=(f"Image {self.selected+1} of {count}  |  Enter optional alt text above." if count
                                  else f"Attach up to {MAX_IMAGES} images. The first frame of a GIF is used."))

    def select_image(self,index):
        self.remember_alt()
        self.selected=index
        self.render_images()

    def add_images(self):
        problem = picture_problem()
        if problem:
            messagebox.showerror("Post images", problem, parent=self.root)
            return
        names = filedialog.askopenfilenames(parent=self.root,title="Add post images",
                filetypes=[("Images","*.png *.jpg *.jpeg *.webp *.bmp *.gif"),("All files","*.*")])
        if not names:
            return
        if len(names)+len(self.photos)>MAX_IMAGES:
            messagebox.showerror("Images",f"Select up to {MAX_IMAGES-len(self.photos)} more images.")
            return
        try:
            new = [[Path(name),"",preview_photo(prepare_image(Path(name),(76,56)),self.root)]
                   for name in names]
        except Exception as exc:
            messagebox.showerror("Image unavailable",str(exc))
            return
        self.remember_alt()
        self.selected=len(self.photos)
        self.photos.extend(new)
        self.render_images()

    def shift(self,step):
        self.remember_alt()
        i,j=self.selected,self.selected+step
        if 0<=j<len(self.photos):
            self.photos[i],self.photos[j]=self.photos[j],self.photos[i]
            self.selected=j
            self.render_images()

    def remove_image(self):
        if self.photos:
            self.photos.pop(self.selected)
            self.selected=max(0,min(len(self.photos)-1,self.selected))
            self.render_images()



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
        content_id = automatic_video_id(self.content_id.get(), title, body.splitlines()[0] if body else "")
        playlist_items = [normalize_video_id(line) for line in self.playlist_items.get("1.0", "end").splitlines()] if self.playlist_items else []
        playlist_items = [item for item in playlist_items if item]
        if not owner or not repo or not token:
            raise ValueError("Owner, repo, and token are required.")
        photos = ()
        if self.content_type=="post":
            self.remember_alt()
            photos = tuple((path,alt) for path,alt,_ in self.photos)
            if photos and not title:
                title = "Photo post"
        if not title:
            raise ValueError("Title is required.")
        if not body and not photos and self.content_type == "post":
            raise ValueError("Add text or a picture to your post.")
        if self.content_type == "playlist" and not playlist_items:
            raise ValueError("Playlist needs at least one video/short id.")
        self.content_id.set(content_id)
        return ContentForm(owner, repo, token, self.content_type, content_id, title, body, self.hidden.get(), self.replace_existing.get(), playlist_items, photos)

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
            url = CHANNEL["site"]+f"?{form.content_type}={form.content_id}"
            self.log("Published at "+url)
            self.root.after(0, lambda: messagebox.showinfo(f"MyTube {form.content_type.title()} Poster", f"Posted:\n{url}"))
        except Exception as error:
            message = str(error)
            self.log(f"Error: {message}")
            self.root.after(0, lambda: messagebox.showerror(f"MyTube {form.content_type.title()} Poster", message))
        finally:
            self.root.after(0, lambda: self.post_button.configure(state="normal"))

    def run(self) -> None:
        self.root.mainloop()
