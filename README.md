# Neo's MyTube

[**Watch the channel**](https://firecatcher404.github.io/videos/)

[**Create your channel**](https://github.com/FIRECATCHER404/MyTube/generate) · [Browse The MyTube Nexus](https://tmt-nexus.github.io/)

One public GitHub repository holds your player, profile, pictures, release assets, playback copies and discussion threads. The template starts empty. You can use and customize the MyTube code for your own website. Each creator keeps their own videos, pictures and other content.

## Start a channel

1. Click **Create your channel** and make a **public** repository under your account. Choose a short name such as `cinema`. Download your new repository as a ZIP and extract it, or clone it.
2. Install Python 3.10 or later with Tk, FFmpeg and FFprobe. Sign in with `gh auth login` or use the GitHub token field. Open a terminal in your extracted channel folder and run
   ```powershell
   python -m pip install Pillow
   python setup_channel.py
   ```
3. Enter the GitHub owner and repository name, your name and a bio. MyTube automatically names the channel after you. Entering **Sam** gives you **Sam's MyTube**. Pick an accent color, theme and video layout. Leave the website blank to use GitHub Pages. **Preview** opens a local build. **Save locally** configures your tools without publishing.
4. Choose **Publish to GitHub**. The tool checks that you administer a MyTube template copy, updates the player and profile, enables Issues and serves `/docs` from the default branch. Your address will normally be `https://yourname.github.io/cinema/`. Allow time for deployment. Restart any open tools after setup.
5. Run `python upload_videos.py` to add your videos. Open **Channel pictures** to change the art. For the embedded comment editor, install [Utterances](https://github.com/apps/utterances) on your channel repository.

### Listing your channel

Select **List my public channel on The MyTube Nexus** during setup and publish. This sets the `mytube-channel` topic and your listing preference in `mytube.json`. The [directory](https://github.com/tmt-nexus/tmt-nexus.github.io) checks GitHub twice an hour. Indexing and caches can delay changes. Uncheck and republish to leave. Nexus verifies each channel profile against its repository and links to the creator’s chosen HTTPS website. It shows channels only. Saved channels stay in your browser.

### Your own website

Enter the public HTTPS folder of your website in setup to use it for sharing and discovery. Publish, then copy `dist/index.html` to that folder. The player loads videos and comments from your channel repository and pictures from its Pages site. Copy the HTML again when you change the theme or player. You can also keep the normal Pages URL and embed it in a site that supports frames.

```html
<iframe src="https://yourname.github.io/cinema/" title="My video channel"
        width="100%" height="800" allowfullscreen></iframe>
```

Edit `custom.css` for more control. For example, `.banner { border-radius: 0 }` changes the banner corners. The full HTML, CSS and JavaScript source is editable. The player build includes your stylesheet. Run `python build_site.py` for a local build, or `python setup_channel.py --publish` to publish your saved profile, stylesheet and rebuilt player. Commit source edits separately if you want to keep them in the repository. The setup tool commits directly to GitHub. With a Git checkout, pull remote changes before pushing further edits.

### Access and privacy

Use credentials for the channel repository only. Setup needs administration, Pages, Contents and Issues write access. Subsequent uploads need Contents and Issues write access. Tools can read `GITHUB_TOKEN`, `GH_TOKEN`, GitHub CLI or the Git credential helper. Keep tokens out of public files. The player runs without your credentials. GitHub public API, storage and Pages limits apply. For a larger library use **Quick publish** to skip extra Pages video copies when the source is compatible.



## Change channel pictures

Double-click **MyTube Pictures.pyw** on Windows, choose **Profile picture and banner** in Channel setup, or open **Channel pictures** in the uploader. The editor previews the avatar and banner together. It uses Python 3.10+ with Tk and Pillow.

```powershell
python -m pip install Pillow
python channel_art.py
```

1. Use **Load published** to start with the current live pictures if this is a fresh copy of the tool.
2. Select **Channel banner**, **Profile picture**, **Home background** or **Watch background** and use the matching **Choose** button. Adjust the horizontal and vertical position. Toggle **Phone preview** to check the narrower crop. **Use on both pages** copies the current background and position to the other page.
3. **Save & preview locally** writes your choices to `channel-art.json` and opens the rebuilt `dist/index.html`. It does not post anything. The browser dims page backgrounds behind text.
4. **Publish to GitHub** updates the edited pictures in `docs/channel-art.json` and starts the Pages deployment. Reload the site after deployment. To remove an override, use **Restore default** and publish again.

The editor takes the first frame of PNG, WebP, JPEG, BMP and GIF files, applies orientation and makes a smaller WebP without the original file metadata. Original files and GitHub profile settings stay unchanged. Publish only pictures you want in public Git history. The tool uses the uploader's GitHub credentials with write access to the Pages repository. The token is never included in the website or picture file.

## Your library

[History](https://tmt-nexus.github.io/library/?view=history) and [Liked videos](https://tmt-nexus.github.io/library/?view=liked) combine public videos and Shorts across channels on this browser. Visit channels through Nexus to save activity automatically. When watching directly on a creator website, open History, Liked videos or The MyTube Nexus from that channel to include its existing activity. Allow the new tab to open. File previews and blocked popups keep a local library.

Watch later and drafts stay separate for each creator. Your library stays in browser storage. Each channel can sync only its own entries. Clearing History on Nexus clears all synced channels and leaves your likes intact.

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
3. In **Settings**, check the repository and token. The app looks for `GITHUB_TOKEN`, `GH_TOKEN`, GitHub CLI or a saved Git credential. Pasting a token is also supported. MyTube saves the owner and repository only. Your channel profile controls the destination for both releases and Pages files.
4. Choose **Upload queue**. The activity tab logs preparation and publication. The progress bar, speed and ETA measure release assets. Other work like publishing Pages may continue after 100%. Retry the queue to skip completed rows.

Two release assets can transfer at once while one browser copy is prepared. Compatible H.264 MP4 files with AAC or no audio up to 720p, 30 fps and 48 MiB can be reused directly for Pages. **Quick publish** skips the extra Pages media file for compatible MP4s. It uses more viewer bandwidth and Discord may not play the preview. Normal uploads prefer the small browser copy and fall back to the release asset.

Long videos split into 20-minute parts by default. A 59-minute upload plays as one video. Parts above the release size limit are compressed to temporary H.264 copies targeting about 1.85 GiB. Local originals stay untouched.

Uploads use temporary drafts and check asset sizes before publishing. A failed or cancelled transfer attempts to remove only its staging drafts. Cancellation may wait on a network request. Final publication cannot be stopped mid-swap. **Replace existing ID** removes old releases and tags after staging. There is no atomic swap across multiple releases. If finalization fails, inspect the drafts and the activity log before retrying.

## Comments

**Add a comment** opens Utterances for GitHub sign-in and posting. Install [Utterances](https://github.com/apps/utterances) on the video repository for the embedded editor. The GitHub link opens the issue directly. Existing issues, reactions and moderation rules remain in use.

The reader sorts by top, newest or oldest, shows creator badges, and turns timestamps like `1:24` into seek buttons. Use **Draft** or **Reply** to save text in this browser and optionally insert the current playback time. **Copy & continue** copies the text. Paste it into the embedded GitHub editor and submit there. Keep the generated reply link for threaded display. Refresh the discussion to see new replies. Each request reads up to 100 comments. Sorting applies to loaded comments.

The included Automod action checks new and edited comments. Review `.github/mytube-automod.json` before enabling Actions. The default rules remove blocked comments and post a moderation notice.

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
