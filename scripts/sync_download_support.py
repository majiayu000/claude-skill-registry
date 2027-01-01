#!/usr/bin/env python3
"""Pure helpers for exact and bundled sync downloads."""

import hashlib
import re
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

from security_blocklist import blocked_metadata_source
from source_attribution import correct_source_attribution
from sync_pipeline_support import (
    GITHUB_API_BASE,
    MAX_BUNDLED_FILES_PER_SKILL,
    MAX_BUNDLED_TOTAL_BYTES,
    BundledListingError,
    bundled_relative_path,
    has_case_conflicting_paths,
    is_safe_bundled_file,
    is_submodule_contents_entry,
    is_valid_git_source_ref,
    logger,
    should_recurse_bundled_dir,
    skill_source_dir,
)
from sync_pipeline_support import MAX_BUNDLED_BIN_FILE_BYTES as MAX_BUNDLED_BIN_FILE_BYTES
from sync_pipeline_support import MAX_BUNDLED_FILE_BYTES as MAX_BUNDLED_FILE_BYTES
from utils import build_legal_metadata, classify_license, normalize_license

SHA_PATTERN = re.compile(r"[0-9a-fA-F]{40}")
GITHUB_COMMIT_URL_RE = re.compile(
    r"^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/(?:blob|tree)/([0-9a-fA-F]{40})(?:/|$)"
)
MAX_SKILL_FILE_BYTES = 1_000_000
GITHUB_RAW_BASE = "https://raw.githubusercontent.com"
GPL_SOURCE_LICENSES = {"GPL-3.0", "GPL-3.0-only", "GPL-3.0-or-later"}
LICENSE_FILENAMES = {"LICENSE", "LICENSE.md"}
NOTICE_FILENAMES = {"NOTICE", "NOTICE.md", "NOTICE.txt"}
# Apache-2.0 §4 asks redistributors to carry the license and any upstream NOTICE.
# Retention is keep-when-present: absent or invalid upstream files never block a
# download, unlike the GPL fail-closed license requirement.
ROOT_LEGAL_RETENTION_LICENSES = {"Apache-2.0", "MIT"}


async def fetch_repo_license(session: Any, repo: str, *, ref: str, timeout: Any) -> str:
    """Return the detected SPDX identifier of the repository-root license."""
    url = f"{GITHUB_API_BASE}/repos/{repo}/license"
    if ref:
        url = f"{url}?ref={ref}"
    try:
        async with session.get(url, timeout=timeout) as response:
            if response.status != 200:
                return "NOASSERTION"
            payload = await response.json()
    except Exception as exc:
        logger.warning("Repository license lookup failed for %s: %s", repo, exc)
        return "NOASSERTION"
    license_info = payload.get("license") if isinstance(payload, dict) else None
    spdx_id = license_info.get("spdx_id") if isinstance(license_info, dict) else ""
    return normalize_license(str(spdx_id or ""))


def asset_redistribution_approved(skill: dict) -> bool:
    """Return whether metadata explicitly permits bundled-asset redistribution."""
    license_name = normalize_license(str(skill.get("license") or ""))
    distribution = str(skill.get("distribution") or "").strip()
    return (
        classify_license(license_name) == "compatible" and distribution == "compatible"
    ) or (license_name in GPL_SOURCE_LICENSES and distribution == "restricted")


def select_bundled_file_entries(candidates: list[dict]) -> tuple[list[dict], bool]:
    """Apply bundle limits and report whether eligible files were omitted."""
    relative_paths = [entry["relative_path"] for entry in candidates]
    if len(relative_paths) != len(set(relative_paths)):
        raise BundledListingError(".", "duplicate bundled paths")
    if has_case_conflicting_paths(relative_paths):
        raise BundledListingError(".", "case-conflicting bundled paths")
    selected = []
    total_size = 0
    truncated = False
    for entry in sorted(candidates, key=lambda item: item["relative_path"]):
        if len(selected) >= MAX_BUNDLED_FILES_PER_SKILL:
            truncated = True
            continue
        if total_size + entry["size"] > MAX_BUNDLED_TOTAL_BYTES:
            truncated = True
            continue
        selected.append(entry)
        total_size += entry["size"]
    return selected, truncated


async def collect_contents_bundled_file_entries(
    session: Any,
    repo: str,
    branch: str,
    resolved_skill_path: str,
    *,
    listing_fetcher: Any,
    include_license: bool = False,
    include_root_legal: bool = False,
) -> tuple[list[dict], bool]:
    """Collect ordinary Contents API entries and report any support-scope omission."""
    source_dir = skill_source_dir(resolved_skill_path)
    queue = [source_dir]
    seen_dirs = set()
    candidates: list[dict] = []
    incomplete = False
    while queue:
        current_dir = queue.pop(0)
        if current_dir in seen_dirs:
            continue
        seen_dirs.add(current_dir)

        for entry in await listing_fetcher(session, repo, branch, current_dir):
            entry_type = entry.get("type")
            repo_path = str(entry.get("path") or "").strip("/")
            if repo_path == resolved_skill_path:
                continue
            rel_path = bundled_relative_path(source_dir, repo_path)
            if not rel_path:
                continue
            root_component = rel_path.split("/", 1)[0]
            support_scope = should_recurse_bundled_dir(root_component) or is_safe_bundled_file(
                rel_path, 0, reject_nonportable=True
            )
            if is_submodule_contents_entry(entry):
                incomplete = incomplete or support_scope or include_license
                continue
            if entry_type == "dir":
                if should_recurse_bundled_dir(rel_path):
                    queue.append(repo_path)
                elif support_scope or include_license:
                    incomplete = True
                continue
            if entry_type != "file":
                incomplete = incomplete or support_scope or include_license
                continue
            try:
                size = int(entry.get("size") or 0)
            except (TypeError, ValueError):
                size = -1
            eligible_file = is_safe_bundled_file(
                rel_path, 0, reject_nonportable=True
            )
            if is_safe_bundled_file(rel_path, size, reject_nonportable=True):
                candidates.append(
                    {
                        "repo_path": repo_path,
                        "relative_path": rel_path,
                        "download_url": entry.get("download_url") or "",
                        "size": size,
                        "sha": entry.get("sha") or "",
                    }
                )
            elif eligible_file or include_license:
                incomplete = True

    if include_license and source_dir and not any(
        entry["relative_path"] in LICENSE_FILENAMES for entry in candidates
    ):
        for entry in await listing_fetcher(session, repo, branch, ""):
            repo_path = entry.get("path")
            if repo_path not in LICENSE_FILENAMES:
                continue
            if entry.get("type") != "file" or is_submodule_contents_entry(entry):
                raise BundledListingError(repo_path, "license is not a regular file")
            size = entry.get("size")
            if not isinstance(size, int) or not is_safe_bundled_file(repo_path, size):
                raise BundledListingError(repo_path, "license has an invalid size")
            candidates.append(
                {
                    "repo_path": repo_path,
                    "relative_path": repo_path,
                    "download_url": entry.get("download_url") or "",
                    "size": size,
                    "sha": entry.get("sha") or "",
                }
            )
    if include_root_legal and source_dir:
        # Keep-when-present root legal retention: local skill-dir
        # files win; absent or invalid upstream files are skipped, never fatal.
        local_names = {entry["relative_path"] for entry in candidates}
        wanted = (LICENSE_FILENAMES | NOTICE_FILENAMES) - local_names
        if wanted:
            for entry in await listing_fetcher(session, repo, branch, ""):
                repo_path = entry.get("path")
                if repo_path not in wanted:
                    continue
                if entry.get("type") != "file" or is_submodule_contents_entry(entry):
                    continue
                size = entry.get("size")
                if not isinstance(size, int) or not is_safe_bundled_file(repo_path, size):
                    continue
                candidates.append(
                    {
                        "repo_path": repo_path,
                        "relative_path": repo_path,
                        "download_url": entry.get("download_url") or "",
                        "size": size,
                        "sha": entry.get("sha") or "",
                    }
                )
    selected, truncated = select_bundled_file_entries(candidates)
    return selected, truncated or incomplete


def reviewed_commit_pin(skill: dict, repo: str) -> str:
    """Return the reviewed commit SHA cited by a GitHub source_url, or ''.

    Only blob/tree URLs at a full 40-hex SHA for the same repository count;
    branch-name URLs stay unpinned (point-in-time intake).
    """
    match = GITHUB_COMMIT_URL_RE.match(str(skill.get("source_url") or "").strip())
    if not match:
        return ""
    url_repo, sha = match.group(1), match.group(2)
    if url_repo.casefold() != repo.casefold():
        return ""
    return sha.lower()


def reviewed_skill_path(path: str) -> str:
    """A reviewed directory is authoritative, including over stale probe hints."""
    if not path:
        return "SKILL.md"
    return path if path.rsplit("/", 1)[-1].casefold() == "skill.md" else f"{path}/SKILL.md"


def exact_source_branch(skill: dict) -> str:
    """Return a safe recorded source branch for immutable exact downloads."""
    branches = []
    for field in ("github_branch", "branch"):
        if field not in skill:
            continue
        raw_branch = skill[field]
        if not isinstance(raw_branch, str):
            return ""
        branch = raw_branch.strip()
        if not is_valid_git_source_ref(branch):
            return ""
        branches.append(branch)
    if not branches or any(branch != branches[0] for branch in branches[1:]):
        return ""
    return branches[0]


async def resolve_exact_commit_sha(
    session: Any,
    repo: str,
    branch: str,
    *,
    timeout: Any,
    security_blocklist: dict,
    repo_cache: dict[str, str],
    commit_cache: dict[tuple[str, str], str],
) -> str:
    """Resolve an exact branch or pinned commit after proving repository identity."""
    cache_key = (repo, branch)
    if cache_key in commit_cache:
        return commit_cache[cache_key]

    canonical_repo = repo_cache.get(repo)
    if canonical_repo is None:
        async with session.get(f"{GITHUB_API_BASE}/repos/{repo}", timeout=timeout) as response:
            if response.status != 200:
                raise RuntimeError(f"repository resolution failed with status {response.status}")
            payload = await response.json()
        canonical_repo = payload.get("full_name") if isinstance(payload, dict) else ""
        if not isinstance(canonical_repo, str) or canonical_repo.casefold() != repo.casefold():
            raise RuntimeError("repository resolution returned a different canonical identity")
        if blocked_metadata_source({"repo": canonical_repo}, security_blocklist):
            raise RuntimeError("repository resolution returned a blocked canonical identity")
        repo_cache[repo] = canonical_repo

    if SHA_PATTERN.fullmatch(branch):
        commit_url = f"{GITHUB_API_BASE}/repos/{canonical_repo}/commits/{branch.lower()}"
        async with session.get(commit_url, timeout=timeout) as response:
            if response.status != 200:
                raise RuntimeError(f"commit ref resolution failed with status {response.status}")
            payload = await response.json()
        resolved_sha = payload.get("sha") if isinstance(payload, dict) else ""
        if not isinstance(resolved_sha, str) or resolved_sha.casefold() != branch.casefold():
            raise RuntimeError("commit ref resolution returned a different commit identity")
        commit_cache[cache_key] = branch.lower()
        return branch.lower()

    branch_url = f"{GITHUB_API_BASE}/repos/{canonical_repo}/branches/{quote(branch, safe='')}"
    async with session.get(branch_url, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"branch resolution failed with status {response.status}")
        payload = await response.json()
    resolved_branch = payload.get("name") if isinstance(payload, dict) else ""
    commit = payload.get("commit") if isinstance(payload, dict) else None
    commit_sha = commit.get("sha") if isinstance(commit, dict) else ""
    if resolved_branch != branch:
        raise RuntimeError("branch resolution returned a different branch identity")
    if not isinstance(commit_sha, str) or not SHA_PATTERN.fullmatch(commit_sha):
        raise RuntimeError("branch resolution returned an invalid commit SHA")
    commit_cache[cache_key] = commit_sha.lower()
    return commit_sha.lower()


async def resolve_reviewed_commit_ref(
    session: Any,
    repo: str,
    branch: str,
    skill: dict,
    resolve: Any,
    *,
    exact_paths_only: bool,
    timeout: Any,
    security_blocklist: dict,
    repo_cache: dict[str, str],
    commit_cache: dict[tuple[str, str], str],
) -> str:
    """Resolve the download SHA, honoring an intake-reviewed commit pin.

    Community rows whose source_url cites a specific commit are archived at
    that reviewed commit instead of the moving branch head. Exact/backfill
    mode keeps its recorded-branch semantics. Resolution failures propagate
    so the caller fails closed when the reviewed commit is gone. ``resolve``
    is the caller's commit resolver (resolve_exact_commit_sha), injected so
    the caller's failure-injection seams keep intercepting resolution.
    """
    download_ref = await resolve(
        session,
        repo,
        branch,
        timeout=timeout,
        security_blocklist=security_blocklist,
        repo_cache=repo_cache,
        commit_cache=commit_cache,
    )
    reviewed_pin = reviewed_commit_pin(skill, repo) if not exact_paths_only else ""
    if reviewed_pin and download_ref != reviewed_pin:
        download_ref = await resolve(
            session,
            repo,
            reviewed_pin,
            timeout=timeout,
            security_blocklist=security_blocklist,
            repo_cache=repo_cache,
            commit_cache=commit_cache,
        )
    return download_ref


async def collect_pinned_tree_entries(
    session: Any,
    repo: str,
    commit_sha: str,
    resolved_skill_path: str,
    *,
    timeout: Any,
    tree_cache: dict[tuple[str, str], list[dict]],
    include_license: bool = False,
    include_root_legal: bool = False,
) -> tuple[list[dict], bool, dict]:
    """Collect a complete, regular-file-only bundle from one immutable Git tree."""
    cache_key = (repo, commit_sha)
    entries = tree_cache.get(cache_key)
    if entries is None:
        url = f"{GITHUB_API_BASE}/repos/{repo}/git/trees/{commit_sha}?recursive=1"
        try:
            async with session.get(url, timeout=timeout) as response:
                if response.status != 200:
                    raise BundledListingError(".", f"tree status {response.status}")
                payload = await response.json()
        except BundledListingError:
            raise
        except Exception as exc:
            reason = str(exc) or exc.__class__.__name__
            raise BundledListingError(".", reason) from exc
        if not isinstance(payload, dict) or payload.get("truncated") is not False:
            raise BundledListingError(".", "truncated or malformed Git tree")
        entries = payload.get("tree")
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        raise BundledListingError(".", "malformed Git tree entries")
    entry_paths = set()
    for entry in entries:
        entry_path = entry.get("path")
        if not isinstance(entry_path, str) or not entry_path:
            raise BundledListingError(".", "Git tree has a missing or invalid path")
        if entry_path in entry_paths:
            raise BundledListingError(entry_path, "duplicate Git tree path")
        entry_paths.add(entry_path)
    tree_cache[cache_key] = entries

    source_entry = next(
        (entry for entry in entries if entry.get("path") == resolved_skill_path),
        None,
    )
    if (
        not isinstance(source_entry, dict)
        or source_entry.get("type") != "blob"
        or source_entry.get("mode") not in {"100644", "100755"}
    ):
        raise BundledListingError(resolved_skill_path, "source skill is not a regular blob")
    source_size = source_entry.get("size")
    source_sha = source_entry.get("sha")
    if (
        isinstance(source_size, bool)
        or not isinstance(source_size, int)
        or source_size < 0
        or source_size > MAX_SKILL_FILE_BYTES
    ):
        raise BundledListingError(resolved_skill_path, "source skill has an invalid size")
    if not isinstance(source_sha, str) or not SHA_PATTERN.fullmatch(source_sha):
        raise BundledListingError(resolved_skill_path, "source skill lacks a valid object ID")
    source_blob = {
        "repo_path": resolved_skill_path,
        "size": source_size,
        "sha": source_sha.lower(),
    }

    source_dir = skill_source_dir(resolved_skill_path)
    local_license_paths = {
        f"{source_dir}/{name}" if source_dir else name for name in LICENSE_FILENAMES
    }
    has_local_license = any(entry.get("path") in local_license_paths for entry in entries)
    candidates = []
    omitted_eligible_file = False
    for entry in entries:
        repo_path = entry.get("path")
        if not isinstance(repo_path, str) or repo_path == resolved_skill_path:
            continue
        rel_path = bundled_relative_path(source_dir, repo_path)
        if include_license and not has_local_license and repo_path in LICENSE_FILENAMES:
            rel_path = repo_path
        # Keep-when-present root legal fallback: unlike the GPL path above, an
        # invalid root file is skipped instead of failing the whole archive.
        root_legal_fallback = False
        # Local precedence is per filename, matching the Contents collector.
        if (
            include_root_legal
            and not rel_path
            and repo_path in LICENSE_FILENAMES | NOTICE_FILENAMES
            and f"{source_dir}/{repo_path}" not in entry_paths
        ):
            rel_path, root_legal_fallback = repo_path, True
        if not rel_path:
            continue
        try:
            size = int(entry.get("size") or 0)
        except (TypeError, ValueError):
            size = -1
        parts = PurePosixPath(rel_path).parts
        eligible_at_size = is_safe_bundled_file(rel_path, size, reject_nonportable=True)
        eligible_without_size_limit = is_safe_bundled_file(rel_path, 0, reject_nonportable=True)
        in_support_scope = eligible_at_size or (
            bool(parts) and should_recurse_bundled_dir(parts[0])
        )
        entry_type = entry.get("type")
        mode = entry.get("mode")
        if entry_type == "tree" and mode == "040000":
            continue
        if entry_type != "blob" or mode not in {"100644", "100755"}:
            if (in_support_scope and not root_legal_fallback) or include_license:
                raise BundledListingError(repo_path, f"unsupported Git object mode {mode}")
            continue
        if not eligible_at_size:
            if include_license:
                raise BundledListingError(repo_path, "GPL source file is outside supported archive scope")
            if eligible_without_size_limit and not root_legal_fallback:
                omitted_eligible_file = True
            continue
        blob_sha = entry.get("sha")
        if not isinstance(blob_sha, str) or not SHA_PATTERN.fullmatch(blob_sha):
            if root_legal_fallback:
                continue
            raise BundledListingError(repo_path, "regular blob lacks a valid object ID")
        candidates.append(
            {
                "repo_path": repo_path,
                "relative_path": rel_path,
                "download_url": "",
                "size": size,
                "sha": blob_sha.lower(),
                "mode": mode,
            }
        )
    selected, truncated = select_bundled_file_entries(candidates)
    return selected, truncated or omitted_eligible_file, source_blob


@asynccontextmanager
async def open_download(session: Any, url: str, timeout: Any, repo: str, blob: dict | None):
    """On raw CDN overload, fetch the same tree object under the existing byte and ID checks."""
    async with session.get(url, timeout=timeout) as response:
        if response.status != 503 or blob is None:
            yield response
            return
    api_url = f"{GITHUB_API_BASE}/repos/{repo}/git/blobs/{blob['sha']}"
    async with session.get(
        api_url, timeout=timeout, headers={"Accept": "application/vnd.github.raw+json"}
    ) as response:
        if response.status not in (200, 403):
            raise RuntimeError(f"raw service returned 503, Git blob request returned {response.status}")
        yield response


async def read_response_bytes_limited(response: Any, max_bytes: int) -> bytes:
    """Read a response without buffering more than the allowed byte count."""
    advertised_size = getattr(response, "content_length", None)
    encoding = getattr(response, "headers", {}).get("Content-Encoding", "identity").lower()
    if advertised_size is not None and (
        isinstance(advertised_size, bool)
        or not isinstance(advertised_size, int)
        or advertised_size < 0
        # aiohttp streams decoded bytes; Content-Length describes encoded bytes.
        or (encoding in {"", "identity"} and advertised_size > max_bytes)
    ):
        raise ValueError("response Content-Length exceeds or violates the byte limit")
    stream = getattr(response, "content", None)
    if stream is None or not hasattr(stream, "iter_chunked"):
        raise ValueError("response body does not expose a bounded byte stream")
    content = bytearray()
    async for chunk in stream.iter_chunked(64 * 1024):
        if not isinstance(chunk, bytes):
            raise ValueError("response body yielded a non-byte chunk")
        content.extend(chunk)
        if len(content) > max_bytes:
            raise ValueError("response body exceeds the byte limit")
    return bytes(content)


async def download_bundled_files_to_directory(
    session: Any,
    repo: str,
    branch: str,
    resolved_skill_path: str,
    skill_dir: Path,
    require_complete_archive: bool,
    *,
    allow_empty_complete_archive: bool = False,
    pin_commit_sha: bool,
    timeout: Any,
    tree_cache: dict[tuple[str, str], list[dict]],
    contents_collector: Any,
    pinned_tree_result: tuple[list[dict], bool, dict] | None = None,
    require_license: bool = False,
    include_root_legal: bool = False,
) -> tuple[list[str], list[str], str, dict[str, str], dict[str, str]]:
    """Download a validated support bundle and return its immutable blob map."""
    archived: list[str] = []
    failed: list[str] = []
    blob_ids: dict[str, str] = {}
    license_sources: dict[str, str] = {}
    try:
        if pin_commit_sha:
            entries, truncated, _source_blob = (
                pinned_tree_result
                if pinned_tree_result is not None
                else await collect_pinned_tree_entries(
                    session,
                    repo,
                    branch,
                    resolved_skill_path,
                    timeout=timeout,
                    tree_cache=tree_cache,
                    include_license=require_license,
                    include_root_legal=include_root_legal,
                )
            )
        else:
            kwargs = {"include_license": True} if require_license else {}
            if include_root_legal:
                kwargs["include_root_legal"] = True
            entries, truncated = await contents_collector(
                session, repo, branch, resolved_skill_path, **kwargs
            )
    except BundledListingError as exc:
        if not require_complete_archive:
            return archived, failed, "", blob_ids, license_sources
        return archived, [str(exc)], "bundled_listing_failed", blob_ids, license_sources
    if truncated and require_complete_archive:
        message = "eligible bundled files exceed per-skill count or byte limits"
        return archived, [message], "bundled_limits_exceeded", blob_ids, license_sources
    if require_license and not any(
        entry["relative_path"] in LICENSE_FILENAMES and entry["size"] > 0
        for entry in entries
    ):
        return (
            archived,
            ["GPL source archive requires LICENSE or LICENSE.md"],
            "bundled_listing_failed",
            blob_ids,
            license_sources,
        )
    if not entries:
        if require_complete_archive and not allow_empty_complete_archive:
            return (
                archived,
                ["required bundled archive contains no eligible support files"],
                "bundled_listing_incomplete",
                blob_ids,
                license_sources,
            )
        return archived, failed, "", blob_ids, license_sources

    skill_root = skill_dir.resolve()
    for entry in entries:
        rel_path = entry["relative_path"]
        target_path = (skill_dir / rel_path).resolve()
        try:
            target_path.relative_to(skill_root)
        except ValueError:
            failed.append(rel_path)
            continue

        pinned_url = f"{GITHUB_RAW_BASE}/{repo}/{branch}/{quote(entry['repo_path'], safe='/')}"
        url = pinned_url if pin_commit_sha else entry["download_url"] or pinned_url
        try:
            advertised_size = int(entry["size"])
        except (TypeError, ValueError):
            failed.append(rel_path)
            continue
        # Cap at the larger per-file limit so bin/ assets remain downloadable while
        # still refusing to buffer more than the listing advertised (or absolute max).
        absolute_max = (
            MAX_BUNDLED_BIN_FILE_BYTES
            if rel_path.split("/", 1)[0] == "bin"
            else MAX_BUNDLED_FILE_BYTES
        )
        max_bytes = min(advertised_size, absolute_max)
        if max_bytes < 0:
            failed.append(rel_path)
            continue
        try:
            async with open_download(session, url, timeout, repo, entry if pin_commit_sha else None) as response:
                if response.status != 200:
                    failed.append(rel_path)
                    continue
                content = await read_response_bytes_limited(response, max_bytes)
        except Exception:
            failed.append(rel_path)
            continue

        if not is_safe_bundled_file(rel_path, len(content)):
            failed.append(rel_path)
            continue
        if require_license and rel_path in LICENSE_FILENAMES and not content.strip():
            failed.append(rel_path)
            continue
        if pin_commit_sha and not content_matches_git_blob(entry, content):
            failed.append(rel_path)
            continue
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(content)
        target_path.chmod(0o755 if entry.get("mode") == "100755" else 0o644)
        archived.append(rel_path)
        if (require_license and rel_path in LICENSE_FILENAMES) or (
            include_root_legal and rel_path in LICENSE_FILENAMES | NOTICE_FILENAMES
        ):
            license_sources[rel_path] = entry["repo_path"]
        if pin_commit_sha:
            blob_ids[rel_path] = entry["sha"]

    if failed and not require_complete_archive:
        for rel_path in archived:
            target_path = (skill_dir / rel_path).resolve()
            try:
                target_path.relative_to(skill_root)
            except ValueError:
                continue
            target_path.unlink(missing_ok=True)
        return [], [], "", {}, {}

    failure_reason = "bundled_download_failed" if failed else ""
    return archived, failed, failure_reason, blob_ids, license_sources


def content_matches_git_blob(entry: dict, content: bytes) -> bool:
    """Match both the advertised byte length and immutable Git blob object ID."""
    expected_size = entry.get("size")
    expected_sha = entry.get("sha")
    if len(content) != expected_size or not isinstance(expected_sha, str):
        return False
    blob_header = f"blob {len(content)}\0".encode("ascii")
    actual_sha = hashlib.sha1(blob_header + content, usedforsecurity=False).hexdigest()
    return actual_sha == expected_sha.casefold()


def bundled_file_blobs_match(
    metadata: dict,
    skill_dir: Path,
    bundled_files: list[str],
) -> bool:
    """Verify that every archived support file matches its pinned Git blob ID."""
    blob_ids = metadata.get("bundled_file_blobs")
    if not isinstance(blob_ids, dict) or set(blob_ids) != set(bundled_files):
        return False
    for relative_path in bundled_files:
        expected_sha = blob_ids.get(relative_path)
        if not isinstance(expected_sha, str) or not SHA_PATTERN.fullmatch(expected_sha):
            return False
        try:
            content = (skill_dir / relative_path).read_bytes()
        except OSError:
            return False
        if not content_matches_git_blob({"size": len(content), "sha": expected_sha}, content):
            return False
    return True


def download_source_label(skill: dict) -> str:
    """Identify a failed source even when discovery supplied no display name."""
    repo = skill.get("repo") or "<missing repo>"
    path = skill.get("path") or "<unspecified path>"
    branch = skill.get("github_branch") or skill.get("branch") or "<unresolved branch>"
    commit = skill.get("github_commit_sha")
    revision = f"{branch}@{commit}" if commit else branch
    name = (skill.get("name") or "unknown").strip() or "unknown"
    return f"{repo}:{path} [{revision}] ({name})"


def classify_download_result(skill: dict, result: object) -> tuple[bool, str]:
    """Classify an async task result and retain unexpected exception details."""
    if isinstance(result, BaseException) and not isinstance(result, Exception):
        raise result
    if result is True:
        return True, ""
    if isinstance(result, Exception):
        return False, f"{download_source_label(skill)}: {type(result).__name__}: {result}"
    return False, ""


def build_archived_skill_metadata(
    skill: dict,
    *,
    name: str,
    repo: str,
    resolved_path: str,
    branch: str,
    dir_name: str,
    bundled_files: list[str],
    bundled_file_blobs: dict[str, str] | None = None,
    license_source_paths: dict[str, str] | None = None,
    commit_sha: str = "",
    assets_verified_at: str = "",
) -> dict:
    """Build downloader metadata without coupling it to network control flow."""
    legal_meta = build_legal_metadata(
        repo=repo,
        path=resolved_path,
        branch=branch,
        source_url=skill.get("source_url", ""),
        author=skill.get("author", ""),
        license_name=skill.get("license", ""),
        copyright_text=skill.get("copyright", ""),
        permission_note=skill.get("permission_note", ""),
        distribution=skill.get("distribution", ""),
    )
    legal_meta = correct_source_attribution(
        legal_meta, repo=repo, path=resolved_path, branch=branch
    )
    return {
        "name": name,
        "description": skill.get("description", ""),
        "repo": repo,
        "path": resolved_path,
        "github_branch": branch,
        **(
            {"github_commit_sha": commit_sha, "assets_verified_at": assets_verified_at}
            if commit_sha
            else {}
        ),
        "category": skill.get("category", ""),
        "tags": skill.get("tags", []),
        "stars": skill.get("stars", 0),
        "source": skill.get("source", ""),
        "dir_name": dir_name,
        "archive_mode": "directory" if bundled_files else "skill-md",
        "bundled_files": bundled_files,
        **({"license_source_paths": license_source_paths} if license_source_paths else {}),
        **(
            {"bundled_file_blobs": dict(sorted(bundled_file_blobs.items()))}
            if commit_sha and bundled_files and bundled_file_blobs
            else {}
        ),
        **legal_meta,
    }
