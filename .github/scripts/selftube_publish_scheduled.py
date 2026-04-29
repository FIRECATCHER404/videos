import json
import os
import re
import sys
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request


TAG_PREFIX = "selftube/v1/"


def request_json(method: str, path: str, token: str, data: dict | None = None):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "SelfTube-Scheduled-Publish",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    request = urllib.request.Request(f"https://api.github.com{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read()
            if not payload:
                return None
            return json.loads(payload.decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub {error.code}: {detail}") from error


def parse_metadata(body: str | None) -> dict:
    if not body:
        return {}
    match = re.search(r"<!--\s*selftube:([\s\S]*?)\s*-->", body)
    if not match:
        return {}
    try:
        parsed = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def all_releases(repo: str, token: str) -> list[dict]:
    releases: list[dict] = []
    for page in range(1, 21):
        result = request_json("GET", f"/repos/{repo}/releases?per_page=100&page={page}", token)
        if not isinstance(result, list):
            break
        releases.extend(result)
        if len(result) < 100:
            break
    return releases


def publish_release(repo: str, token: str, release: dict) -> None:
    release_id = release["id"]
    request_json("PATCH", f"/repos/{repo}/releases/{release_id}", token, {"draft": False})


def issue_term(metadata: dict) -> str | None:
    content_id = str(metadata.get("id") or "").strip()
    if not content_id:
        return None
    content_type = str(metadata.get("type") or "video").strip().lower()
    if content_type not in {"post", "playlist"}:
        content_type = "video"
    return f"{content_type}:{content_id}"


def ensure_issue(repo: str, token: str, metadata: dict, release: dict) -> None:
    term = issue_term(metadata)
    if not term:
        return
    query = urllib.parse.quote(f"repo:{repo} {term} in:title")
    result = request_json("GET", f"/search/issues?q={query}", token)
    if isinstance(result, dict) and result.get("items"):
        return
    title = str(metadata.get("title") or term)
    request_json("POST", f"/repos/{repo}/issues", token, {
        "title": term,
        "body": f"Comments for {title}\n\nRelease: {release.get('html_url', '')}",
    })


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not token or not repo:
        print("Missing GitHub Actions environment.")
        return 1

    now = datetime.now(timezone.utc)
    published = 0
    for release in all_releases(repo, token):
        tag = str(release.get("tag_name") or "")
        if not tag.startswith(TAG_PREFIX) or not release.get("draft"):
            continue
        metadata = parse_metadata(release.get("body"))
        scheduled_at = parse_time(metadata.get("scheduledAt"))
        if not scheduled_at or scheduled_at > now:
            continue
        publish_release(repo, token, release)
        ensure_issue(repo, token, metadata, release)
        published += 1
        print(f"Published scheduled release: {tag}")

    print(f"Published {published} scheduled release(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
