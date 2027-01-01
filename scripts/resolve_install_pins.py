#!/usr/bin/env python3
"""Pin skill guides to the upstream commit whose SKILL.md matches the scanned archive.

A guide is pinned only when the archived SKILL.md is byte-identical (same git
blob) to a SKILL.md in the upstream repository at its branch head, and that
skill directory contains no other files. A matching skill that bundles other
files is recorded as ``bundled_files`` with the same commit, so its source
install command can name that commit instead of a moving branch. A unique repository-root skill
can also receive a source-only pin (not discovery). The pin records the upstream commit,
path and the SHA-256 of those bytes, so a well-known discovery index can point
installers at the author's repository while guaranteeing the scanned content.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from source_install_pins import (ROOT_PIN_STATUSES, frontmatter_identity, root_pin_checked_at,
                                 root_source_matches, root_source_result)
from verify_upstream_assets import GitHubApiError, GitHubClient

DEFAULT_MAX_AGE_DAYS = 7


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def load_archive_paths(docs_dir: Path) -> dict[str, str]:
    paths = {}
    for shard in sorted((docs_dir / "skill-detail-shards").glob("*.json")):
        for record in json.loads(shard.read_text(encoding="utf-8")).get("skills", []):
            if record.get("id") and record.get("archive_path"):
                paths[record["id"]] = record["archive_path"]
    return paths


def sha256_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def current_pin(existing: dict[str, dict], record: dict, archive_path: str, data: bytes, now: datetime) -> dict | None:
    """A previous pin, only while it still describes the archive bytes behind the guide."""
    previous = existing.get(record.get("id", ""))
    if not previous or previous.get("archive_path") != archive_path or previous.get("digest") != sha256_digest(data):
        return None
    if previous.get("status") == "repo_root":
        return None  # Legacy root pins lack selection/commit evidence; migrate on the usual budget.
    if previous.get("status") in ROOT_PIN_STATUSES:
        observed = root_pin_checked_at(previous)
        if observed is None or now.utcoffset() is None or observed > now:
            return None
    if previous.get("status") == "root_source" and not root_source_matches(record, previous, data):
        return None
    return previous


def match_upstream(entries: list[dict], blob: str) -> dict[str, Any]:
    """Locate the archived blob in an upstream tree and check the skill is SKILL.md only."""
    blobs = [e for e in entries if e.get("type") == "blob" and isinstance(e.get("path"), str)]
    hits = sorted(e["path"] for e in blobs if e["path"].rsplit("/", 1)[-1] == "SKILL.md" and e.get("sha") == blob)
    if not hits:
        return {"status": "upstream_changed"}
    if len(hits) > 1:
        return {"status": "ambiguous"}
    path = hits[0]
    if "/" not in path:
        return {"status": "repo_root"}
    prefix = path.rsplit("/", 1)[0] + "/"
    # Git submodules are commit entries and also require bundled installation.
    if any(
        e.get("type") in ("blob", "commit")
        and isinstance(e.get("path"), str)
        and e["path"].startswith(prefix)
        and e["path"] != path
        for e in entries
    ):
        return {"status": "bundled_files", "path": path}
    return {"status": "pinned", "path": path}


def resolve_pins(
    page_records: list[dict],
    archive_paths: dict[str, str],
    archive_dir: Path,
    existing: dict[str, dict],
    client: GitHubClient,
    *,
    budget: int,
    now: datetime,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> tuple[dict[str, dict], dict[str, int]]:
    """Return pins keyed by page record id, refreshing at most `budget` API calls."""
    pins: dict[str, dict] = {}
    due: dict[tuple[str, str], list[tuple[dict, str, bytes]]] = defaultdict(list)
    stats = {"api_calls": 0, "reused": 0, "deferred": 0, "unavailable": 0}
    cutoff = now - timedelta(days=max_age_days)
    for record in page_records:
        record_id = record.get("id", "")
        archive_path = archive_paths.get(record_id)
        skill_file = archive_dir / archive_path if archive_path else None
        if not skill_file or not skill_file.is_file():
            stats["unavailable"] += 1
            continue
        data = skill_file.read_bytes()
        previous = current_pin(existing, record, archive_path, data, now)
        if previous and (root_pin_checked_at(previous) >= cutoff if previous.get("status") in ROOT_PIN_STATUSES
                         else previous.get("checked_at", "") >= cutoff.isoformat()):
            pins[record_id] = previous
            stats["reused"] += 1
            continue
        due[(record["repo"], record.get("branch") or "main")].append((record, archive_path, data))

    rate_limited = False
    for (repo, branch), skills in sorted(due.items()):
        if rate_limited or stats["api_calls"] + 2 > budget:
            stats["deferred"] += len(skills)
            for record, archive_path, data in skills:
                if (previous := current_pin(existing, record, archive_path, data, now)) and previous.get("status") != "root_source":
                    pins[record.get("id", "")] = previous
            continue
        try:
            stats["api_calls"] += 1
            commit = client.branch_sha(repo, branch)
            stats["api_calls"] += 1
            tree = client.get_json(f"/repos/{repo}/git/trees/{commit}?recursive=1")
        except GitHubApiError as exc:
            rate_limited = exc.status in (403, 429) and "rate limit" in str(exc).lower()
            if rate_limited or exc.status == 0 or 500 <= exc.status < 600:
                # Retry transient failures next run without refreshing cached timestamps.
                # Only rate limits defer every later repository as well.
                stats["deferred"] += len(skills)
                for record, archive_path, data in skills:
                    if (previous := current_pin(existing, record, archive_path, data, now)) and previous.get("status") != "root_source":
                        pins[record.get("id", "")] = previous
                continue
            for record, archive_path, data in skills:
                pins[record.get("id", "")] = {"status": "upstream_unavailable", "error": str(exc)[:200],
                                   "archive_path": archive_path,
                                      "digest": sha256_digest(data),
                                      "checked_at": now.isoformat()}
            continue
        entries = tree.get("tree") if tree.get("truncated") is False else None
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            entries = None
        for record, archive_path, data in skills:
            digest = sha256_digest(data)
            result = match_upstream(entries, git_blob_sha(data)) if entries is not None else {"status": "tree_truncated"}
            identity = frontmatter_identity(data)
            if result["status"] == "repo_root":
                result = root_source_result(entries, record, commit, data)
            if result["status"] == "pinned" and identity is None:
                result = {"status": "invalid_frontmatter"}
            pin = {**result, "archive_path": archive_path, "repo": repo, "branch": branch,
                   "digest": digest, "checked_at": now.isoformat()}
            if result["status"] == "pinned":
                pin.update({"commit": commit, "name": identity[0], "description": identity[1]})
            elif result["status"] == "bundled_files":
                pin["commit"] = commit
            pins[record.get("id", "")] = pin
    return pins, stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True, help="docs/page-catalog.json")
    parser.add_argument("--docs-dir", type=Path, required=True, help="Directory holding skill-detail-shards/")
    parser.add_argument("--archive", type=Path, required=True, help="Checked-out data repository")
    parser.add_argument("--pins", type=Path, required=True, help="Pin cache to read and rewrite")
    parser.add_argument("--budget", type=int, default=1500, help="Maximum GitHub API calls")
    args = parser.parse_args()

    records = json.loads(args.catalog.read_text(encoding="utf-8")).get("skills")
    if not isinstance(records, list):
        raise ValueError(f"Catalog artifact has no valid skills list: {args.catalog}")
    archive_paths = load_archive_paths(args.docs_dir)
    for record in records:
        # The page generator emits the same archive path in both artifacts.
        # An older catalog without this field can still use the detail shard.
        if "archive_path" in record and (record["archive_path"] or "") != archive_paths.get(record.get("id"), ""):
            raise ValueError(f"Catalog/detail archive path mismatch for guide {record.get('id')!r}")
    existing = json.loads(args.pins.read_text(encoding="utf-8")).get("pins", {}) if args.pins.exists() else {}
    pins, stats = resolve_pins(
        records, archive_paths, args.archive, existing,
        GitHubClient(os.environ.get("GITHUB_TOKEN", "")),
        budget=args.budget, now=datetime.now(timezone.utc).replace(microsecond=0),
    )
    args.pins.write_text(json.dumps({"schema_version": 1, "pins": dict(sorted(pins.items()))},
                                    ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    pinned = sum(1 for pin in pins.values() if pin.get("status") == "pinned")
    print(f"Install pins: {pinned} pinned of {len(pins)} checked; {json.dumps(stats)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
