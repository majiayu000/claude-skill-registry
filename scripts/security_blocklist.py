#!/usr/bin/env python3
"""Shared security blocklist helpers for source repositories."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
DEFAULT_BLOCKLIST_PATH = ROOT_DIR / "sources" / "security_blocklist.json"


def normalize_repo_id(repo: str) -> str:
    """Normalize GitHub repo identifiers to lowercase owner/name form."""
    repo = (repo or "").strip()
    lowered = repo.lower()
    parsed_github_url = False
    if lowered.startswith("git@github.com:"):
        repo = repo.split(":", 1)[1]
    elif "://" in repo:
        parsed = urlparse(repo)
        if (parsed.hostname or "").lower() in {
            "github.com",
            "www.github.com",
            "raw.githubusercontent.com",
        }:
            repo = parsed.path
            parsed_github_url = True
    else:
        for prefix in ("github.com/", "www.github.com/"):
            if lowered.startswith(prefix):
                repo = repo[len(prefix):]
                break
    if not parsed_github_url:
        for prefix in (
            "https://github.com/",
            "http://github.com/",
            "https://www.github.com/",
            "http://www.github.com/",
        ):
            if lowered.startswith(prefix):
                repo = repo[len(prefix):]
                break
    repo = repo.split("?", 1)[0].split("#", 1)[0]
    # Identify the repository before interpreting any path suffix. An owner
    # or repository can itself be named "tree" or "blob".
    repo = repo.strip("/")
    parts = [part for part in repo.split("/") if part]
    if len(parts) >= 2:
        repo_name = parts[1]
        if repo_name.lower().endswith(".git"):
            repo_name = repo_name[:-4]
        return f"{parts[0]}/{repo_name}".lower()
    return repo.lower()


def load_security_blocklist(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load blocked source repos keyed by normalized repo id."""
    blocklist_path = path or DEFAULT_BLOCKLIST_PATH
    if not blocklist_path.exists():
        raise FileNotFoundError(f"security blocklist is missing: {blocklist_path}")

    payload = json.loads(blocklist_path.read_text(encoding="utf-8"))
    entries = payload.get("blocked_repos", payload) if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise ValueError(f"security blocklist must be a list: {blocklist_path}")

    blocked: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"security blocklist entry must be an object: {entry!r}")
        repo = normalize_repo_id(str(entry.get("repo") or ""))
        if not repo:
            raise ValueError(f"security blocklist entry missing repo: {entry!r}")
        action = str(entry.get("action") or "reject").strip().lower()
        if action != "reject":
            raise ValueError(f"unsupported security blocklist action for {repo}: {action}")
        if "paths" in entry:
            paths = entry["paths"]
            if not isinstance(paths, list) or not paths or any(
                not isinstance(path, str) or not path.strip() or path.startswith("/")
                or any(part in {"", ".", ".."} for part in path.split("/"))
                for path in paths
            ):
                raise ValueError(f"invalid security blocklist paths for {repo}")
        blocked[repo] = {**entry, "repo": repo, "action": action}
    return blocked


def blocked_repo_entry(
    repo: str, blocklist: dict[str, dict[str, Any]], *, paths: tuple[str, ...] = ()
) -> dict[str, Any] | None:
    """An optional paths list restricts a repository block to those subtrees."""
    key = normalize_repo_id(repo)
    entry = blocklist.get(key)
    if entry is None or "paths" not in entry:
        return entry

    # Source metadata can identify a directory directly or via a GitHub URL.
    for value in (repo, *paths):
        parsed = urlparse(value.strip())
        path = unquote(parsed.path).replace("\\", "/").strip("/").casefold()
        path = path.removeprefix("github.com/").removeprefix("www.github.com/")
        if path.startswith((key + "/", key + ".git/")):
            path = path.split("/", 2)[2]
            if parsed.hostname == "raw.githubusercontent.com":
                path = path.partition("/")[2]
            elif path.startswith(("blob/", "tree/")):
                path = path.partition("/")[2].partition("/")[2]
        candidate = PurePosixPath(path)
        if any(candidate.is_relative_to(root.casefold()) for root in entry["paths"]):
            return entry
    return None


def blocked_metadata_source(
    metadata: dict[str, Any],
    blocklist: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], str] | None:
    """Return the blocked repo entry and metadata field, if metadata identifies one."""
    paths = tuple(
        value for value in (metadata.get("github_path"), metadata.get("path"))
        if isinstance(value, str)
    )
    for field in (
        "repo",
        "source",
        "source_url",
        "github_url",
        "repository",
        "repository_url",
        "html_url",
        "url",
        "github_path",
        "path",
    ):
        value = metadata.get(field)
        if not isinstance(value, str):
            continue
        entry = blocked_repo_entry(value, blocklist, paths=paths)
        if entry:
            return entry, field

    return None
