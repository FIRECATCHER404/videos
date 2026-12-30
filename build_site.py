"""Build a portable MyTube channel page, with no server-side dependencies."""
import base64
from html import escape
import json
from pathlib import Path
import re

from mytube_config import CHANNEL

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
PUBLIC_CREDENTIAL = re.compile(
    r"(?<![A-Za-z0-9_-])(?:AIza[\w-]{35}|gh[pousr]_[A-Za-z0-9]{36}|github_pat_[\w]{75,})"
    r"|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"
)


def checked_public(text):
    """Catch common accidental credential pastes without logging their values."""
    if PUBLIC_CREDENTIAL.search(text):
        raise ValueError("Possible API key, GitHub token or private key in public files. "
                         "Remove it from the channel source or settings before publishing.")
    return text


def image(path: Path) -> str:
    mime = "jpeg" if path.suffix == ".jpg" else "png"
    return f"data:image/{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def safe_json(data):
    return json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")


def profile_page(page, profile):
    """Keep the editable page and the static social metadata in sync."""
    title = escape(profile["title"],quote=False)
    description = profile["description"] or f"Watch videos from {profile['name']}."
    page = re.sub(r"<title>.*?</title>",lambda _:f"<title>{title}</title>",page)
    page = re.sub(r'(<span id="siteTitle">).*?</span>',lambda m:m[1]+title+"</span>",page)
    page = re.sub(r'(<a class="brand" .*?aria-label=")[^"]*"',lambda m:m[1]+escape(profile["title"])+' home"',page)
    page = re.sub(r'(id="channel-profile">).*?</script>',lambda m:m[1]+safe_json(profile)+"</script>",page)
    for key in ("ogTitle","twitterTitle","ogDescription","twitterDescription","metaDescription",
                "ogImage","twitterImage","ogUrl","og:site_name"):
        value = (description if key.endswith("Description") else profile["pages"]+"preview.svg"
                 if key.endswith("Image") else profile["site"] if key=="ogUrl" else profile["title"])
        page = re.sub(r'(<meta [^>]*"'+key+r'"[^>]*content=")[^"]*"',
                      lambda m:m[1]+escape(value)+'"',page)
    return page


def preview_svg(profile):
    title=escape(profile["title"],quote=False)
    subtitle=escape(profile["creator"]+" · @"+profile["owner"],quote=False)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630" role="img">
  <title>{title}</title><rect width="1200" height="630" fill="#111112"/>
  <rect x="525" y="108" width="150" height="106" rx="32" fill="{profile['accent']}"/>
  <path fill="white" d="M585 134v54l46-27z"/>
  <g text-anchor="middle" font-family="Segoe UI,Arial,sans-serif">
    <text x="600" y="345" fill="white" font-weight="700" font-size="{min(94,1620//max(1,len(title)))}">{title}</text>
    <text x="600" y="434" fill="#aaaab0" font-size="{min(40,1570//max(1,len(subtitle)))}">{subtitle}</text>
  </g>
</svg>
'''


def render(profile, art=None):
    page = profile_page((ROOT/"index.html").read_text(encoding="utf-8"), profile)
    if art is None:
        art = json.loads((ROOT / "channel-art.json").read_text(encoding="utf-8"))
    payload = safe_json({"version":art["version"],"images":art["images"]})
    page = page.replace('id="local-art">{"version":1,"images":{}}', 'id="local-art">'+payload)
    style = (ASSETS / "site.css").read_text(encoding="utf-8")
    style = style.replace("url(banner.png)", f"url({image(ASSETS / 'banner.png')})")
    custom = ASSETS.parent/"custom.css"
    if custom.exists():
        style += "\n"+custom.read_text(encoding="utf-8")
    page = page.replace('<link rel="stylesheet" href="custom.css">','')
    page = page.replace('<link rel="stylesheet" href="assets/site.css">',f"<style>\n{style}\n</style>")
    scripts = []
    for tag, name in re.findall(r'(<script defer src="assets/([\w.-]+)"></script>)', page):
        page = page.replace("  "+tag+"\n", "").replace(tag,"")
        script = (ASSETS / name).read_text(encoding="utf-8")
        if name == "library.js":
            frames = {f.stem:image(f) for f in ASSETS.glob("*.jpg") if f.stem in profile.get("frames",{}).values()}
            script = "const bundledFrames = "+safe_json(frames)+";\n" + script.replace(
                "`assets/${legacy}.jpg`", "bundledFrames[legacy]")
        scripts.append(f"<script>\n{script}\n</script>")
    page = page.replace("</body>", "\n".join(scripts) + "\n</body>")
    if profile.get("legacyReleases") and (ASSETS/"channel.png").is_file():
        avatar = image(ASSETS/"channel.png")
    else:
        avatar = f"https://github.com/{profile['owner']}.png?size=256" if profile["owner"] else "data:image/svg+xml;base64," + base64.b64encode(preview_svg(profile).encode()).decode()
    return checked_public(page.replace("assets/channel.png", avatar).replace("assets/channel.svg",avatar))


def build(art=None,profile=CHANNEL):
    dest = ROOT / "dist" / "index.html"
    dest.parent.mkdir(exist_ok=True)
    temp = dest.with_suffix(".tmp")
    temp.write_text(render(profile,art), encoding="utf-8", newline="\n")
    temp.replace(dest)
    print(f"Built {dest} ({dest.stat().st_size:,} bytes)")
    return dest


if __name__ == "__main__":
    build()
