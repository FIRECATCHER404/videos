"""Build the drop-in index.html for the existing static website."""
import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


def image(path: Path) -> str:
    mime = "jpeg" if path.suffix == ".jpg" else "png"
    return f"data:image/{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def build(art=None):
    page = (ROOT / "index.html").read_text(encoding="utf-8")
    if art is None:
        art = json.loads((ROOT / "channel-art.json").read_text(encoding="utf-8"))
    art = {"version": art["version"], "images": art["images"]}
    payload = json.dumps(art, separators=(",", ":")).replace("<", "\\u003c")
    page = page.replace('id="local-art">{"version":1,"images":{}}', 'id="local-art">'+payload)
    style = (ASSETS / "site.css").read_text(encoding="utf-8")
    style = style.replace("url(banner.png)", f"url({image(ASSETS / 'banner.png')})")
    page = page.replace('<link rel="stylesheet" href="assets/site.css">',f"<style>\n{style}\n</style>")
    scripts = []
    for tag, name in re.findall(r'(<script defer src="assets/([\w.-]+)"></script>)', page):
        page = page.replace(tag, "")
        script = (ASSETS / name).read_text(encoding="utf-8")
        if name == "library.js":
            frames = ",\n".join(f'  "{f.stem}": "{image(f)}"' for f in sorted(ASSETS.glob("*.jpg")))
            script = "const bundledFrames = {\n"+frames+"\n};\n" + script.replace(
                "`assets/${legacy}.jpg`", "bundledFrames[legacy]")
        scripts.append(f"<script>\n{script}\n</script>")
    page = page.replace("</body>", "\n".join(scripts) + "\n</body>")
    page = page.replace("assets/channel.png", image(ASSETS / "channel.png"))
    dest = ROOT / "dist" / "index.html"
    dest.parent.mkdir(exist_ok=True)
    temp = dest.with_suffix(".tmp")
    temp.write_text(page, encoding="utf-8", newline="\n")
    temp.replace(dest)
    print(f"Built {dest} ({dest.stat().st_size:,} bytes)")
    return dest


if __name__ == "__main__":
    build()
