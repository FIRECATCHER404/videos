"""Set up a public MyTube template copy, or update its appearance."""
import argparse
import time
import urllib.request
import os
import sys
import base64
import json
import re
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, colorchooser, filedialog, messagebox
from pathlib import Path
from urllib.parse import quote
import webbrowser

import build_site
from mytube_config import CHANNEL, ROOT, make_profile, channel_name, read_profile, settings_url, nexus_url
from upload_videos import GitHubError, GITHUB_API, request_json, get_default_token

TEMPLATE = "FIRECATCHER404/MyTube"
TOPIC = "mytube-channel"
# Git blob of the original template client. Preserve creator-edited scripts.
OLD_LIKES_BLOB = "9ca334fee77da13a6fe8838930ea1eb17e37ce4e"
EMPTY = {"version": 1, "images": {}}


def remote():
    if CHANNEL["owner"]:
        return CHANNEL["owner"], CHANNEL["repo"]
    try:
        url = subprocess.check_output(["git", "remote", "get-url", "origin"], cwd=ROOT,
                                      text=True, stderr=subprocess.DEVNULL, timeout=5).strip()
        match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:)([\w-]+)/([\w.-]+)", url)
        if match:
            owner, repo = match[1], match[2].removesuffix(".git")
            if (owner + "/" + repo).lower() != TEMPLATE.lower():
                return owner, repo
    except (OSError, subprocess.SubprocessError):
        pass
    return "", ""


def configured(values, current=CHANNEL):
    data = make_profile(**values)
    if all(data[key].lower() == current[key].lower() for key in ("owner","repo")):
        for key in ("legacyReleases", "frames", "releasePlayback"):
            data[key] = current.get(key, data[key])
    return data


def import_settings(path):
    profile = read_profile(path)
    if not profile["owner"] or path.name.lower() != "mytube.json":
        raise ValueError("Select mytube.json from your existing channel folder.")
    style = path.with_name("custom.css")
    return profile, style.read_text(encoding="utf8") if style.is_file() else None


def files(profile):
    config = json.dumps(profile, indent=2, ensure_ascii=False) + "\n"
    page = build_site.profile_page((ROOT/"index.html").read_text(encoding="utf8"), profile)
    result = {"mytube.json":config, "docs/mytube.json":config,
            "index.html":page, "docs/index.html":build_site.render(profile, EMPTY),
            "custom.css":(ROOT/"custom.css").read_text(encoding="utf8"),
            "preview.svg":build_site.preview_svg(profile),
            "docs/preview.svg":build_site.preview_svg(profile), "docs/.nojekyll":""}
    for name, text in result.items():
        if name != "docs/index.html":  # render already checked the standalone page
            build_site.checked_public(text)
    return result


def save(profile):
    for name, data in files(profile).items():
        path = ROOT/name
        path.parent.mkdir(exist_ok=True, parents=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf8", newline="\n")
        tmp.replace(path)
    return build_site.build(profile=profile)


def pages_live(profile):
    """Probe the public marker without ever sending a GitHub token to Pages."""
    try:
        url = profile["pages"]+"mytube.json?check="+str(time.time_ns())
        with urllib.request.urlopen(url,timeout=6) as response:
            marker = json.loads(response.read(65536))
        return all(marker.get(key)==value for key,value in profile.items())
    except (ValueError, OSError, AttributeError):
        return False


def publish(profile, token):
    slug = profile["owner"] + "/" + profile["repo"]
    if slug.lower() == TEMPLATE.lower():
        raise ValueError("Use the template to make your own public repository first.")
    if not token:
        raise ValueError("Sign in with GitHub CLI or provide a GitHub token.")
    url = GITHUB_API + "/repos/" + slug

    def api(method, path="", data=None, optional=False):
        try:
            return request_json(method, url+path, token, data)
        except GitHubError as exc:
            if optional and str(exc).startswith("GitHub 404"):
                return None
            raise

    repo = api("GET")
    if (repo["private"] or not repo["permissions"].get("admin")
            or repo["full_name"].lower() != slug.lower()):
        raise ValueError("Choose a public MyTube repository you administer.")
    branch = repo["default_branch"]
    ref = "/heads/" + quote(branch, safe="/")
    parent = api("GET", "/git/ref"+ref)["object"]["sha"]
    manifest = api("GET", "/contents/mytube.json?ref="+parent, optional=True)
    if not manifest:
        raise ValueError("This repository has no mytube.json. Use a copy of the MyTube template.")
    before = json.loads(base64.b64decode(manifest["content"]))
    if before.get("platform") != "MyTube" or before.get("version") != 1:
        raise ValueError("This repository does not contain a compatible MyTube profile.")
    if (before.get("legacyReleases") and before["owner"].lower()==profile["owner"].lower()
            and before["repo"].lower()==profile["repo"].lower()
            and before["legacyReleases"] != profile["legacyReleases"]):
        raise ValueError("Open setup from a fresh copy of your channel to preserve older uploads.")
    try:
        pages = api("GET", "/pages", optional=True)
    except GitHubError as exc:
        raise GitHubError(f"Could not check Pages. Check your token's Pages access and {settings_url(profile)}. {exc}") from exc
    source = {"branch":branch, "path":"/docs"}
    if pages and (pages.get("source") != source or pages.get("build_type") == "workflow"):
        raise ValueError("This repository already publishes another site. Choose a MyTube template copy.")
    base = api("GET","/git/commits/"+parent)["tree"]["sha"]
    changes = files(profile)
    client = api("GET","/contents/assets/likes.js?ref="+parent, optional=True)
    if client and client.get("sha") == OLD_LIKES_BLOB:
        changes["assets/likes.js"] = build_site.checked_public(
            (ROOT/"assets/likes.js").read_text(encoding="utf8"))
    if not api("GET","/contents/docs/channel-art.json?ref="+parent, optional=True):
        changes["docs/channel-art.json"] = json.dumps(EMPTY)
    tree = api("POST","/git/trees",{"base_tree":base,"tree":[
        {"path":path,"type":"blob","mode":"100644","content":text}
        for path,text in changes.items()]})["sha"]
    if tree != base:
        head = api("POST","/git/commits",{"message":"Update MyTube channel appearance",
                                         "parents":[parent],"tree":tree})["sha"]
        api("PATCH","/git/refs"+ref,{"sha":head, "force":False})
    if not repo.get("has_issues"):
        api("PATCH",data={"has_issues":True})
    if not pages:
        try:
            api("POST","/pages",{"source":source,"build_type":"legacy"})
        except GitHubError as exc:
            raise GitHubError(f"Files published. Enable Pages at {settings_url(profile)} using Deploy from a branch, {branch} and /docs. Publish again to finish setup. {exc}") from exc
    try:
        names = set(api("GET","/topics")["names"])
        desired = names | {TOPIC} if profile["listed"] else names - {TOPIC}
        if names != desired:
            api("PUT","/topics",{"names":sorted(desired)})
    except GitHubError as exc:
        raise GitHubError("Pages is configured. Could not update the mytube-channel repository topic. Check administration access and publish again. "+str(exc)) from exc
    return profile["pages"]


class Setup:
    def __init__(self, root):
        self.root = root
        self.current = CHANNEL
        root.title("MyTube Studio • Channel setup")
        root.resizable(True, False)
        frame = ttk.Frame(root, padding=20)
        frame.grid(sticky="ew")
        root.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame,text="Your channel",font=("Segoe UI",18,"bold")).grid(row=0,column=0,columnspan=2,sticky="w")
        if not CHANNEL["owner"]:
            self.import_button = ttk.Button(frame,text="Import channel…",command=self.import_channel)
            self.import_button.grid(row=0,column=1,sticky="e",padx=8)
        ttk.Button(frame,text="Use template ↗",command=lambda:webbrowser.open(
            "https://github.com/"+TEMPLATE+"/generate")).grid(row=0,column=2,sticky="e")
        ttk.Label(frame,text="Connect a public copy of the template. Your site, uploads and comments live together.").grid(
            row=1,column=0,columnspan=3,sticky="w",pady=(3,14))
        owner, repo = remote()
        defaults = dict(CHANNEL,owner=owner,repo=repo,token="")
        if defaults["site"] == defaults["pages"]:
            defaults["site"] = ""
        if not CHANNEL["owner"]:
            defaults.update(creator=owner, title=channel_name(owner))
        self.inputs = {}
        for i,(key,label) in enumerate([("owner","GitHub owner"),("repo","Repository"),
               ("creator","Your name"),("title","Channel name"),("description","Channel bio"),
               ("site","Own website URL"),("accent","Accent color"),("theme","Default theme"),
               ("layout","Video layout"),("token","GitHub token")], start=2):
            ttk.Label(frame,text=label).grid(row=i,column=0,sticky="w",padx=(0,16))
            var = self.inputs[key] = tk.StringVar(root, value=defaults[key])
            if key in ("theme","layout"):
                control = ttk.Combobox(frame,state="readonly",textvariable=var,
                    values=["dark","midnight","light"] if key=="theme" else ["grid","list"])
            else:
                control = ttk.Entry(frame,textvariable=var,show="*" if key=="token" else "")
            if key=="title":
                control.configure(state="readonly")
                self.inputs["creator"].trace_add("write",lambda *_:self.inputs["title"].set(
                    channel_name(self.inputs["creator"].get())))
            control.grid(row=i,column=1,columnspan=1 if key=="accent" else 2,sticky="ew",pady=5)
            if key=="accent":
                ttk.Button(frame,text="Choose color",command=self.color).grid(row=i,column=2,padx=(10,0))
            if key=="owner":
                control.focus_set()
        self.inputs["listed"] = tk.BooleanVar(root, value=CHANNEL["listed"])
        ttk.Checkbutton(frame,text="List my public channel on The MyTube Nexus",
                        variable=self.inputs["listed"]).grid(row=12,column=0,columnspan=3,sticky="w",pady=8)
        self.status = tk.StringVar(root,value="Leave the URL blank for GitHub Pages and the token blank to use your GitHub sign-in.")
        ttk.Label(frame,wraplength=518,textvariable=self.status).grid(row=13,column=0,columnspan=3,sticky="w",pady=6)
        tools = ttk.Frame(frame)
        tools.grid(row=14,column=0,columnspan=3,sticky="ew",pady=(10,0))
        self.actions = []
        for label,file in [("Upload video","post_video.py"),("Upload Short","post_short.py"),
                           ("Create post","post_post.py"),("Profile picture and banner","MyTube Pictures.pyw")]:
            button = ttk.Button(tools,text=label,command=lambda script=file:self.launch(script))
            button.pack(side="left",padx=(0,4))
            self.actions.append(button)
        self.pictures = self.actions[-1]
        buttons = ttk.Frame(frame)
        buttons.grid(row=15,column=0,columnspan=3,sticky="e",pady=(10,0))
        for title, action in [("Preview", "preview"), ("Save locally","save"), ("Publish to GitHub","publish")]:
            button = ttk.Button(buttons,text=title,command=lambda a=action:self.submit(a))
            button.pack(side="left",padx=(8,0))
            self.actions.append(button)

        self.links = ttk.Frame(frame)
        self.links.grid(row=16,column=0,columnspan=3,sticky="ew",pady=(10,0))
        self.buttons = {}
        for label,key in (("Open channel","site"),("Copy URL","copy"),("Check Nexus","nexus"),("Pages settings","settings")):
            btn = ttk.Button(self.links,text=label,command=lambda which=key:self.visit(which))
            btn.pack(side="left",padx=(0,6))
            self.buttons[key] = btn
        self.update_links()
        self.generation = 0

    def import_channel(self):
        path = filedialog.askopenfilename(parent=self.root, title="Open your previous channel's mytube.json",
                                          filetypes=[("MyTube settings","mytube.json")])
        if not path:
            return
        try:
            profile, css = import_settings(Path(path))
            if read_profile()["owner"]:
                raise ValueError("Import into a fresh copy of the MyTube template.")
            if not messagebox.askyesno("Import channel", f"Load {profile['owner']}/{profile['repo']} and its "
                    "custom stylesheet into this copy? This only changes files on your computer.",parent=self.root):
                return
            if css is not None:
                (ROOT/"custom.css").write_text(css,encoding="utf8",newline="\n")
            save(profile)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            messagebox.showerror("Could not import channel",str(exc),parent=self.root)
            return
        self.current = profile
        for key,var in self.inputs.items():
            if key != "token":
                var.set("" if key=="site" and profile["site"]==profile["pages"] else profile[key])
        self.update_links()
        self.status.set("Imported "+profile["title"]+". Choose Publish to GitHub to upgrade the player.")

    def update_links(self):
        profile = read_profile()
        if profile["owner"] and hasattr(self,"import_button"):
            self.import_button.grid_remove()
        for key,btn in self.buttons.items():
            btn.configure(state="normal" if profile["owner"] and (key!="nexus" or profile["listed"]) else "disabled")

    def visit(self, which):
        profile = read_profile()
        if which=="copy":
            self.root.clipboard_clear()
            self.root.clipboard_append(profile["site"])
            self.status.set("Copied "+profile["site"])
        elif which=="site":
            webbrowser.open(profile["site"])
        elif which=="nexus":
            webbrowser.open(nexus_url(profile))
        else:
            webbrowser.open(settings_url(profile))

    def launch(self, script):
        # A fresh process reads the saved profile even on the first run.
        profile = read_profile()
        if not profile["owner"] or any(profile[k].lower()!=self.inputs[k].get().strip().lower() for k in ("owner","repo")):
            self.status.set("Save your channel locally or publish it before opening this tool.")
            return
        env = os.environ.copy()
        if self.inputs["token"].get().strip():
            env["GITHUB_TOKEN"] = self.inputs["token"].get().strip()
        try:
            subprocess.Popen([sys.executable,str(ROOT/script)],cwd=ROOT,env=env)
        except OSError as exc:
            messagebox.showerror("MyTube",str(exc))

    def monitor(self, generation, profile):
        if generation!=self.generation or not self.root.winfo_exists():
            return
        def check():
            for _ in range(30):
                if generation!=self.generation:
                    return
                if pages_live(profile):
                    msg = "Live at "+profile["pages"]+"  Choose Upload video, Upload Short or Create post below."
                    break
                time.sleep(6)
            else:
                msg = "Saved to GitHub. Pages is still pending. In Pages settings check the default branch and /docs."
            if generation==self.generation:
                self.root.after(0,self.status.set,msg)
        threading.Thread(target=check,daemon=True).start()


    def color(self):
        var = self.inputs["accent"]
        value = colorchooser.askcolor(var.get() if re.fullmatch("#[0-9a-fA-F]{6}",var.get()) else "#ff2542")[1]
        if value:
            var.set(value)

    def submit(self, action):
        values = {key:var.get() for key,var in self.inputs.items()}
        token = values.pop("token").strip()
        values.pop("title")
        try:
            profile = configured(values,self.current)
        except ValueError as exc:
            messagebox.showerror("Check your settings",str(exc))
            return
        self.generation += 1
        generation = self.generation
        for button in self.actions:
            button.configure(state="disabled")
        if hasattr(self,"import_button"):
            self.import_button.configure(state="disabled")
        self.status.set("Publishing your public channel…" if action=="publish" else "Building your channel…")
        def worker():
            try:
                if action=="publish":
                    publish(profile,token or get_default_token())
                if action=="preview":
                    webbrowser.open(build_site.build(profile=profile).as_uri())
                    msg = "Preview built in dist/index.html. Your saved profile has not changed."
                else:
                    save(profile)
                    if action=="publish":
                        msg = "Published to GitHub. Checking Pages at "+profile["pages"]+"  You can upload now."
                        if profile["listed"]:
                            msg += " Use Check Nexus to verify your listing."
                    else:
                        msg = "Saved on this computer. Choose Publish to GitHub to put your channel online."
                self.root.after(0,self.finish,msg,False)
                if action=="publish":
                    self.root.after(1000,self.monitor,generation,profile)
            except Exception as exc:
                self.root.after(0,self.finish,str(exc),True)
        threading.Thread(target=worker,daemon=True).start()

    def finish(self, msg, error):
        self.update_links()
        for button in self.actions:
            button.configure(state="normal")
        if hasattr(self,"import_button"):
            self.import_button.configure(state="normal")
        if error:
            messagebox.showerror("MyTube setup",msg)
        self.status.set(msg)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish",action="store_true",help="Publish your saved mytube.json and theme")
    args = parser.parse_args()
    if args.publish:
        if not CHANNEL["owner"]:
            parser.error("Run setup_channel.py to configure your channel first.")
        print(publish(CHANNEL,get_default_token()))
        save(CHANNEL)
    else:
        window = tk.Tk()
        Setup(window)
        window.mainloop()
