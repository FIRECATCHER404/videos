"""MyTube channel pictures. Run directly or open from the video uploader."""
import base64
import io
import json
import threading
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from urllib.parse import quote

from typing import TYPE_CHECKING
from picture_tools import picture_problem, preview_photo

if TYPE_CHECKING:
    from PIL import Image

from build_site import ROOT, build
from mytube_config import CHANNEL
from upload_videos import (GITHUB_API, PAGES_OWNER, PAGES_REPO, GitHubError,
                           get_default_branch, get_default_token, request_json)

ART_FILE = ROOT / "channel-art.json"
REPO = f"{PAGES_OWNER}/{PAGES_REPO}"
API = f"{GITHUB_API}/repos/{REPO}"
REMOTE_PATH = "docs/channel-art.json"
FIELDS = {
    "banner": "Channel banner", "avatar": "Profile picture",
    "home": "Home background", "watch": "Watch background",
}
PREFIX = "data:image/webp;base64,"
DEFAULTS = {"banner": "banner.png", "avatar": "channel.png"}


def encode_picture(path: Path, field: str) -> dict:
    """Save only resized pixels, never the local filename or original metadata."""
    from PIL import Image, ImageOps
    with Image.open(path, formats=("PNG", "JPEG", "WEBP", "GIF", "BMP")) as original:
        if original.width * original.height > 50_000_000:
            raise ValueError("Choose an image smaller than 50 megapixels.")
        oriented = ImageOps.exif_transpose(original)
        rgba = oriented.convert("RGBA")
        rgba.thumbnail((640, 640) if field == "avatar" else (2400, 1600), Image.Resampling.LANCZOS)
        rgba.info.clear()
        # Stay well below browsers' CSS custom property length limits.
        while True:
            stream = io.BytesIO()
            rgba.save(stream, format="WEBP", quality=88, method=4)
            if stream.tell() <= 1024 * 1024:
                break
            rgba.thumbnail((max(1,rgba.width*4//5),max(1,rgba.height*4//5)), Image.Resampling.LANCZOS)
    return {"src": PREFIX + base64.b64encode(stream.getvalue()).decode("ascii"), "x": 50, "y": 50}


def decode_picture(picture: dict) -> "Image.Image":
    from PIL import Image
    value = picture.get("src", "")
    if not isinstance(value, str) or not value.startswith(PREFIX):
        raise ValueError("The channel picture has an invalid format.")
    with Image.open(io.BytesIO(base64.b64decode(value[len(PREFIX):], validate=True)), formats=("WEBP",)) as src:
        if src.width > 2400 or src.height > 1600:
            raise ValueError("The channel picture exceeds the supported size.")
        return src.convert("RGBA")


def parse_art(payload):
    doc = json.loads(payload)
    if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("images"), dict):
        raise ValueError("Unrecognized picture file. Update MyTube before editing it.")
    images = doc["images"]
    for key, pic in images.items():
        if key not in FIELDS or not isinstance(pic, dict):
            raise ValueError("Unrecognized channel picture.")
        if any(type(pic.get(axis)) is not int or not 0 <= pic[axis] <= 100 for axis in ("x", "y")):
            raise ValueError("Invalid picture position.")
        decode_picture(pic)
    return images, set(doc.get("pending", [])) & FIELDS.keys()


def save_local(images, pending):
    doc = {"version": 1, "images": images}
    dest = build(doc)
    temp = ART_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps({**doc, "pending":sorted(pending)}, separators=(",",":"))+"\n", encoding="utf-8")
    temp.replace(ART_FILE)
    return dest


def read_remote(token):
    branch = get_default_branch(PAGES_OWNER, PAGES_REPO, token)
    url = f"{API}/contents/{REMOTE_PATH}"
    try:
        file = request_json("GET", f"{url}?ref={quote(branch, safe='')}", token)
    except GitHubError as error:
        if str(error).startswith("GitHub 404:"):
            return branch, None, {}
        raise
    sha = file["sha"]
    if not file.get("content"):  # Contents omits large files. Read the exact blob.
        file = request_json("GET", f"{API}/git/blobs/{sha}", token)
    images, _ = parse_art(base64.b64decode(file["content"]))
    return branch, sha, images


def publish(token, images, changed):
    """Merge edited slots into the latest version and make one conditional commit."""
    if not changed or not set(changed).issubset(FIELDS):
        raise ValueError("Choose a picture or restore a default first.")
    branch, sha, remote = read_remote(token)
    merged = remote.copy()
    for key in changed:
        if key in images:
            merged[key] = images[key]
        else:
            merged.pop(key, None)
    if merged != remote:
        payload = json.dumps({"version": 1, "images": merged}, separators=(",",":")).encode("ascii")
        data = {"message":"Update MyTube channel pictures", "branch":branch,
                "content":base64.b64encode(payload).decode("ascii")}
        if sha:
            data["sha"] = sha
        request_json("PUT", f"{API}/contents/{REMOTE_PATH}", token, data)
    return merged


class PictureEditor:
    def __init__(self, parent=None, token=""):
        problem = picture_problem()
        if problem:
            raise ValueError(problem)
        self.root = tk.Toplevel(parent) if parent else tk.Tk()
        self.root.title("MyTube  /  Channel pictures")
        if parent:
            self.root.transient(parent)
            self.root.grab_set()
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW",self.close)
        self.busy = self.unsaved = False
        self.images, self.pending = parse_art(ART_FILE.read_bytes())
        self.token = tk.StringVar(self.root, value=token)
        self.status = tk.StringVar(self.root)
        self.x = tk.IntVar(self.root)
        self.y = tk.IntVar(self.root)
        self.mobile = tk.BooleanVar(self.root)
        self.field = "banner"
        self.source = None
        self.previews = {}
        box = ttk.Frame(self.root, padding=16)
        box.pack()
        title = ttk.Frame(box)
        title.pack(fill="x", pady=(0,10))
        ttk.Label(title, text="Channel pictures", font=("Segoe UI",16,"bold")).pack(side="left")
        ttk.Checkbutton(title,text="Phone preview",variable=self.mobile, command=self.draw).pack(side="right")
        self.tabs = ttk.Notebook(box)
        for title in FIELDS.values():
            self.tabs.add(ttk.Frame(self.tabs), text=title, padding=0)
        self.tabs.pack(fill="x")
        self.tabs.bind("<<NotebookTabChanged>>",self.select)
        self.canvas = tk.Canvas(box,width=660,height=228,background="#111112",highlightthickness=0)
        self.canvas.pack()
        self.buttons = []
        line = ttk.Frame(box)
        line.pack(fill="x",pady=10)
        self.choose_btn = self.button(line,"Choose picture...",self.choose)
        self.button(line,"Restore default", self.reset)
        self.both = self.button(line,"Use on both pages",self.use_both)
        self.sliders = []
        for name, var in (("Horizontal", self.x), ("Vertical", self.y)):
            line = ttk.Frame(box)
            line.pack(fill="x")
            ttk.Label(line,text=name,width=12).pack(side="left")
            slider = tk.Scale(line, orient="horizontal", from_=0, to=100, showvalue=False, variable=var,
                              command=self.move,highlightthickness=0,borderwidth=0)
            slider.pack(side="left",expand=True,fill="x")
            self.sliders.append(slider)
        ttk.Separator(box).pack(fill="x",pady=10)
        line = ttk.Frame(box)
        line.pack(fill="x")
        ttk.Label(line,text="GitHub token").pack(side="left")
        ttk.Entry(line,textvariable=self.token,show="*",width=23).pack(side="left",padx=9)
        ttk.Label(line,text="Leave blank to use saved GitHub credentials.").pack(side="left")
        line = ttk.Frame(box)
        line.pack(fill="x",pady=(12,8))
        self.button(line,"Load published",lambda:self.sync(False))
        self.button(line,"Save & preview locally",self.preview_site)
        self.button(line,"Publish to GitHub",lambda:self.sync(True),side="right")
        ttk.Label(box,textvariable=self.status,wraplength=655,width=85,anchor="w").pack(fill="x")
        self.select()
        self.update_status()

    def button(self, frame, caption, action, side="left"):
        btn = ttk.Button(frame,text=caption,command=action)
        btn.pack(side=side,ipady=3,padx=(0,7))
        self.buttons.append(btn)
        return btn

    def update_status(self):
        names = [FIELDS[key] for key in FIELDS if key in self.pending]
        self.status.set("Pending publication — " + ", ".join(names) if names else
                        "Choose a PNG, JPEG, WebP, BMP or GIF. Animated images use the first frame.")

    def select(self, _event=None):
        from PIL import Image
        self.field = list(FIELDS)[self.tabs.index("current")]
        self.choose_btn.configure(text={"avatar":"Choose profile picture...", "banner":"Choose banner..."}.get(
            self.field,"Choose background..."))
        pic = self.images.get(self.field)
        if pic:
            self.source = decode_picture(pic)
        elif self.field in DEFAULTS and (ROOT/"assets"/DEFAULTS[self.field]).is_file():
            with Image.open(ROOT/"assets"/DEFAULTS[self.field]) as src:
                self.source = src.convert("RGBA")
        else:
            self.source = None
        self.x.set(pic["x"] if pic else 50)
        self.y.set(pic["y"] if pic else 46 if self.field=="banner" else 50)
        self.set_enabled()
        self.draw()

    def set_enabled(self):
        for btn in self.buttons:
            btn.configure(state="disabled" if self.busy else "normal")
        self.both.configure(state="normal" if self.field in ("home","watch") and self.source and not self.busy else "disabled")
        for slider in self.sliders:
            slider.configure(state="normal" if self.field in self.images and not self.busy else "disabled")

    def preview_art(self, key, size):
        from PIL import Image, ImageDraw, ImageOps
        pic = self.images.get(key)
        x = pic["x"] if pic else 50
        y = pic["y"] if pic else 46 if key=="banner" else 50
        stamp = (size,id(pic),x,y)
        cached = self.previews.get(key)
        if cached and cached[0]==stamp and cached[1] is pic:
            return cached[2]
        if key==self.field:
            source = self.source
        elif pic:
            source = decode_picture(pic)
        else:
            path = ROOT/"assets"/DEFAULTS[key]
            if not path.is_file():
                return None
            with Image.open(path) as src:
                source = src.convert("RGBA")
        if source is None:
            return None
        crop = ImageOps.fit(source,size,method=Image.Resampling.BILINEAR,centering=(x/100,y/100))
        bg = Image.new("RGBA",size,"#111112")
        if key=="avatar":
            mask = Image.new("L",size,0)
            ImageDraw.Draw(mask).ellipse((0,0,size[0]-1,size[1]-1),fill=255)
            bg.paste(Image.alpha_composite(bg,crop),mask=mask)
        else:
            bg.alpha_composite(crop)
        photo = preview_photo(bg,self.root)
        self.previews[key] = (stamp,pic,photo)
        return photo

    def draw(self):
        mobile = self.mobile.get()
        canvas = self.canvas
        canvas.delete("all")
        if self.field in ("banner","avatar"):
            size = (376,104) if mobile else (636,109)
            left = (660-size[0])//2
            diameter = 58 if mobile else 78
            for key,rect,x,y in [("banner",size,left,12),("avatar",(diameter,diameter),left+4,134)]:
                image = self.preview_art(key,rect)
                if image:
                    canvas.create_image(x,y,anchor="nw",image=image)
                else:
                    canvas.create_oval(x,y,x+diameter,y+diameter,fill="#29292e",outline="")
                    canvas.create_text(x+diameter/2,y+diameter/2,text=CHANNEL["name"][:1],
                                       fill="white",font=("Segoe UI",20,"bold"))
                if self.field==key:
                    outline = canvas.create_oval if key=="avatar" else canvas.create_rectangle
                    outline(x-2,y-2,x+rect[0]+2,y+rect[1]+2,outline=CHANNEL["accent"],width=2)
                hit = canvas.create_rectangle(x,y,x+rect[0],y+rect[1],outline="",fill="")
                canvas.tag_bind(hit,"<Button-1>",lambda event,k=key:self.tabs.select(list(FIELDS).index(k)))
            name = CHANNEL["name"]
            limit = 25 if mobile else 40
            x = left+diameter+20
            canvas.create_text(x,152,text=name if len(name)<=limit else name[:limit-1]+"...",
                               anchor="w",fill="white",font=("Segoe UI",15 if mobile else 19,"bold"))
            handle = "@"+CHANNEL["owner"] if CHANNEL["owner"] else "GitHub profile picture by default"
            canvas.create_text(x,183,text=handle,anchor="w",fill="#c3c4c9",font=("Segoe UI",10))
            return
        if self.source is None:
            canvas.create_text(330,114,fill="#c3c4c9",text="Theme background - No picture selected",font=("Segoe UI",12))
            return
        size = (104,218) if mobile else (388,218)
        canvas.create_image(330,114,image=self.preview_art(self.field,size))
        canvas.create_text(12,212,anchor="sw",width=122,fill="#ddd",text="The site dims the image behind text.")

    def move(self, _value=None):
        pic = self.images.get(self.field)
        if self.busy or not pic or (pic["x"],pic["y"])==(self.x.get(),self.y.get()):
            return
        self.images[self.field] = dict(pic,x=self.x.get(),y=self.y.get())
        self.changed(self.field)
        self.draw()

    def changed(self,key):
        self.unsaved = True
        self.pending.add(key)
        self.update_status()

    def choose(self):
        from PIL import Image
        path = filedialog.askopenfilename(parent=self.root,title=FIELDS[self.field],
                filetypes=[("Pictures","*.png *.jpg *.jpeg *.bmp *.gif *.webp"),("All files","*.*")])
        if not path:
            return
        try:
            self.images[self.field] = encode_picture(Path(path),self.field)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            messagebox.showerror("Couldn’t load picture",str(error),parent=self.root)
            return
        self.changed(self.field)
        self.select()

    def use_both(self):
        other = "home" if self.field=="watch" else "watch"
        self.images[other] = self.images[self.field].copy()
        self.changed(other)

    def reset(self):
        self.images.pop(self.field,None)
        self.changed(self.field)
        self.select()

    def preview_site(self):
        try:
            dest = save_local(self.images,self.pending)
        except OSError as error:
            messagebox.showerror("Couldn’t save preview",str(error),parent=self.root)
            return
        self.unsaved = False
        self.status.set("Saved locally to dist/index.html. Publish when ready.")
        webbrowser.open(dest.as_uri())

    def sync(self, publish_now):
        if self.busy:
            return
        if not PAGES_OWNER:
            self.status.set("Run setup_channel.py first and restart the editor.")
            return
        if publish_now:
            if not self.pending:
                self.status.set("There are no picture changes to publish.")
                return
            fields = ", ".join(FIELDS[key] for key in FIELDS if key in self.pending)
            if not messagebox.askyesno("Publish pictures",f"Publish {fields} to {REPO}?\n\nThese pictures will be public in Git history.",parent=self.root):
                return
        elif self.pending and not messagebox.askyesno("Load pictures","Replace your local picture changes with the published ones?",parent=self.root):
            return
        self.busy = True
        self.set_enabled()
        self.status.set("Publishing pictures…" if publish_now else "Loading pictures from GitHub…")
        token = self.token.get().strip()
        images, changed = self.images.copy(), self.pending.copy()

        def worker():
            try:
                auth = token or get_default_token()
                if not auth:
                    raise ValueError("Enter a GitHub token or sign in with the Git credential helper.")
                updated = publish(auth, images, changed) if publish_now else read_remote(auth)[2]
            except Exception as error:
                self.root.after(0,self.finished,None,str(error))
                return
            self.root.after(0,self.finished,updated,
                "Published to GitHub. The live site will update after Pages finishes." if publish_now else "Loaded published pictures.")

        threading.Thread(target=worker,daemon=True).start()

    def finished(self, images, message):
        self.busy = False
        if images is not None:
            self.images = images
            self.pending.clear()
            try:
                save_local(images,self.pending)
                self.unsaved = False
            except OSError as error:
                self.unsaved = True
                message += f" Local save failed. {error}"
            self.select()
        self.set_enabled()
        self.status.set(message)

    def close(self):
        if self.busy:
            return
        if not self.unsaved or messagebox.askyesno("Channel pictures","Close without saving these changes?",parent=self.root):
            self.root.destroy()


def main():
    try:
        editor = PictureEditor()
    except (ValueError, OSError) as exc:
        messagebox.showerror("MyTube Pictures", str(exc))
        return
    editor.root.mainloop()


if __name__=="__main__":
    main()
