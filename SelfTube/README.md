# SelfTube

[Watch Neoj on SelfTube](https://firecatcher404.github.io/videos/). The site reads the public releases in [FIRECATCHER404/videos](https://github.com/FIRECATCHER404/videos). Playback and comments need internet access.

## Change channel pictures

Open **Channel pictures** at the top of the uploader, or run the editor directly in this folder. It uses Python 3.10+ with Tk and Pillow.

```powershell
python -m pip install Pillow
python channel_art.py
```

1. Use **Load published** to start with the current live pictures if this is a fresh copy of the tool.
2. Select **Channel banner**, **Profile picture**, **Home background** or **Watch background** and click **Choose picture**. Adjust the horizontal and vertical position. Toggle **Phone preview** to check the narrower crop. **Use on both pages** copies the current background and position to the other page.
3. **Save & preview locally** writes your choices to `channel-art.json` and opens the rebuilt `dist/index.html`. It does not post anything. The browser dims page backgrounds behind text.
4. **Publish to GitHub** updates the edited pictures in `FIRECATCHER404/FIRECATCHER404.github.io` and starts the Pages deployment. Reload the site after deployment. To remove an override, use **Restore default** and publish again.

The editor takes the first frame of PNG, WebP, JPEG, BMP and GIF files, applies orientation and makes a smaller WebP without the original file metadata. Original files and GitHub profile settings stay unchanged. Publish only pictures you want in public Git history. The tool uses the uploader's GitHub credentials with write access to the Pages repository. The token is never included in the website or picture file.

## Build the site

The editable site is `index.html` plus `assets/`. The channel name, repository and site URL are in [assets/library.js](assets/library.js). Rebuild the drop-in HTML after editing the site.

```powershell
python build_site.py
```

Open `dist/index.html` locally for the single-file player. For GitHub Pages, put `dist/index.html` at `videos/index.html` and `preview.svg` at `videos/preview.svg`. The hosted page reads `videos/channel-art.json` on top of its defaults. Keep the published picture file and the existing `watch/`, `embed/` and `media/` directories. Build from the stock picture file for a new deployment so that resetting an override returns to the original art. Building locally does not publish anything.

## Watch

- Search titles, descriptions, IDs and chapters. Sort by date or length. Play all follows the selected order. The three themes, Watch later, history, progress, likes and comment drafts are browser-local.
- Click a card to play. Use **Share** for a normal link or a timestamp. The Discord option uses the generated share page. **Download original** links to the release asset, which may have been compressed to fit the size limit.
- `/` focuses search. `K` or Space plays and pauses. `J` and `L` jump ten seconds. Arrow keys jump five seconds. `0` through `9` seek in tenths. `M` mutes, `C` toggles captions, `T` switches theater mode and `F` toggles fullscreen.
- Public uploads appear in the catalog. Unlisted releases still work via `?video=my-id` or `?short=my-id`. **Unlisted content is public to anyone with the link or access to the repository.** Future and draft releases stay off the player.
- GitHub results are cached for ten minutes. Use Refresh to fetch new releases immediately.

## Upload

Use Python 3.10+ with Tk, FFmpeg and FFprobe on PATH.

```powershell
python upload_videos.py
```

1. Choose **Add videos** or press Ctrl+O. Select multiple files to build a queue. Select a row to edit its title, description, ID, section, visibility, thumbnail, chapters and captions. Each row keeps its own settings until you close the window.
2. Use **Pick frame** to choose the thumbnail, browse for an image, or leave it blank for an automatic frame. A supplied image overrides automatic generation.
3. In **Settings**, check the repository and token. The app looks for `GITHUB_TOKEN`, `GH_TOKEN`, GitHub CLI or a saved Git credential. Pasting a token is also supported. SelfTube saves the owner and repository only. The token needs release access and issue creation on the videos repo, plus contents access on `FIRECATCHER404/FIRECATCHER404.github.io` for media and cards.
4. Choose **Upload queue**. The activity tab logs preparation and publication. The progress bar, speed and ETA measure release assets. Other work like publishing Pages may continue after 100%. Retry the queue to skip completed rows.

Two release assets can transfer at once while one browser copy is prepared. Compatible H.264 MP4 files with AAC or no audio up to 720p, 30 fps and 48 MiB can be reused directly for Pages. **Quick publish** skips the extra Pages media file for compatible MP4s. It uses more viewer bandwidth and Discord may not play the preview. Normal uploads prefer the small browser copy and fall back to the release asset.

Long videos split into 20-minute parts by default. A 59-minute upload plays as one video. Parts above the release size limit are compressed to temporary H.264 copies targeting about 1.85 GiB. Local originals stay untouched.

Uploads use temporary drafts and check asset sizes before publishing. A failed or cancelled transfer attempts to remove only its staging drafts. Cancellation may wait on a network request. Final publication cannot be stopped mid-swap. **Replace existing ID** removes old releases and tags after staging. There is no atomic swap across multiple releases. If finalization fails, inspect the drafts and the activity log before retrying.

## Comments

**Add a comment** opens Utterances for GitHub sign-in and posting. Install [Utterances](https://github.com/apps/utterances) on the video repository for the embedded editor. The GitHub link opens the issue directly. Existing issues, reactions and moderation rules remain in use.

The reader sorts by top, newest or oldest, shows creator badges, and turns timestamps like `1:24` into seek buttons. Use **Draft** or **Reply** to save text in this browser and optionally insert the current playback time. **Copy & continue** copies the text. Paste it into the embedded GitHub editor and submit there. Keep the generated reply link for threaded display. Refresh the discussion to see new replies. Each request reads up to 100 comments. Sorting applies to loaded comments.

## Other tools

| Command | Purpose |
| --- | --- |
| `python post_video.py` | Open the video uploader |
| `python post_short.py` | Start with Shorts selected |
| `python scheduled_upload.py` | Prepare timed drafts for the existing GitHub Action |
| `python post_playlist.py` | Create a playlist from video IDs |
| `python post_post.py` | Publish a channel post |
| `python manage_videos.py` | Edit or delete existing releases |

Use `YYYY-MM-DD HH:MM` in local time for scheduled uploads. The repository Action checks drafts every five minutes. Scheduled drafts require new IDs and use release playback after publication. They do not publish public media or Discord cards in advance.

Use one chapter per line, such as `0:00 Intro` or `1:25 Building`. Upload captions as UTF-8 WebVTT files. Small tracks are embedded in release metadata for cross-origin playback and synchronized across parts. Large tracks remain downloadable assets and can be blocked by browser cross-origin rules.

## Checks

```powershell
python -m unittest discover -s tests -v
python build_site.py
python tests/browser_smoke.py
```

The upload suite uses FFmpeg, a loopback HTTP server and simulated GitHub metadata. The browser checks require the Python Playwright package and installed Chrome. They run against both builds with isolated release and comment fixtures. Neither suite writes to GitHub.
