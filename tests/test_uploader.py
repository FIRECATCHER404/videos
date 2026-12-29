"""Use real HTTP transfers and ffmpeg without writing to GitHub."""
import json
import base64
import shutil
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from subprocess import run
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import manage_videos
import upload_videos as uploader
from transfer import Transfer, Cancelled


class AssetHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        test = self.server.test
        query = parse_qs(urlsplit(self.path).query)
        name = query["name"][0]
        size = int(self.headers["Content-Length"])
        with test.lock:
            test.active += 1
            test.peak = max(test.active, test.peak)
        data = self.rfile.read(size)
        time.sleep(.075)
        with test.lock:
            test.active -= 1
            test.requests.append(name)
            result = dict(id=len(test.requests), size=len(data), name=name,
                          state="uploaded", browser_download_url="https://example.org/" + name)
            code = test.codes.pop(0) if test.codes else 201
            if code == 201:
                test.assets.append(result)
                test.content[name] = data
        self.send_response(code)
        self.end_headers()
        if size == len(data):
            self.wfile.write(json.dumps(result if code==201 else {"message":"try again"}).encode())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
class UploadTests(unittest.TestCase):
    def setUp(self):
        settings = patch.multiple(uploader, PAGES_OWNER="creator", PAGES_REPO="videos",
                                  PAGES_SITE_BASE="https://creator.github.io/videos/")
        settings.start()
        self.addCleanup(settings.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        clip = self.root/"sample.mp4"
        run(["ffmpeg", "-loglevel","error","-f","lavfi","-i","testsrc=size=320x180:rate=12",
             "-t","3","-c:v","libx264","-g","12","-pix_fmt","yuv420p","-movflags","+faststart",str(clip)],check=True)
        self.form = uploader.UploadForm("creator","videos","fake",clip,None,"sample","Sample","",
                                        False,False,True,True)
        self.server = ThreadingHTTPServer(("127.0.0.1",0),AssetHandler)
        self.server.test = self
        threading.Thread(target=self.server.serve_forever,kwargs={"poll_interval":.05},daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.lock = threading.Lock()
        self.peak = self.active = 0
        self.assets, self.requests, self.codes, self.calls, self.existing = [],[],[],[],[]
        self.content = {}
        self.drafts = {}
        mock = patch.object(uploader,"request_json",side_effect=self.request)
        mock.start()
        self.addCleanup(mock.stop)
        self.progress, self.log = [], []
        self.transfer = Transfer(lambda *args:self.progress.append(args))

    def request(self, method, url, token, data=None):
        path = urlsplit(url).path
        self.calls.append((method,path,data))
        if path.endswith("/branches"):
            return [{"name":"main"}]
        if path.endswith("/releases") and method=="GET":
            return self.existing
        if path.endswith("/releases") and method=="POST":
            self.assertTrue(data["draft"])
            self.assertNotIn("2035-",data["body"])
            key = len(self.drafts)+1
            self.drafts[key]=data
            return {"id":key,"upload_url":f"http://127.0.0.1:{self.server.server_port}/upload{{?name}}"}
        if path.endswith("/assets"):
            return self.assets
        if method=="PATCH":
            return dict(data, assets=self.assets, html_url="https://example.org/watch")
        if method=="DELETE":
            return None
        if path.endswith("/issues"):
            return {"items":[]}
        if "/contents/" in path and method=="GET":
            raise uploader.GitHubError("GitHub 404")
        if "/contents/" in path or path.endswith(uploader.PAGES_REPO):
            return {}
        self.fail(f"unexpected {method} {path}")

    def upload(self, **kwargs):
        return uploader.upload_video(replace(self.form,**kwargs),self.log.append,self.transfer)

    def test_upload(self):
        vtt = self.root/"en.vtt"
        vtt.write_text("WEBVTT\n\n00:00.000 --> 00:02.000\nHi\n")
        release = self.upload(captions_path=vtt,description="a --> b")
        self.assertEqual(release["tag_name"], "mytube/v1/sample/public")
        self.assertFalse(release["draft"])
        self.assertEqual(self.peak,2)
        self.assertEqual(self.content["sample.mp4"],self.form.video_path.read_bytes())
        self.assertTrue(self.content["sample-thumbnail.jpg"].startswith(b"\xff\xd8"))
        self.assertIn("Reusing web-ready", "\n".join(self.log))
        parsed=manage_videos.parse_metadata(release["body"])
        self.assertEqual(parsed["captions"][0]["vtt"],vtt.read_text())
        self.assertEqual(parsed["description"],"a --> b")
        self.assertEqual(self.progress[-1][0], self.progress[-1][1])
        puts=[p for m,p,d in self.calls if m=="PUT"]
        self.assertEqual(len(puts),4)
        pages = {p.split("/docs/")[-1]:base64.b64decode(d["content"]) for m,p,d in self.calls if m=="PUT"}
        self.assertTrue(pages["watch/sample/preview.jpg"].startswith(b"\xff\xd8"))
        preview = pages["watch/sample/index.html"].decode()
        self.assertIn('content="https://creator.github.io/videos/watch/sample/preview.jpg"',preview)
        self.assertIn('property="og:video:width" content="320"',preview)
        self.assertIn('property="og:video:height" content="180"',preview)
        self.assertIn('id="watch"',preview)
        self.assertTrue(all(path.startswith("/repos/creator/videos/contents/docs/") for path in puts))

    def test_quick_mode_and_transient_error(self):
        self.codes=[502,201]
        release = self.upload(quick_publish=True,auto_thumbnail=False)
        self.assertTrue(manage_videos.parse_metadata(release["body"])["originalFirst"])
        self.assertEqual(len(self.requests),2)
        self.assertFalse(any("/media/" in p for m,p,d in self.calls))
        self.assertEqual(self.progress[-1][0],self.form.video_path.stat().st_size)

    def test_frame_picker(self):
        png = uploader.preview_frame(self.form.video_path, 1.5)
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.upload(quick_publish=True,auto_thumbnail=False,thumbnail_time=1.5)
        self.assertTrue(self.content["sample-thumbnail.jpg"].startswith(b"\xff\xd8"))
        self.assertIn("Generated a thumbnail at 1.5", "\n".join(self.log))

    def test_failed_replacement_keeps_original(self):
        self.codes=[403]
        self.existing=[{"id":123,"tag_name":self.form.tag_name}]
        with self.assertRaises(uploader.GitHubError):
            self.upload(replace_existing=True,auto_thumbnail=False)
        deleted=[p for m,p,d in self.calls if m=="DELETE"]
        self.assertEqual(deleted,["/repos/creator/videos/releases/1"])
        self.assertFalse(any(m=="PATCH" for m,p,d in self.calls))

    def test_cancel(self):
        def cancel(*args):
            self.transfer.stop.set()
        self.transfer.callback=cancel
        with self.assertRaises(Cancelled):
            self.upload(quick_publish=True,auto_thumbnail=False)
        self.assertTrue(any(m=="DELETE" for m,p,d in self.calls))
        self.assertFalse(any(m=="PATCH" for m,p,d in self.calls))

    def test_schedule_segmented_short(self):
        with patch.object(uploader,"SEGMENT_SECONDS",1):
            release = self.upload(scheduled_at="2035-01-01T10:15:00Z", draft=True,content_type="short")
        self.assertTrue(release["draft"])
        self.assertEqual(release["tag_name"],"mytube/v1/sample/public/part-001-of-003")
        self.assertEqual(len([m for m,p,d in self.calls if m=="PATCH"]),3)
        self.assertFalse(any(m=="PUT" or p.endswith("/issues") for m,p,d in self.calls))
        self.assertEqual(len(self.requests),4)
        self.assertEqual(manage_videos.parse_metadata(release["body"])["type"],"short")


if __name__=="__main__":
    unittest.main()
