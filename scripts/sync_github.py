#!/usr/bin/env python3
"""Sync public GitHub profile and repositories into data/github.json.

Zero external dependencies (Python standard library only).
Uses GITHUB_TOKEN from the environment when available to avoid rate limits.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = ROOT / "data" / "github.json"
DEFAULT_USERNAME = "sagar-shelke"
API_BASE = "https://api.github.com"
RECENT_DAYS = 730  # 2 years; older repos stay available via toggle


def build_headers(accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {
        "Accept": accept,
        "User-Agent": "sagar-shelke-portfolio-sync/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def api_get(url: str, accept: str = "application/vnd.github+json") -> Any:
    req = urllib.request.Request(url, headers=build_headers(accept))
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = resp.read()
        if accept == "application/vnd.github.raw":
            return data.decode("utf-8", errors="replace")
        return json.loads(data.decode("utf-8"))


def clean_markdown(text: str) -> str:
    """Strip common Markdown syntax to produce a plain-text summary."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    text = re.sub(r"_([^_]+)_", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_readme_summary(owner: str, repo_name: str) -> str | None:
    """Fetch a repo README and return the first informative paragraph."""
    url = f"{API_BASE}/repos/{owner}/{repo_name}/readme"
    try:
        raw = api_get(url, accept="application/vnd.github.raw")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        return None

    if not isinstance(raw, str) or not raw.strip():
        return None

    # Ignore HTML comments and code fences
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    in_code = False
    paragraph_lines: list[str] = []

    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not stripped:
            if paragraph_lines:
                candidate = clean_markdown(" ".join(paragraph_lines))
                if len(candidate) >= 24:
                    return truncate(candidate, 220)
                paragraph_lines = []
            continue
        if (
            stripped.startswith("#")
            or stripped.startswith("---")
            or stripped.startswith("===")
            or stripped.startswith("|")
            or stripped.startswith("![")
            or stripped.startswith("[![")
            or stripped.startswith(">")
            or re.match(r"^[-*+]\s+", stripped)
            or re.match(r"^\d+\.\s+", stripped)
            or re.match(r"^(?:name|mis|roll(?:\s*no)?|author|id)\s*:", stripped, re.I)
            or stripped.startswith("<")
        ):
            if paragraph_lines:
                candidate = clean_markdown(" ".join(paragraph_lines))
                if len(candidate) >= 24:
                    return truncate(candidate, 220)
                paragraph_lines = []
            continue
        paragraph_lines.append(stripped)

    if paragraph_lines:
        candidate = clean_markdown(" ".join(paragraph_lines))
        if len(candidate) >= 24:
            return truncate(candidate, 220)
    return None


def fetch_languages(owner: str, repo_name: str) -> list[str]:
    """Return top language names ordered by byte count."""
    url = f"{API_BASE}/repos/{owner}/{repo_name}/languages"
    try:
        data = api_get(url)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        return []
    if not isinstance(data, dict):
        return []
    ordered = sorted(data.items(), key=lambda kv: kv[1], reverse=True)
    return [name for name, _ in ordered[:4]]


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(".,;:")
    return f"{cut}…"


def fetch_all_repos(username: str) -> list[dict[str, Any]]:
    repos: list[dict[str, Any]] = []
    page = 1
    while True:
        url = f"{API_BASE}/users/{username}/repos?sort=pushed&direction=desc&per_page=100&page={page}"
        batch = api_get(url)
        if not isinstance(batch, list) or not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def is_recent(pushed_at: str | None, now: datetime) -> bool:
    if not pushed_at:
        return False
    try:
        dt = datetime.fromisoformat(pushed_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (now - dt).days <= RECENT_DAYS


ACRONYMS = {
    "ai": "AI",
    "api": "API",
    "aws": "AWS",
    "bi": "BI",
    "btech": "B.Tech",
    "cli": "CLI",
    "css": "CSS",
    "gcp": "GCP",
    "html": "HTML",
    "js": "JS",
    "llm": "LLM",
    "pdf": "PDF",
    "sql": "SQL",
    "sy": "SY",
    "ts": "TS",
    "ui": "UI",
    "ux": "UX",
    "youtube": "YouTube",
}


def humanize_repo_name(name: str) -> str:
    cleaned = re.sub(r"[-_]+", " ", name).strip()
    words = []
    for word in cleaned.split():
        low = word.lower()
        if low in ACRONYMS:
            words.append(ACRONYMS[low])
        elif word.isupper() or any(ch.isupper() for ch in word[1:]):
            words.append(word)
        else:
            words.append(word.capitalize())
    return " ".join(words)


def build_snapshot(username: str) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    profile_raw = api_get(f"{API_BASE}/users/{username}")
    repos_raw = fetch_all_repos(username)

    portfolio_repo_name = f"{username}.github.io".lower()
    repos: list[dict[str, Any]] = []
    language_counts: dict[str, int] = {}
    total_stars = 0

    for r in repos_raw:
        name = r.get("name", "")
        owner = (r.get("owner") or {}).get("login") or username
        is_fork = bool(r.get("fork"))
        is_archived = bool(r.get("archived"))
        is_portfolio = name.lower() == portfolio_repo_name
        is_empty = int(r.get("size") or 0) == 0
        description = (r.get("description") or "").strip() or None
        pushed_at = r.get("pushed_at")
        stars = int(r.get("stargazers_count") or 0)
        forks = int(r.get("forks_count") or 0)
        primary_lang = r.get("language")
        topics = r.get("topics") or []
        homepage = (r.get("homepage") or "").strip() or None
        if homepage and not re.match(r"^https?://", homepage):
            homepage = f"https://{homepage}"

        # Enrich non-fork, non-portfolio, non-empty repos with README & languages
        readme_summary = None
        languages: list[str] = [primary_lang] if primary_lang else []
        if not is_fork and not is_portfolio and not is_empty:
            readme_summary = extract_readme_summary(owner, name)
            fetched_langs = fetch_languages(owner, name)
            if fetched_langs:
                languages = fetched_langs

        summary = description or readme_summary or None

        if not is_fork and not is_portfolio:
            total_stars += stars
            if primary_lang:
                language_counts[primary_lang] = language_counts.get(primary_lang, 0) + 1

        repos.append(
            {
                "id": r.get("id"),
                "name": name,
                "displayName": humanize_repo_name(name),
                "fullName": r.get("full_name") or f"{owner}/{name}",
                "url": r.get("html_url"),
                "homepage": homepage,
                "description": description,
                "readmeSummary": readme_summary,
                "summary": summary,
                "language": primary_lang,
                "languages": languages,
                "topics": topics,
                "stars": stars,
                "forks": forks,
                "isFork": is_fork,
                "isArchived": is_archived,
                "isPortfolioRepo": is_portfolio,
                "isEmpty": is_empty,
                "isRecent": is_recent(pushed_at, now),
                "createdAt": r.get("created_at"),
                "updatedAt": r.get("updated_at"),
                "pushedAt": pushed_at,
                "defaultBranch": r.get("default_branch") or "main",
            }
        )

    repos.sort(key=lambda item: item.get("pushedAt") or "", reverse=True)

    own_repos = [r for r in repos if not r["isFork"] and not r["isPortfolioRepo"]]
    top_languages = [
        {"name": name, "count": count}
        for name, count in sorted(language_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "syncedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": {
            "login": profile_raw.get("login") or username,
            "name": profile_raw.get("name") or username,
            "bio": (profile_raw.get("bio") or "").strip() or None,
            "avatarUrl": profile_raw.get("avatar_url"),
            "htmlUrl": profile_raw.get("html_url") or f"https://github.com/{username}",
            "blog": (profile_raw.get("blog") or "").strip() or None,
            "location": profile_raw.get("location"),
            "publicRepos": int(profile_raw.get("public_repos") or len(repos)),
            "followers": int(profile_raw.get("followers") or 0),
            "following": int(profile_raw.get("following") or 0),
            "updatedAt": profile_raw.get("updated_at"),
        },
        "stats": {
            "totalPublicRepos": len(repos),
            "ownRepos": len(own_repos),
            "recentOwnRepos": sum(1 for r in own_repos if r["isRecent"]),
            "forkedRepos": sum(1 for r in repos if r["isFork"]),
            "totalStars": total_stars,
            "topLanguages": top_languages,
        },
        "repos": repos,
    }


def strip_volatile(payload: dict[str, Any]) -> dict[str, Any]:
    copy = dict(payload)
    copy.pop("syncedAt", None)
    return copy


def main() -> int:
    username = os.environ.get("GITHUB_USERNAME") or DEFAULT_USERNAME
    if len(sys.argv) > 1 and sys.argv[1].strip():
        username = sys.argv[1].strip()

    try:
        snapshot = build_snapshot(username)
    except urllib.error.HTTPError as exc:
        print(f"GitHub API error ({exc.code}): {exc.reason}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Failed to sync GitHub data: {exc}", file=sys.stderr)
        return 1

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if OUTPUT_PATH.exists():
        try:
            existing = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
            if strip_volatile(existing) == strip_volatile(snapshot):
                print("No meaningful GitHub changes detected; keeping existing data/github.json.")
                return 0
        except json.JSONDecodeError:
            pass

    OUTPUT_PATH.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Synced {snapshot['stats']['totalPublicRepos']} repos "
        f"({snapshot['stats']['ownRepos']} own, {snapshot['stats']['recentOwnRepos']} recent) "
        f"to {OUTPUT_PATH.relative_to(ROOT)}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
