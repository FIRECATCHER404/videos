# SelfTube videos

This repository stores SelfTube video releases.

## Comment Automod

Utterances comments are stored as GitHub issue comments in this repo. The SelfTube Automod workflow checks new and edited comments on `video:*` issues, deletes comments that match `.github/selftube-automod.json`, and posts a short moderation notice.

To change what gets blocked, edit:

```text
.github/selftube-automod.json
```

The default config exempts repo owners, members, and collaborators.
