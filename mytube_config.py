"""One public channel profile for the website, uploader and directory."""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
PROFILE_PATH = ROOT / "mytube.json"


def pages_url(owner, repo):
    name = f"{owner.lower()}.github.io"
    return f"https://{name}/" + ("" if repo.lower() == name else repo + "/")


def site_url(value):
    parts = urlsplit(value)
    if parts.port == 0:
        raise ValueError("Use a valid website port.")
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment or any(c.isspace() or c in "\\\"'<>" for c in value)):
        raise ValueError("Enter an HTTPS website folder without a query or fragment.")
    return value.rstrip("/") + "/"


def channel_name(creator):
    return creator.strip() + "'s MyTube" if creator.strip() else "MyTube"


def make_profile(owner, repo, creator, description="", site="", accent="#ff2542",
                 theme="dark", layout="grid", listed=False, pages="", legacyReleases=None, frames=None,
                 releasePlayback=None):
    owner, repo, creator = (s.strip() for s in (owner, repo, creator))
    title = channel_name(creator)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}",owner):
        raise ValueError("Enter your GitHub owner name.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", repo) or repo in {".",".."}:
        raise ValueError("Enter your repository name, without the owner.")
    if not (1 <= len(creator) <= 50 and creator.isprintable() and len(description) <= 300):
        raise ValueError("Use a creator name up to 50 characters and a bio up to 300.")
    if not re.fullmatch("#[0-9A-Fa-f]{6}",accent) or theme not in {"dark","light","midnight"} or layout not in {"grid","list"}:
        raise ValueError("Choose a valid theme, layout and six-digit hex color.")
    pages = site_url(pages or pages_url(owner,repo))
    return dict(version=1, platform="MyTube", owner=owner, repo=repo, creator=creator, name=title, title=title,
                description=description.strip(), site=site_url(site or pages), pages=pages,
                accent=accent, theme=theme, layout=layout, listed=bool(listed), legacyReleases=legacyReleases or [],
                frames=frames or {}, releasePlayback=releasePlayback or [])


def read_profile(path=PROFILE_PATH):
    data=json.loads(path.read_text(encoding="utf-8"))
    if not data["owner"] and not data["repo"]:
        return data
    data.setdefault("creator",data["name"])
    return make_profile(**{k:v for k,v in data.items() if k not in ("version","platform","name","title")})


CHANNEL = read_profile()


def check_target(owner, repo):
    if not CHANNEL["owner"]:
        raise ValueError("Run setup_channel.py to connect your channel repository first.")
    if (owner.lower(),repo.lower()) != (CHANNEL["owner"].lower(),CHANNEL["repo"].lower()):
        raise ValueError("Run setup_channel.py to switch the website and uploader together.")
