"""Offline checks for the channel editor's file handling and GitHub writes."""
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import build_site
import channel_art as art


class PictureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root/"personal image.jpg"
        tags = Image.Exif()
        tags[274] = 6
        tags[270] = "private detail"
        Image.new("RGB",(1200,600),"navy").save(self.source,exif=tags)
        self.picture = art.encode_picture(self.source,"avatar")

    def test_preview_and_roundtrip(self):
        raw = base64.b64decode(self.picture["src"][len(art.PREFIX):])
        self.assertNotIn(b"private detail",raw)
        self.assertEqual(art.decode_picture(self.picture).size,(320,640))
        config = self.root/"channel-art.json"
        (self.root/"index.html").write_bytes((build_site.ROOT/"index.html").read_bytes())
        with patch.object(art,"ART_FILE",config),patch.object(build_site,"ROOT",self.root):
            output = art.save_local({"avatar":self.picture},{"avatar","home"})
            document = output.read_text(encoding="utf-8")
            self.assertIn(self.picture["src"],document)
            self.assertNotIn(self.source.name,document)
            self.assertNotIn(str(self.root),document)
            self.assertEqual(art.parse_art(config.read_bytes()),({"avatar":self.picture},{"avatar","home"}))
            art.save_local({}, set())
            self.assertNotIn(self.picture["src"],output.read_text(encoding="utf-8"))

    def test_file_validation(self):
        bad = self.root/"bad.png"
        bad.write_bytes(b"not an image")
        with self.assertRaises(OSError):
            art.encode_picture(bad,"home")
        for pic in (dict(self.picture,x=-1),dict(self.picture,src="https://example.org/other.png")):
            with self.assertRaises(ValueError):
                art.parse_art(json.dumps({"version":1,"images":{"home":pic}}))

    @patch.object(art,"get_default_branch",return_value="main")
    @patch.object(art,"request_json")
    def test_single_commit_preserves_unedited_pictures(self,request,branch):
        original = {"version":1,"images":{"avatar":self.picture,"banner":self.picture}}
        encoded = base64.b64encode(json.dumps(original).encode()).decode()
        request.side_effect = [{"sha":"current","content":""},{"content":encoded},{"commit":{}}]
        new = dict(self.picture,x=25,y=72)
        result = art.publish("fake",{"watch":new,"home":new},{"watch","home","banner"})
        self.assertEqual(result,{"avatar":self.picture,"watch":new,"home":new})
        self.assertEqual(request.call_count,3)
        method,url,_,data = request.call_args.args
        self.assertEqual((method,url),("PUT",art.API+"/contents/videos/channel-art.json"))
        self.assertEqual(data["sha"],"current")
        self.assertEqual(data["branch"],"main")
        self.assertEqual(json.loads(base64.b64decode(data["content"])),{"version":1,"images":result})

    @patch.object(art,"get_default_branch",return_value="main")
    @patch.object(art,"request_json",side_effect=art.GitHubError("GitHub 403: denied"))
    def test_failed_read_cannot_overwrite_art(self,request,branch):
        with self.assertRaises(art.GitHubError):
            art.publish("fake",{},{"home"})
        self.assertEqual(request.call_count,1)
        self.assertEqual(request.call_args.args[0],"GET")
