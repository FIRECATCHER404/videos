"""Photo posts, draft failure isolation, and first-run diagnostics."""
import json
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image

import post_content as posts
import mytube_config as config
import setup_channel


class PhotoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        source = Path(temp.name)/"private-location.png"
        Image.new("RGB",(2100,700),"blue").save(source)
        self.form = posts.ContentForm("creator","tv","unused","post","holiday","Holiday","",
                                      False,False,[],((source,"Blue sky"),(source,"Second photo")))
        for method in ("initialize_empty_repository","ensure_content_issue"):
            mock = patch.object(posts,method)
            mock.start()
            self.addCleanup(mock.stop)

    def test_publish_gallery(self):
        uploaded = []
        def asset(url,token,path,log,release_api):
            with Image.open(path) as img:
                self.assertEqual(img.format,"WEBP")
                self.assertEqual(img.width,2048)
            uploaded.append(path.name)
        responses = [{"id":51,"upload_url":"https://example.org/draft"},{"id":51,"draft":False}]
        with patch.object(posts,"find_existing",return_value=[]),patch.object(posts,"upload_asset",side_effect=asset), \
                patch.object(posts,"request_json",side_effect=responses) as api:
            posts.create_content_release(self.form,lambda *a:None)
        self.assertEqual(sorted(uploaded),["photo-01.webp","photo-02.webp"])
        draft=api.call_args_list[0].args[-1]
        self.assertTrue(draft["draft"])
        self.assertNotIn("private-location",draft["body"])
        metadata=json.loads(draft["body"].split("mytube:",1)[1].split(" -->",1)[0])
        self.assertEqual([im["alt"] for im in metadata["images"]],["Blue sky","Second photo"])
        self.assertEqual(api.call_args.args[-1],dict(draft=False,tag_name="mytube/v1/holiday/public"))

    def test_failed_upload_keeps_existing(self):
        with patch.object(posts,"find_existing",return_value=[{"id":42}]), \
             patch.object(posts,"delete_release") as delete, \
             patch.object(posts,"upload_asset",side_effect=OSError("retry")), \
             patch.object(posts,"request_json",side_effect=[{"id":51,"upload_url":"draft"},None]) as api:
            with self.assertRaises(OSError):
                posts.create_content_release(replace(self.form,replace_existing=True),lambda *a:None)
            delete.assert_not_called()
            self.assertEqual(api.call_args.args[0],"DELETE")
            self.assertTrue(api.call_args.args[1].endswith("/51"))

    def test_playlist_and_bad_image(self):
        playlist = replace(self.form,photos=(),content_type="playlist",playlist_items=["test"])
        self.assertIn('"items":["test"]',posts.content_metadata(playlist))
        self.assertNotIn('"images"',posts.content_metadata(playlist))
        invalid = replace(self.form,photos=((Path(__file__),"no"),))
        with patch.object(posts,"request_json") as api, self.assertRaises(OSError):
            posts.create_content_release(invalid,lambda *a:None)
        api.assert_not_called()

    def test_first_run_and_status(self):
        self.assertIn("setup_channel.py",config.describe({"owner":""}))
        profile=config.make_profile("Sam","TV","Sam",listed=True)
        summary=config.describe(profile)
        for expected in ["https://sam.github.io/TV/","Sam/TV/settings/pages","?channel=Sam/TV","post_short.py","post_video.py"]:
            self.assertIn(expected,summary)
        with patch.object(setup_channel.urllib.request,"urlopen") as req:
            response=req.return_value.__enter__.return_value
            response.read.return_value=json.dumps(profile).encode()
            self.assertTrue(setup_channel.pages_live(profile))
            response.read.return_value=b"{}"
            self.assertFalse(setup_channel.pages_live(profile))

    def test_import_previous_channel(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/"mytube.json"
            profile = config.make_profile("Creator","tv","Sam",listed=True, legacyReleases=[123])
            source.write_text(json.dumps(profile),encoding="utf8")
            source.with_name("custom.css").write_text("body { color: lime }",encoding="utf8")
            restored,css = setup_channel.import_settings(source)
            self.assertEqual(restored,profile)
            self.assertEqual(css,"body { color: lime }")
            source.write_text('{"owner":"","repo":""}',encoding="utf8")
            with self.assertRaises(ValueError):
                setup_channel.import_settings(source)
