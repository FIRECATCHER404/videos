"""Headless Chrome integration checks with local release, media and issue fixtures."""
import json
import base64
import subprocess
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image, ImageChops, ImageStat
from io import BytesIO

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0,str(ROOT))
from build_site import profile_page
from mytube_config import make_profile

BASE = "https://mytube.test/"
PROFILE = make_profile("sample-creator","videos","Creator",site="https://sample.example/")
API = "https://api.github.com/repos/sample-creator/videos/"
THREAD = "https://github.com/sample-creator/videos/issues/10"
VTT = "WEBVTT\n\n00:00.000 --> 00:01.000\nFirst\n\n00:03.000 --> 00:05.000\nSecond\n"


def release(name, kind="video", visibility="public", part=0, **metadata):
    suffix = f"/part-{part:03d}-of-002" if part else ""
    info = dict(type=kind, title=name, segmentDuration=3, originalDuration=6 if part else 3, **metadata)
    assets = []
    if kind in ("video","short"):
        assets.append(dict(name=name+".mp4", browser_download_url=BASE+name+str(part)+".mp4"))
    if kind=="post":
        info["images"]=[dict(assetName=name+".webp",alt=name) for name in ["two","one"]]
        assets=[dict(name=name+".webp", browser_download_url=BASE+name+".webp") for name in ["one","two"]]
    if part:
        info.update(segmentStart=(part-1)*3, chapters=[dict(start=4,title="Crossing")])
    if part == 1:
        info["captions"] = [dict(assetName="sample.vtt", vtt=VTT)]
        assets.append(dict(name="sample.vtt", browser_download_url=BASE+"sample.vtt"))
    return dict(tag_name="mytube/v1/"+name+"/"+visibility+suffix, body="<!-- mytube:"+json.dumps(info)+" -->",
                assets=assets, published_at="2026-01-03T12:00:00Z")


catalog = [release("film",part=2),release("film",part=1),release("reel","short"),
           release("secret",visibility="hidden"),release("coming",scheduledAt="2099-01-01T12:00:00Z"),
           dict(release("draft"),draft=True),release("news","post"),release("collection","playlist",
           items=["film","secret","reel","coming","draft"])]
issues = [dict(number=9,title="video:film",user=dict(login="other")),
          dict(number=10,title="video:film",user=dict(login="sample-creator"))]
comments = [dict(id=i,body=body,user=dict(login="reader"),reactions=dict(total_count=i))
            for i,body in enumerate(["At 0:04 <img onerror=alert(1)>",
                                     f"[@reader]({THREAD}#issuecomment-1)\n\nReply",
                                     "Another comment"],1)]


def run(browser, html, media):
    page = browser.new_page(viewport={"width":1280,"height":850},has_touch=True)
    errors = []
    page.on("pageerror",lambda error:errors.append(error))
    page.set_default_timeout(4500)

    def respond(route):
        url = route.request.url.split("?")[0]
        if url == BASE:
            route.fulfill(body=profile_page(html.read_text(encoding="utf8"), PROFILE),content_type="text/html")
        elif url == BASE+"custom.css":
            route.fulfill(path=ROOT/"custom.css")
        elif url.startswith(BASE+"assets/"):
            route.fulfill(path=ROOT/url[len(BASE):])
        elif url == BASE+"channel-art.json":
            route.fulfill(json={"version":1,"images":{}})
        elif url in [BASE+"one.webp",BASE+"two.webp"]:
            route.fulfill(content_type="image/webp",body=stream.getvalue())
        elif url.startswith(PROFILE["pages"]+"watch/"):
            route.fulfill(status=200,body="")
        elif url == API+"releases":
            route.fulfill(json=catalog)
        elif url == API+"issues":
            route.fulfill(json=issues)
        elif url == API+"issues/10/comments":
            route.fulfill(json=comments)
        elif url.endswith(".mp4") and url.startswith(BASE) and not url.startswith(BASE+"media/"):
            start = int(route.request.headers.get("range","bytes=0-")[6:].split("-")[0])
            route.fulfill(status=206,body=media[start:],content_type="video/mp4",
                          headers={"Accept-Ranges":"bytes","Content-Range":f"bytes {start}-{len(media)-1}/{len(media)}"})
        else:
            route.fulfill(status=404,body="")

    page.route("**/*",respond)
    def go(query):
        page.goto(BASE+query)
        page.wait_for_selector("#content > *")
    def click(selector):
        page.locator(selector).first.click()
    stream = BytesIO()
    Image.new("RGB",(180,90),"#0077bb").save(stream,format="WEBP")
    go("")
    page.wait_for_load_state("networkidle")
    assert page.title()==page.locator(".channel h1").inner_text()=="Creator's MyTube"
    assert "Creator's MyTube" in page.locator(".card").first.inner_text()
    assert page.locator("#rail a[href='https://tmt-nexus.github.io/'] + a").get_attribute("href")=="https://github.com/FIRECATCHER404/MyTube"
    banner = page.locator(".banner")
    default = Image.open(BytesIO(banner.screenshot())).convert("RGB")
    def banner_delta():
        actual = Image.open(BytesIO(banner.screenshot())).convert("RGB")
        return max(ImageStat.Stat(ImageChops.difference(default,actual)).mean)
    assert banner.evaluate("b=>getComputedStyle(b).backgroundImage!=='none'")
    stream = BytesIO()
    Image.new("RGB",(180,90),"#0077bb").save(stream,format="WEBP")
    picture = dict(src="data:image/webp;base64,"+base64.b64encode(stream.getvalue()).decode(),x=43,y=75)
    page.evaluate("p=>applyChannelArt({version:1,images:{home:p,watch:p,banner:p,avatar:p}})",picture)
    page.wait_for_function("document.querySelector('.channel img').naturalWidth===180")
    assert banner.evaluate("b=>getComputedStyle(b).backgroundPosition") == "43% 75%"
    assert banner_delta() > 30
    assert page.evaluate("getComputedStyle(document.body,'::before').backgroundImage.includes('data:image/webp')")
    page.evaluate("applyChannelArt({version:1,images:{}})")
    assert banner.evaluate("b=>getComputedStyle(b).backgroundPosition") == "50% 46%"
    # Allow reloading and minor differences in Chrome's image resampling.
    for _ in range(10):
        if banner_delta() < 4:
            break
    else:
        raise AssertionError("Restoring the original banner did not restore its rendered pixels")
    assert page.locator(".card").count()==3  # 2 videos and one playlist
    assert page.locator(".post-card").count()==1
    assert "secret" not in page.locator("main").inner_text()
    assert page.locator(".post-card .photos img").count()==2
    assert page.locator(".post-card .photos img").first.get_attribute("alt")=="two"
    click(".post-card")
    page.locator("[data-photo]").first.tap()
    page.wait_for_function("document.querySelector('#photoViewer img').naturalWidth===180")
    assert "two" in page.locator("#photoViewer p").inner_text()
    page.keyboard.press("ArrowRight")
    assert "one" in page.locator("#photoViewer p").inner_text()
    page.keyboard.press("Escape")
    assert not page.locator("#photoViewer").is_visible()
    go("?short=reel")
    click("[data-share=reel]")
    assert page.locator("#link").input_value().endswith("/watch/reel/")
    assert page.locator("#copyEmbed").is_visible()
    click("#closeShare")
    go("?short=reel&embed=1")
    assert not page.locator("header").is_visible()
    assert not page.locator("#autoplay,#next").count()
    page.evaluate("""() => {
        Object.defineProperty(window,'localStorage',{get(){throw new Error('blocked')}});
        save('history',{});
        document.querySelector('video').dispatchEvent(new Event('ended'));
    }""")
    assert not page.locator("#toast").is_visible()
    assert page.url.endswith("?short=reel&embed=1")
    box = page.locator(".stage").bounding_box()
    assert box["width"]==1280 and box["height"]==850,box
    go("")
    click("[data-more=film]")
    page.evaluate("window.dispatchEvent(new Event('scroll'))")
    assert page.locator("#options").is_visible()
    click("[data-save=film]")
    click("a[href='?section=later']")
    assert page.locator(".card").count()==1
    go("?playlist=collection")
    assert page.locator(".card").count()==2
    go("?video=secret")
    assert "Unlisted" in page.locator(".description").inner_text()
    for name in ["draft","coming"]:
        go("?video="+name)
        assert not page.locator("video").count()
    go("?video=film")
    page.wait_for_selector("#comment-1")
    assert "Creator's MyTube" in page.locator(".actions").first.inner_text()
    assert page.locator("#thread").get_attribute("href")==THREAD
    assert page.locator("#comment-1 #comment-2").count()==1
    assert page.locator("#comment-1 p img").count()==0
    assert page.locator(".comment").first.get_attribute("id")=="comment-3"
    page.select_option("#commentOrder","old")
    assert page.locator(".comment").first.get_attribute("id")=="comment-1"
    click("#comment-1 .timestamp")
    page.wait_for_function("document.querySelector('video').currentSrc.endsWith('film2.mp4') && document.querySelector('video').currentTime >= .95")
    assert page.locator("#position").inner_text()=="0:04"
    click("#cc")
    page.wait_for_function("document.querySelector('video').textTracks[0].activeCues?.[0]?.text==='Second'")
    click("#writeDraft")
    page.fill("#draft","test ")
    click("#stamp")
    click("#cancelDraft")
    click("#writeDraft")
    assert "0:04" in page.locator("#draft").input_value()
    click("#discard")
    click("[data-like=film]")
    click("[data-share=film]")
    click("#startAt")
    assert page.locator("#link").input_value().endswith("video=film&t=4")
    click("#closeShare")
    page.set_viewport_size({"width":375,"height":812})
    page.locator("#menu").tap()
    page.locator("a[href='?section=liked']").tap()
    assert page.locator(".card").count()==1
    page.locator("#mobileSearch").tap()
    page.fill("#searchInput","Crossing")
    page.keyboard.press("Enter")
    assert page.locator(".card").count()==1
    for width in (320,375,680,768,1100,1440):
        page.set_viewport_size({"width":width,"height":800})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors,errors
    page.close()
    print("Passed",html)


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        clip = Path(folder)/"clip.mp4"
        subprocess.run(["ffmpeg","-loglevel","error","-f","lavfi","-i","testsrc=size=320x180:rate=12",
                       "-t","3","-pix_fmt","yuv420p","-c:v","libx264","-movflags","+faststart",str(clip)],check=True)
        chrome = pw.chromium.launch(channel="chrome",headless=True,args=["--mute-audio"])
        for html in [ROOT/"index.html",ROOT/"dist/index.html"]:
            run(chrome,html,clip.read_bytes())
        chrome.close()
