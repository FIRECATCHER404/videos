"""Isolated creator setup, publication and migration checks."""
import base64
import json
import unittest
from unittest.mock import patch

import setup_channel as setup
from mytube_config import make_profile
import upload_videos as uploader


class ChannelTests(unittest.TestCase):
    def test_creator_identity(self):
        current = make_profile("Original","channel","Neo",legacyReleases=[25],frames={"25":"art"},releasePlayback=[25])
        self.assertEqual(current["name"],"Neo's MyTube")
        data = dict(owner="Original",repo="channel",creator="Sam")
        self.assertEqual(setup.configured(data,current)["legacyReleases"],[25])
        self.assertEqual(setup.configured(data,current)["releasePlayback"],[25])
        updated = setup.configured(dict(data,owner="Another"),current)
        self.assertEqual(updated["name"],"Sam's MyTube")
        self.assertEqual(updated["frames"],{})
        self.assertEqual(updated["releasePlayback"],[])
        self.assertEqual(updated["legacyReleases"],[])
        self.assertEqual(updated["site"],"https://another.github.io/channel/")
        with patch.object(uploader,"CHANNEL",current):
            self.assertEqual(uploader.parse_tag("historic/v1/item/public",25)["id"],"item")
            self.assertIsNone(uploader.parse_tag("historic/v1/item/public",99))
            self.assertEqual(uploader.parse_tag("mytube/v1/second/public",99)["id"],"second")

    def test_profile(self):
        data = make_profile("Sam","sam.github.io","Sam & Co",description="</script><script>oops",
                            theme="light",layout="list",accent="#123456",site="https://example.org/tv")
        self.assertEqual(data["pages"],"https://sam.github.io/")
        self.assertEqual(data["site"],"https://example.org/tv/")
        files = setup.files(data)
        self.assertNotIn("docs/channel-art.json",files)
        html = files["docs/index.html"]
        self.assertIn("<title>Sam &amp; Co's MyTube</title>",html)
        self.assertNotIn("</script><script>oops",html)
        self.assertIn('"theme":"light"',html)
        self.assertNotIn("Neo's MyTube",html)
        for site in ["https://user@host/","javascript:void(0)","https://host/?bad"]:
            with self.assertRaises(ValueError):
                make_profile("Sam","tube","Sam",site=site)

    def test_protect_template(self):
        with self.assertRaises(ValueError):
            setup.publish(make_profile(*setup.TEMPLATE.split("/"),"Sam"),"fake")

    def test_public_files(self):
        for sample in ["AIza"+"A"*35, "ghp_"+"x"*36, "-----BEGIN "+"PRIVATE KEY-----"]:
            with self.assertRaises(ValueError) as caught:
                setup.build_site.checked_public('const key = "'+sample+'";')
            self.assertNotIn(sample, str(caught.exception))
        html = setup.files(make_profile("Sam","tv","Sam"))["docs/index.html"]
        self.assertNotIn("identitytoolkit.googleapis.com",html)
        self.assertIn("https://tmt-nexus-likes.web.app",html)

    def test_publish(self):
        for exists in (False,True):
            with self.subTest(existing=exists):
                profile = make_profile("Sam","tv","Sam",listed=not exists)
                url = setup.GITHUB_API+"/repos/Sam/tv"
                requests = []
                def respond(method,target,token,data=None):
                    self.assertTrue(target.startswith(url))
                    path = target[len(url):]
                    requests.append((method,path,data))
                    if method=="GET":
                        if not path:
                            return dict(default_branch="main",private=False,full_name="Sam/tv",
                                        permissions={"admin":True},has_issues=True)
                        if path=="/pages" or path.startswith("/contents/docs/channel-art.json"):
                            if not exists:
                                raise setup.GitHubError("GitHub 404: Not Found")
                            return {"source":{"branch":"main","path":"/docs"}}
                        if path=="/contents/mytube.json?ref=initial":
                            return {"content":base64.b64encode(json.dumps(profile).encode())}
                        if path=="/contents/assets/likes.js?ref=initial":
                            return {"sha":setup.OLD_LIKES_BLOB if exists else "custom"}
                        return {"/git/ref/heads/main":{"object":{"sha":"initial"}},
                                "/git/commits/initial":{"tree":{"sha":"tree"}},
                                "/topics":{"names":["art","mytube-channel"] if exists else ["art"]}}[path]
                    return {"sha":"updated"}
                with patch.object(setup,"request_json",side_effect=respond):
                    self.assertEqual(setup.publish(profile,"fake"),profile["pages"])
                tree = next(d for m,p,d in requests if p=="/git/trees")
                paths = {item["path"] for item in tree["tree"]}
                self.assertEqual("assets/likes.js" in paths,exists)
                if exists:
                    updated = next(item["content"] for item in tree["tree"] if item["path"]=="assets/likes.js")
                    self.assertIn("https://tmt-nexus-likes.web.app",updated)
                self.assertEqual("docs/channel-art.json" in paths,not exists)
                self.assertTrue({"mytube.json","docs/index.html","docs/.nojekyll"} <= paths)
                self.assertIn(("PATCH","/git/refs/heads/main",{"sha":"updated","force":False}),requests)
                self.assertEqual(any(m=="POST" and p=="/pages" for m,p,d in requests),not exists)
                self.assertEqual(requests[-1],("PUT","/topics",{"names":["art"] if exists else ["art","mytube-channel"]}))


if __name__=="__main__":
    unittest.main()
