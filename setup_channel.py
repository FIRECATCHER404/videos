"""Set up a public MyTube template copy, or update its appearance."""
import argparse
import os
import sys
import base64
import json
import re
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, colorchooser, messagebox
from urllib.parse import quote
import webbrowser

import build_site
from mytube_config import CHANNEL, ROOT, make_profile, channel_name, read_profile
from upload_videos import GitHubError, GITHUB_API, request_json, get_default_token

TEMPLATE = "FIRECATCHER404/MyTube"
TOPIC = "mytube-channel"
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


def files(profile):
    config = json.dumps(profile, indent=2, ensure_ascii=False) + "\n"
    page = build_site.profile_page((ROOT/"index.html").read_text(encoding="utf8"), profile)
    return {"mytube.json":config, "docs/mytube.json":config,
            "index.html":page, "docs/index.html":build_site.render(profile, EMPTY),
            "custom.css":(ROOT/"custom.css").read_text(encoding="utf8"),
            "preview.svg":build_site.preview_svg(profile),
            "docs/preview.svg":build_site.preview_svg(profile), "docs/.nojekyll":""}


def save(profile):
    for name, data in files(profile).items():
        path = ROOT/name
        path.parent.mkdir(exist_ok=True, parents=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf8", newline="\n")
        tmp.replace(path)
    return build_site.build(profile=profile)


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
    pages = api("GET", "/pages", optional=True)
    source = {"branch":branch, "path":"/docs"}
    if pages and (pages.get("source") != source or pages.get("build_type") == "workflow"):
        raise ValueError("This repository already publishes another site. Choose a MyTube template copy.")
    base = api("GET","/git/commits/"+parent)["tree"]["sha"]
    changes = files(profile)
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
        api("POST","/pages",{"source":source,"build_type":"legacy"})
    names = set(api("GET","/topics")["names"])
    desired = names | {TOPIC} if profile["listed"] else names - {TOPIC}
    if names != desired:
        api("PUT","/topics",{"names":sorted(desired)})
    return profile["pages"]


class Setup:
    def __init__(self, root):
        self.root = root
        root.title("MyTube • Channel setup")
        root.resizable(True, False)
        frame = ttk.Frame(root, padding=20)
        frame.grid(sticky="ew")
        root.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame,text="Your channel",font=("Segoe UI",18,"bold")).grid(row=0,column=0,columnspan=2,sticky="w")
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
        self.pictures = ttk.Button(frame,text="Profile picture and banner",command=self.open_art)
        self.pictures.grid(row=14,column=0,columnspan=2,sticky="w",pady=(14,0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=15,column=0,columnspan=3,sticky="e",pady=(10,0))
        self.actions = [self.pictures]
        for title, action in [("Preview", "preview"), ("Save locally","save"), ("Publish to GitHub","publish")]:
            button = ttk.Button(buttons,text=title,command=lambda a=action:self.submit(a))
            button.pack(side="left",padx=(8,0))
            self.actions.append(button)

    def open_art(self):
        # Use a fresh process so a newly saved owner/repo takes effect immediately.
        profile = read_profile()
        if any(profile[k].lower()!=self.inputs[k].get().strip().lower() for k in ("owner","repo")):
            self.status.set("Save your channel locally before opening its picture editor.")
            return
        env = os.environ.copy()
        if self.inputs["token"].get().strip():
            env["GITHUB_TOKEN"] = self.inputs["token"].get().strip()
        subprocess.Popen([sys.executable,str(ROOT/"MyTube Pictures.pyw")],cwd=ROOT,env=env)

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
            profile = configured(values)
        except ValueError as exc:
            messagebox.showerror("Check your settings",str(exc))
            return
        for button in self.actions:
            button.configure(state="disabled")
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
                    msg = ("Publishing at "+profile["pages"]+" " if action=="publish" else "Saved locally. ")
                    msg += "Reopen your uploader to use these settings."
                self.root.after(0,self.finish,msg,False)
            except Exception as exc:
                self.root.after(0,self.finish,str(exc),True)
        threading.Thread(target=worker,daemon=True).start()

    def finish(self, msg, error):
        for button in self.actions:
            button.configure(state="normal")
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
