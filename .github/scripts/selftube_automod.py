import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path


DEFAULT_CONFIG = {
    "enabled": True,
    "mode": "delete",
    "notice_comment": True,
    "moderate_issue_title_prefixes": ["video:", "post:", "playlist:"],
    "exempt_author_associations": ["OWNER", "MEMBER", "COLLABORATOR"],
    "blocked_terms": [],
    "blocked_patterns": [],
}

LEET_TRANSLATION = str.maketrans(
    {
        "0": "o",
        "1": "i",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "@": "a",
        "$": "s",
        "!": "i",
    }
)

NOTICE_MARKER = "<!-- selftube-automod-notice -->"


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) else {}


def load_config() -> dict:
    config = dict(DEFAULT_CONFIG)
    config_path = Path(os.environ.get("SELFTUBE_AUTOMOD_CONFIG", ".github/selftube-automod.json"))
    if config_path.is_file():
        config.update(load_json(config_path))
    return config


def canonical_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower()).translate(LEET_TRANSLATION)
    return "".join(character for character in normalized if not unicodedata.combining(character))


def normalize_text(value: str) -> str:
    normalized = canonical_text(value)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    normalized = re.sub(r"(.)\1{2,}", r"\1\1", normalized)
    return normalized.strip()


def compact_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", normalize_text(value))


def obfuscated_term_match(body: str, term: str) -> bool:
    compact_term = compact_text(term)
    if len(compact_term) < 4:
        return False
    source = canonical_text(body)
    repeated_letters = [f"{re.escape(character)}+" for character in compact_term]
    pattern = r"\b" + r"[^a-z0-9]*".join(repeated_letters) + r"\b"
    return bool(re.search(pattern, source))


def term_matches(body: str, terms: list[str]) -> list[str]:
    normalized_body = f" {normalize_text(body)} "
    matches: list[str] = []
    for raw_term in terms:
        term = normalize_text(str(raw_term))
        if not term:
            continue
        padded_term = f" {term} "
        if padded_term in normalized_body:
            matches.append(str(raw_term))
            continue
        if obfuscated_term_match(body, term):
            matches.append(str(raw_term))
    return matches


def pattern_matches(body: str, patterns: list[str]) -> list[str]:
    matches: list[str] = []
    for pattern in patterns:
        try:
            if re.search(str(pattern), body, re.IGNORECASE | re.MULTILINE):
                matches.append(str(pattern))
        except re.error as error:
            print(f"Invalid blocked pattern skipped: {pattern!r}: {error}")
    return matches


def request_json(method: str, path: str, token: str, data: dict | None = None):
    url = f"https://api.github.com{path}"
    body = json.dumps(data).encode("utf-8") if data is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "SelfTube-Automod",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read()
            if not payload:
                return None
            return json.loads(payload.decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub {error.code}: {detail}") from error


def delete_comment(repo: str, comment_id: int, token: str) -> None:
    request_json("DELETE", f"/repos/{repo}/issues/comments/{comment_id}", token)


def post_notice(repo: str, issue_number: int, token: str) -> None:
    body = (
        f"{NOTICE_MARKER}\n"
        "Automod removed a comment because it matched this repository's comment rules."
    )
    request_json("POST", f"/repos/{repo}/issues/{issue_number}/comments", token, {"body": body})


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    event_path = os.environ.get("GITHUB_EVENT_PATH", "").strip()
    if not token or not repo or not event_path:
        print("Missing GitHub Actions environment.")
        return 1

    config = load_config()
    if not config.get("enabled", True):
        print("Automod is disabled.")
        return 0

    event = load_json(Path(event_path))
    issue = event.get("issue") or {}
    comment = event.get("comment") or {}
    comment_id = int(comment.get("id") or 0)
    issue_number = int(issue.get("number") or 0)
    issue_title = str(issue.get("title") or "")
    body = str(comment.get("body") or "")
    user = comment.get("user") or {}
    username = str(user.get("login") or "")
    user_type = str(user.get("type") or "")
    association = str(comment.get("author_association") or "").upper()

    prefixes = config.get("moderate_issue_title_prefixes")
    if prefixes is None:
        prefixes = [config.get("moderate_issue_title_prefix", "video:")]
    prefixes = [str(prefix) for prefix in prefixes if str(prefix)]
    if prefixes and not any(issue_title.startswith(prefix) for prefix in prefixes):
        print(f"Skipping issue without an allowed title prefix.")
        return 0
    if user_type == "Bot" or username.endswith("[bot]") or NOTICE_MARKER in body:
        print("Skipping bot/automod notice comment.")
        return 0
    if association in {str(item).upper() for item in config.get("exempt_author_associations", [])}:
        print(f"Skipping exempt author association: {association}.")
        return 0

    term_hits = term_matches(body, list(config.get("blocked_terms") or []))
    pattern_hits = pattern_matches(body, list(config.get("blocked_patterns") or []))
    if not term_hits and not pattern_hits:
        print("No blocked content found.")
        return 0

    print(f"Blocked comment by {username or 'unknown'} on issue #{issue_number}.")
    mode = str(config.get("mode") or "delete").lower()
    if mode == "log":
        print("Mode is log; no moderation action taken.")
        return 0

    if mode != "delete":
        raise RuntimeError(f"Unsupported automod mode: {mode}")
    if not comment_id or not issue_number:
        raise RuntimeError("Missing comment or issue number in event payload.")

    delete_comment(repo, comment_id, token)
    print("Deleted blocked comment.")
    if config.get("notice_comment", True):
        post_notice(repo, issue_number, token)
        print("Posted moderation notice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
