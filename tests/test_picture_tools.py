"""Exercise the real Tk widgets without the optional Pillow/Tk bridge."""
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image, features

import channel_art
import picture_tools
import post_content
import setup_channel
from mytube_config import make_profile


class Diagnostics(unittest.TestCase):
    def test_missing_pillow(self):
        with patch.dict(sys.modules, {"PIL": None}):
            message = picture_tools.picture_problem()
            self.assertIn("Pillow is missing", message)
            self.assertIn(str(Path(sys.executable).parent), message)
            with self.assertRaisesRegex(ValueError, "Pillow is missing"):
                channel_art.PictureEditor()

    def test_missing_codec(self):
        with patch.object(features, "check", side_effect=lambda name: name != "webp"):
            self.assertIn("lacks WebP support", picture_tools.picture_problem())


@unittest.skipIf(sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
                 "Tk needs a display or Xvfb")
class PictureWidgets(unittest.TestCase):
    def setUp(self):
        blocked = patch.dict(sys.modules, {"PIL.ImageTk": None, "PIL._imagingtk": None})
        blocked.start()
        self.addCleanup(blocked.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"test.png"
        sample = Image.new("RGBA", (60, 45), (22, 95, 140, 255))
        sample.putpixel((0, 0), (0, 0, 0, 0))
        sample.save(self.path)

    def hidden_root(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        return root

    def test_studio_opens_both_tools(self):
        root = self.hidden_root()
        profile = make_profile("Sam", "tv", "Sam")
        with patch.object(setup_channel, "read_profile", return_value=profile), \
                patch.object(setup_channel, "remote", return_value=("Sam", "tv")), \
                patch.object(setup_channel.subprocess, "Popen") as launch, \
                patch.object(setup_channel.messagebox, "showerror") as error:
            studio = setup_channel.Setup(root)
            for button in studio.actions:
                if button.cget("text") in ("Create post", "Profile picture and banner"):
                    button.invoke()
            error.assert_not_called()
            self.assertEqual([Path(c.args[0][1]).name for c in launch.call_args_list],
                             ["post_post.py", "MyTube Pictures.pyw"])

    def test_editor_draws_and_recrops(self):
        root = self.hidden_root()
        with patch.object(channel_art, "parse_art", return_value=({}, set())), \
                patch.object(channel_art.filedialog, "askopenfilename", return_value=str(self.path)):
            editor = channel_art.PictureEditor(root)
            editor.root.withdraw()
            editor.choose()
            photo = editor.previews["banner"][-1]
            self.assertEqual((photo.width(), photo.height()), (636, 109))
            self.assertGreater(photo.get(300, 50)[2], 125)
            editor.mobile.set(True)
            editor.draw()
            self.assertEqual(editor.previews["banner"][-1].width(), 376)
            editor.tabs.select(1)
            editor.select()
            editor.choose()
            self.assertEqual(editor.previews["avatar"][-1].width(), 58)
            editor.tabs.select(2)
            editor.select()
            editor.choose()
            editor.use_both()
            self.assertEqual(editor.images["home"], editor.images["watch"])
            self.assertEqual(editor.pending, set(channel_art.FIELDS))

    def test_transparent_thumbnail_and_text_without_pillow(self):
        with patch.object(post_content, "get_default_token", return_value=""), \
                patch.dict(sys.modules, {"PIL": None}), \
                patch.object(post_content.messagebox, "showerror") as error:
            poster = post_content.ContentPoster("post")
            poster.root.withdraw()
            self.addCleanup(poster.root.destroy)
            poster.owner.set("Sam")
            poster.repo.set("tv")
            poster.token.set("local-test")
            poster.title.set("Testing")
            poster.body.insert("1.0","Text only")
            with patch.object(post_content, "check_target"):
                self.assertEqual(poster.read_form().photos, ())
            poster.add_images()
            self.assertIn("Pillow is missing", error.call_args.args[1])
        with patch.object(post_content.filedialog, "askopenfilenames", return_value=[str(self.path)]):
            poster.add_images()
        photo = poster.photos[0][-1]
        self.assertTrue(photo.transparency_get(0, 0))
        self.assertEqual(photo.get(1, 1), (22, 95, 140))
        poster.remove_image()
        self.assertFalse(poster.photos)
