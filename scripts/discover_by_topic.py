#!/usr/bin/env python3
"""
Discover skills by GitHub Topics
Uses GitHub Search API to find repositories with claude-code-skills or claude-skills topics
"""

import json
import logging
import os
import shutil
import tempfile
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests
from listed_skills import load_listed_skills, source_identity
from security_blocklist import blocked_metadata_source, load_security_blocklist
from security_scanner import SecurityScanner
from utils import (
    build_legal_metadata,
    build_skill_key,
    classify_category_from_semantics,
    ensure_unique_dir,
    extract_frontmatter,
    is_registry_repo,
    is_unresolved_license,
    normalize_license,
    normalize_name,
    skill_semantic_fields,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
GITHUB_RAW = "https://raw.githubusercontent.com"

# Fail closed before a pathological tree consumes unbounded requests or work.
MAX_TREE_REQUESTS = 1000
MAX_TREE_ENTRIES = 1_000_000

# Topics to search for
SKILL_TOPICS = [
    "claude-code-skills",
    "claude-skills",
    "agent-skills",
    "codex-skills",
]

# Search queries for finding SKILL.md files
CODE_SEARCH_QUERIES = [
    "filename:SKILL.md",
    "filename:SKILL.md path:.claude/skills",
    "filename:SKILL.md path:skills",
]


class DiscoveryBudgetExpired(Exception):
    """Stop a batch before the runner's hard timeout, without completing its current repo."""


class IncompleteDiscoveryResults(RuntimeError):
    """The search index did not return a complete discovery result."""


class GitHubTopicDiscovery:
    """Discover skills using GitHub Topics and Code Search"""

    def __init__(
        self,
        token=None,
        max_repos=0,
        max_topic_pages=10,
        max_code_pages=10,
        skip_code_search=False,
        request_delay=2.0,
    ):
        self.token = token or os.environ.get('GITHUB_TOKEN')
        self.session = requests.Session()
        self.session.headers['Accept'] = 'application/vnd.github.v3+json'
        if self.token:
            self.session.headers['Authorization'] = f'token {self.token}'
            logger.info("Using authenticated GitHub API")
        else:
            logger.warning("No token - rate limits will be strict (10 req/min)")

        self.max_repos = max(0, int(max_repos or 0))
        self.max_topic_pages = max(1, int(max_topic_pages or 1))
        self.max_code_pages = max(1, int(max_code_pages or 1))
        self.skip_code_search = bool(skip_code_search)
        self.request_delay = max(0.0, float(request_delay or 0.0))
        self.deadline = None
        self.checkpointed = False

        self.discovered_repos = set()
        self.skills = []
        self.listed_locations = {
            source_identity(skill)[:2]
            for skill in load_listed_skills(Path(__file__).resolve().parent.parent / "sources")
        }
        self.security_blocklist = load_security_blocklist()
        self.security_scanner = SecurityScanner()
        self.repo_candidates = {}
        self.path_candidates = {}
        self._archive_source_indexes = {}
        self.topic_stats = defaultdict(
            lambda: {"repo_hits": 0, "repo_selected": 0, "downloaded_skills": 0}
        )
        self.code_query_stats = defaultdict(
            lambda: {"repo_hits": 0, "path_hits": 0, "downloaded_skills": 0}
        )
        self.repo_licenses = {}

    def _repo_license(self, repo: str) -> str:
        """Return GitHub's detected root license for a repo, or NOASSERTION if none."""
        if repo not in self.repo_licenses:
            try:
                payload = self._request(f"{GITHUB_API}/repos/{repo}/license")
            except requests.RequestException as exc:
                # Optional enrichment must not lose a successfully fetched skill.
                # DiscoveryBudgetExpired deliberately still propagates.
                logger.warning("Repository license lookup failed for %s: %s", repo, exc)
                payload = None
            license_info = payload.get('license') if isinstance(payload, dict) else None
            license_info = license_info if isinstance(license_info, dict) else {}
            self.repo_licenses[repo] = normalize_license(str(license_info.get('spdx_id') or ''))
        return self.repo_licenses[repo]

    def _ensure_repo_candidate(self, repo: str) -> dict:
        candidate = self.repo_candidates.get(repo)
        if candidate is None:
            candidate = {
                "candidate_level": "repo",
                "repo": repo,
                "topics": [],
                "code_queries": [],
                "topic_hits": 0,
                "code_hits": 0,
                "max_stars": 0,
                "selected_for_scan": False,
                "downloaded_skills": 0,
            }
            self.repo_candidates[repo] = candidate
        return candidate

    def _ensure_path_candidate(self, repo: str, path: str) -> dict:
        key = f"{repo}:{path}"
        candidate = self.path_candidates.get(key)
        if candidate is None:
            candidate = {
                "candidate_level": "path",
                "repo": repo,
                "path": path,
                "code_queries": [],
                "discovered_via_code_search": False,
                "discovered_via_repo_scan": False,
                "downloaded": False,
            }
            self.path_candidates[key] = candidate
        return candidate

    @staticmethod
    def _append_unique(items: list[str], value: str) -> bool:
        if value in items:
            return False
        items.append(value)
        return True

    @staticmethod
    def _is_skill_md_path(path: str) -> bool:
        """Only accept real SKILL.md files, not backups like SKILL.md.bak."""
        norm = (path or "").strip().replace("\\", "/")
        if not norm:
            return False
        lower = norm.lower()
        return lower == "skill.md" or lower.endswith("/skill.md")

    @staticmethod
    def _source_identity_key(repo: str, path: str) -> str:
        repo = (repo or "").strip()
        path = (path or "").strip().replace("\\", "/").strip("/")
        if not repo or not path:
            return ""
        lower_path = path.lower()
        if lower_path == "skill.md":
            path = ""
        elif lower_path.endswith("/skill.md"):
            path = path.rsplit("/", 1)[0]
        return build_skill_key(repo, path)

    def _archive_source_index(self, output_dir: Path) -> set[str]:
        root = output_dir.resolve()
        cache_key = str(root)
        if cache_key in self._archive_source_indexes:
            return self._archive_source_indexes[cache_key]

        index: set[str] = set()
        if root.exists():
            for metadata_path in root.rglob("metadata.json"):
                if any(part.startswith(".") for part in metadata_path.relative_to(root).parts):
                    continue
                try:
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                repo = str(metadata.get("repo") or "")
                path = str(metadata.get("github_path") or metadata.get("path") or "")
                source_key = self._source_identity_key(repo, path)
                if source_key:
                    index.add(source_key)

        self._archive_source_indexes[cache_key] = index
        return index

    def _archive_has_source(self, repo: str, path: str, output_dir: Path) -> bool:
        source_key = self._source_identity_key(repo, path)
        return bool(source_key and source_key in self._archive_source_index(output_dir))

    def _check_budget(self, wait=0):
        if self.deadline is not None and time.monotonic() + wait >= self.deadline:
            raise DiscoveryBudgetExpired()

    def _request(self, url, params=None, *, raw=False):
        """Make a rate-limited request with bounded retries for transient failures."""
        transient_retries = 0
        while True:
            self._check_budget(0 if raw else self.request_delay)
            if not raw and self.request_delay > 0:
                time.sleep(self.request_delay)
            try:
                resp = self.session.get(url, params=params, timeout=15 if raw else 30)
                if raw:
                    if self.checkpointed and resp.status_code not in (200, 404):
                        resp.raise_for_status()
                    return resp

                if resp.status_code == 403:
                    reset = int(resp.headers.get('X-RateLimit-Reset', 0))
                    if reset:
                        wait = max(0, reset - time.time() + 1)
                        if wait < 3600:
                            self._check_budget(wait)
                            logger.warning(f"Rate limited, waiting {wait:.0f}s")
                            time.sleep(wait)
                            continue
                    if not self.checkpointed:
                        return None

                resp.raise_for_status()
                result = resp.json()
                if self.checkpointed and result.get("incomplete_results"):
                    raise IncompleteDiscoveryResults("GitHub returned incomplete discovery results; retry this batch")
                return result
            except DiscoveryBudgetExpired:
                raise
            except Exception as e:
                transient = isinstance(e, (requests.Timeout, requests.ConnectionError)) or (
                    isinstance(e, requests.HTTPError)
                    and e.response is not None
                    and 500 <= e.response.status_code < 600
                )
                if transient and transient_retries < 3:
                    wait = 2 ** transient_retries
                    self._check_budget(wait)
                    transient_retries += 1
                    logger.warning("Transient GitHub request failure; retrying in %ss (%s/3)",
                                   wait, transient_retries)
                    time.sleep(wait)
                    continue
                if self.checkpointed:
                    raise
                logger.error(f"Request failed: {e}")
                return None

    def discover_by_topics(self, topics=None):
        """Discover repositories by GitHub topics"""
        topics = topics or SKILL_TOPICS

        for topic in topics:
            logger.info(f"Searching topic: {topic}")

            page = 1
            while page <= self.max_topic_pages:
                url = f"{GITHUB_API}/search/repositories"
                params = {
                    'q': f'topic:{topic}',
                    'sort': 'stars',
                    'order': 'desc',
                    'per_page': 100,
                    'page': page,
                }

                result = self._request(url, params)
                if not result:
                    break

                items = result.get('items', [])
                if not items:
                    break

                for repo in items:
                    full_name = repo['full_name']
                    if is_registry_repo(full_name):
                        continue
                    stars = int(repo.get('stargazers_count') or 0)
                    candidate = self._ensure_repo_candidate(full_name)
                    candidate["topic_hits"] += 1
                    candidate["max_stars"] = max(candidate["max_stars"], stars)
                    if self._append_unique(candidate["topics"], topic):
                        self.topic_stats[topic]["repo_hits"] += 1
                    if full_name not in self.discovered_repos:
                        self.discovered_repos.add(full_name)
                        logger.info(f"  Found: {full_name} ({stars} stars)")
                        if self.max_repos and len(self.discovered_repos) >= self.max_repos:
                            logger.info(
                                f"Reached max repos limit ({self.max_repos}) during topic discovery"
                            )
                            return list(self.discovered_repos)

                total = result.get('total_count', 0)
                if page * 100 >= total:
                    break
                page += 1

        logger.info(f"Discovered {len(self.discovered_repos)} repositories from topics")
        return list(self.discovered_repos)

    def discover_by_code_search(self, queries=None):
        """Discover SKILL.md files using GitHub Code Search"""
        if self.skip_code_search:
            logger.info("Skipping code search phase (--skip-code-search)")
            return list(self.discovered_repos)

        queries = queries or CODE_SEARCH_QUERIES

        for query in queries:
            logger.info(f"Code search: {query}")

            page = 1
            while page <= self.max_code_pages:
                url = f"{GITHUB_API}/search/code"
                params = {
                    'q': query,
                    'per_page': 100,
                    'page': page,
                }

                result = self._request(url, params)
                if not result:
                    break

                items = result.get('items', [])
                if not items:
                    break

                for item in items:
                    repo = item['repository']['full_name']
                    if is_registry_repo(repo):
                        continue
                    path = item['path']
                    if not self._is_skill_md_path(path):
                        continue

                    candidate = self._ensure_repo_candidate(repo)
                    candidate["code_hits"] += 1
                    if self._append_unique(candidate["code_queries"], query):
                        self.code_query_stats[query]["repo_hits"] += 1
                    path_candidate = self._ensure_path_candidate(repo, path)
                    path_candidate["discovered_via_code_search"] = True
                    if self._append_unique(path_candidate["code_queries"], query):
                        self.code_query_stats[query]["path_hits"] += 1

                    if repo not in self.discovered_repos:
                        self.discovered_repos.add(repo)
                        logger.info(f"  Found: {repo} - {path}")
                        if self.max_repos and len(self.discovered_repos) >= self.max_repos:
                            logger.info(
                                f"Reached max repos limit ({self.max_repos}) during code search"
                            )
                            return list(self.discovered_repos)

                total = result.get('total_count', 0)
                if page * 100 >= total:
                    break
                page += 1

        logger.info(f"Total discovered: {len(self.discovered_repos)} repositories")
        return list(self.discovered_repos)

    def _walk_tree_skill_paths(self, repo, root_sha, *, large_snapshot=False):
        """Enumerate a truncated snapshot by immutable subtree SHAs."""
        pending = [("", root_sha, frozenset())]
        cache = {}
        paths = []
        requests_used = 0
        expanded_entries = 0

        def incomplete(reason):
            return RuntimeError(f"{reason} for {repo}; cannot complete repository discovery")

        def fetch_tree(sha, recursive=False):
            nonlocal requests_used
            self._check_budget()
            if requests_used >= MAX_TREE_REQUESTS:
                raise incomplete("GitHub tree request limit exceeded")
            requests_used += 1
            url = f"{GITHUB_API}/repos/{repo}/git/trees/{quote(sha, safe='')}"
            # Omit recursive entirely for a direct listing: even recursive=0 enables it.
            tree = self._request(url, {"recursive": "1"}) if recursive else self._request(url)
            if (not isinstance(tree, dict) or tree.get("sha") != sha
                    or (tree.get("truncated") is not True and tree.get("truncated") is not False)
                    or not isinstance(tree.get("tree"), list)):
                raise incomplete("GitHub returned an incomplete or malformed subtree")
            return tree

        while pending:
            self._check_budget()
            prefix, sha, ancestors = pending.pop()
            if sha in ancestors:
                raise incomplete("GitHub tree ancestry cycle")
            if sha not in cache:
                # The root recursive result is already known to be truncated.
                # A large snapshot may still fit in whole child subtrees. Cache
                # complete responses by SHA; never use entries from truncated ones.
                recursive = large_snapshot and bool(prefix)
                tree = fetch_tree(sha, recursive=recursive)
                if recursive and tree["truncated"]:
                    recursive = False
                    tree = fetch_tree(sha)
                if tree["truncated"]:
                    raise incomplete("GitHub returned an incomplete or malformed subtree")
                cache[sha] = (recursive, tree["tree"])
            recursive, entries = cache[sha]
            # A SHA may be mounted at more than one path. Each occurrence still
            # counts toward expansion and needs its own correctly prefixed paths.
            expanded_entries += len(entries)
            if expanded_entries > MAX_TREE_ENTRIES:
                raise incomplete("GitHub tree expanded entry limit exceeded")
            child_ancestors = ancestors | {sha}
            seen = set()
            for entry in entries:
                self._check_budget()
                rel = entry.get("path") if isinstance(entry, dict) else None
                if (not isinstance(rel, str) or not rel
                        or any(part in {"", ".", ".."} for part in rel.split("/"))
                        or (not recursive and "/" in rel) or rel in seen
                        or entry.get("type") not in {"blob", "tree", "commit"}):
                    raise incomplete("GitHub returned a malformed subtree entry")
                seen.add(rel)
                path = prefix + rel
                if entry["type"] == "tree":
                    child_sha = entry.get("sha")
                    if not isinstance(child_sha, str) or not child_sha:
                        raise incomplete("GitHub returned a subtree without a SHA")
                    if child_sha in child_ancestors:
                        raise incomplete("GitHub tree ancestry cycle")
                    if not recursive:
                        pending.append((path + "/", child_sha, child_ancestors))
                elif entry["type"] == "blob" and self._is_skill_md_path(path):
                    paths.append(path)
        return sorted(paths)

    def get_skill_files_from_repo(self, repo):
        """Skip the 2026-08-27 registry copy during discovery only, keeping existing listings visible."""
        if is_registry_repo(repo) or repo.casefold() == "shivamchopra7/claude-skill-directory":
            return []
        skills = []

        # First try to search the repo for SKILL.md files
        url = f"{GITHUB_API}/search/code"
        params = {
            'q': f'filename:SKILL.md repo:{repo}',
            'per_page': 100,
        }

        try:
            result = self._request(url, params)
            # A complete search response can still represent only the first page.
            # Completing a repository from that page would omit its remaining skills.
            if isinstance(result, dict) and (
                result.get("incomplete_results") is True
                or (
                    isinstance(result.get("items"), list)
                    and type(result.get("total_count")) is int
                    and result["total_count"] > len(result["items"])
                )
            ):
                raise IncompleteDiscoveryResults("per-repo search inventory is incomplete")
        except IncompleteDiscoveryResults:
            # An incomplete per-repo index can still have a complete authoritative tree.
            try:
                metadata = self._request(f"{GITHUB_API}/repos/{repo}")
            except requests.HTTPError as exc:
                # Stale search results can outlive repository availability. Only the
                # repository endpoint's 404 proves this fallback cannot scan the repo;
                # tree failures below must still fail closed, not become empty results.
                if exc.response is None or exc.response.status_code != 404:
                    raise
                logger.warning("Repository is unavailable during discovery fallback: %s (HTTP 404)", repo)
                self._ensure_repo_candidate(repo)["unavailable"] = True
                return []
            default_branch = metadata["default_branch"]
            branch = quote(default_branch, safe="")
            tree = self._request(
                f"{GITHUB_API}/repos/{repo}/git/trees/{branch}", {"recursive": "1"}
            )
            if tree["truncated"] is True:
                root_sha = tree.get("sha")
                if not isinstance(root_sha, str) or not root_sha:
                    raise RuntimeError(f"GitHub returned a truncated tree without a root SHA for {repo}; cannot complete repository discovery") from None
                # The already-returned partial entry count is only a cost hint.
                # The inventory always comes from complete listings of immutable SHAs.
                hint = tree.get("tree")
                paths = self._walk_tree_skill_paths(
                    repo, root_sha, large_snapshot=isinstance(hint, list) and len(hint) >= MAX_TREE_REQUESTS
                )
            elif tree["truncated"] is not False:
                raise RuntimeError(f"GitHub returned a truncated tree for {repo}; cannot complete repository discovery") from None
            else:
                paths = [entry["path"] for entry in tree["tree"]
                         if entry["type"] == "blob" and self._is_skill_md_path(entry["path"])]
            return [
                {
                    "repo": repo,
                    "path": path,
                    "html_url": f"https://github.com/{repo}/blob/{branch}/{quote(path)}",
                    "branch": default_branch,
                }
                for path in paths
            ]
        except requests.HTTPError as exc:
            # A repository can disappear or become private between batches.
            if exc.response is None or exc.response.status_code not in (404, 422):
                raise
            if exc.response.status_code == 422:
                # Search also uses 422 for errors unrelated to repository availability.
                try:
                    self._request(f"{GITHUB_API}/repos/{repo}")
                except requests.HTTPError as repo_exc:
                    if repo_exc.response is None or repo_exc.response.status_code != 404:
                        raise
                else:
                    raise exc
            logger.warning("Repository is no longer searchable: %s (HTTP %s)",
                           repo, exc.response.status_code)
            self._ensure_repo_candidate(repo)["unavailable"] = True
            return []
        if result and result.get('items'):
            for item in result['items']:
                if not self._is_skill_md_path(item.get('path', '')):
                    continue
                skills.append({
                    'repo': repo,
                    'path': item['path'],
                    'html_url': item['html_url'],
                })

        return skills

    def download_skill(self, repo, path, output_dir, branch=None):
        """Download a SKILL.md file"""
        self._check_budget()
        output_dir = Path(output_dir)
        if source_identity({"repo": repo, "path": path})[:2] in self.listed_locations:
            logger.info("Skipping upstream-only listed source: %s/%s", repo, path)
            return False
        blocked_source = blocked_metadata_source(
            {"repo": repo, "path": path},
            self.security_blocklist,
        )
        if blocked_source:
            blocked_entry, source_field = blocked_source
            logger.warning(
                "Blocked security-listed discovered source: %s via %s (%s)",
                blocked_entry["repo"],
                source_field,
                path,
            )
            return False
        source_key = self._source_identity_key(repo, path)
        if self._archive_has_source(repo, path, output_dir):
            logger.info("Skipping already archived discovered source: %s/%s", repo, path)
            return False

        # Extract skill name from path
        parts = path.rsplit('/', 1)
        if len(parts) == 2:
            skill_dir = parts[0].split('/')[-1] if '/' in parts[0] else parts[0]
        else:
            skill_dir = repo.split('/')[-1]

        # Normalize to lowercase to prevent case conflicts on macOS/Windows
        skill_dir = normalize_name(skill_dir)

        # Try to fetch content
        branches = [branch] if branch is not None else ['main', 'master']
        for branch in branches:
            self._check_budget()
            url = f"{GITHUB_RAW}/{repo}/{quote(branch, safe='')}/{quote(path)}"
            try:
                resp = self._request(url, raw=True)
                if resp is None:
                    continue
                if resp.status_code == 200:
                    content = resp.text

                    # Validate it's a skill file
                    if '---' not in content[:100] and 'name:' not in content[:500]:
                        continue

                    semantic_seed_metadata = {
                        'name': skill_dir,
                        'repo': repo,
                        'path': path,
                    }
                    frontmatter = extract_frontmatter(content)
                    semantics = skill_semantic_fields(
                        Path(skill_dir),
                        metadata=semantic_seed_metadata,
                        frontmatter=frontmatter,
                        rel=Path(path),
                        content=content,
                        content_chars=4096,
                    )
                    classification = classify_category_from_semantics(semantics)
                    category = str(classification["category"])
                    key = build_skill_key(repo, path, name=skill_dir, category=category)

                    license_name = frontmatter.get('license')
                    if is_unresolved_license(license_name):
                        license_name = self._repo_license(repo)
                    legal_meta = build_legal_metadata(
                        repo=repo,
                        path=path,
                        branch=branch,
                        license_name=license_name,
                    )
                    metadata = {
                        'name': semantics["name"],
                        'repo': repo,
                        'path': path,
                        'github_branch': branch,
                        'category': category,
                        'source': f'github.com/{repo}',
                        'dir_name': skill_dir,
                        'downloaded_at': datetime.utcnow().isoformat() + 'Z',
                        'classification': {
                            'schema_version': 1,
                            **classification,
                        },
                        **legal_meta,
                    }
                    if semantics["description"]:
                        metadata["description"] = semantics["description"]

                    output_dir.mkdir(parents=True, exist_ok=True)
                    with tempfile.TemporaryDirectory(
                        prefix=".discover-scan-",
                        dir=output_dir,
                    ) as temp_dir:
                        temp_skill_path = Path(temp_dir) / skill_dir
                        temp_skill_path.mkdir(parents=True, exist_ok=True)
                        (temp_skill_path / 'SKILL.md').write_text(content, encoding='utf-8')
                        (temp_skill_path / 'metadata.json').write_text(
                            json.dumps(metadata, indent=2), encoding='utf-8'
                        )
                        is_safe, issues = self.security_scanner.scan_file(
                            temp_skill_path / 'SKILL.md'
                        )

                    if not is_safe:
                        issue_types = sorted(
                            {str(issue.get("type") or "unknown") for issue in issues}
                        )
                        logger.warning(
                            "Rejected discovered skill after security scan: %s/%s (%s)",
                            repo,
                            path,
                            ", ".join(issue_types[:8]),
                        )
                        return False

                    skill_path = ensure_unique_dir(output_dir / category, skill_dir, key, repo=repo)
                    metadata['dir_name'] = skill_path.name

                    with tempfile.TemporaryDirectory(
                        prefix=".discover-final-scan-",
                        dir=output_dir,
                    ) as temp_dir:
                        staged_skill_path = Path(temp_dir) / skill_path.name
                        if skill_path.exists():
                            shutil.copytree(skill_path, staged_skill_path)
                        else:
                            staged_skill_path.mkdir(parents=True, exist_ok=True)
                        (staged_skill_path / 'SKILL.md').write_text(content, encoding='utf-8')
                        (staged_skill_path / 'metadata.json').write_text(
                            json.dumps(metadata, indent=2), encoding='utf-8'
                        )
                        is_safe, issues = self.security_scanner.scan_file(
                            staged_skill_path / 'SKILL.md'
                        )

                    if not is_safe:
                        issue_types = sorted(
                            {str(issue.get("type") or "unknown") for issue in issues}
                        )
                        logger.warning(
                            "Rejected discovered skill after final archive scan: %s/%s (%s)",
                            repo,
                            path,
                            ", ".join(issue_types[:8]),
                        )
                        return False

                    skill_path.mkdir(parents=True, exist_ok=True)
                    (skill_path / 'SKILL.md').write_text(content, encoding='utf-8')
                    (skill_path / 'metadata.json').write_text(
                        json.dumps(metadata, indent=2), encoding='utf-8'
                    )
                    if source_key:
                        self._archive_source_index(output_dir).add(source_key)

                    return True
            except DiscoveryBudgetExpired:
                raise
            except Exception as e:
                if self.checkpointed:
                    raise
                logger.debug(f"Failed to fetch {url}: {e}")

        return False

    def _write_candidates_jsonl(self, output_path: str, discovered_at: str, repos_to_scan: list[str]) -> int:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        selected = set(repos_to_scan)
        written = 0
        with path.open("w", encoding="utf-8") as handle:
            for repo in sorted(self.repo_candidates):
                item = dict(self.repo_candidates[repo])
                item["discovered_at"] = discovered_at
                item["candidate_key"] = f"repo:{repo}"
                item["selected_for_scan"] = repo in selected
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
                written += 1
            for key in sorted(self.path_candidates):
                item = dict(self.path_candidates[key])
                item["discovered_at"] = discovered_at
                item["candidate_key"] = f"path:{item['repo']}:{item['path']}"
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
                written += 1
        return written

    def _update_priors(self, priors_path: str, discovered_at: str, repos_to_scan: list[str]) -> None:
        path = Path(priors_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            try:
                priors = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                priors = {}
        else:
            priors = {}

        repo_priors = priors.setdefault("repo_priors", {})
        topic_yield = priors.setdefault("topic_yield", {})
        query_yield = priors.setdefault("query_yield", {})
        priors["version"] = 1
        priors["runs"] = int(priors.get("runs", 0)) + 1
        priors["updated_at"] = discovered_at

        selected = set(repos_to_scan)
        for repo, record in self.repo_candidates.items():
            repo_state = repo_priors.setdefault(
                repo,
                {
                    "seen_runs": 0,
                    "selected_runs": 0,
                    "downloaded_skills": 0,
                    "topic_hits": 0,
                    "code_hits": 0,
                    "max_stars": 0,
                    "last_seen_at": "",
                },
            )
            repo_state["seen_runs"] += 1
            if repo in selected:
                repo_state["selected_runs"] += 1
            repo_state["downloaded_skills"] += int(record.get("downloaded_skills") or 0)
            repo_state["topic_hits"] += int(record.get("topic_hits") or 0)
            repo_state["code_hits"] += int(record.get("code_hits") or 0)
            repo_state["max_stars"] = max(repo_state["max_stars"], int(record.get("max_stars") or 0))
            repo_state["last_seen_at"] = discovered_at

        for topic, stats in self.topic_stats.items():
            topic_state = topic_yield.setdefault(
                topic,
                {"repo_hits": 0, "repo_selected": 0, "downloaded_skills": 0},
            )
            topic_state["repo_hits"] += int(stats.get("repo_hits") or 0)
            topic_state["repo_selected"] += int(stats.get("repo_selected") or 0)
            topic_state["downloaded_skills"] += int(stats.get("downloaded_skills") or 0)

        for query, stats in self.code_query_stats.items():
            query_state = query_yield.setdefault(
                query,
                {"repo_hits": 0, "path_hits": 0, "downloaded_skills": 0},
            )
            query_state["repo_hits"] += int(stats.get("repo_hits") or 0)
            query_state["path_hits"] += int(stats.get("path_hits") or 0)
            query_state["downloaded_skills"] += int(stats.get("downloaded_skills") or 0)

        path.write_text(json.dumps(priors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def run(
        self,
        output_dir='skills',
        output_json='sources/discovered.json',
        candidates_output='sources/learning/discovery_candidates.jsonl',
        priors_output='sources/learning/discovery_priors.json',
        progress_path=None,
        time_budget_seconds=0,
    ):
        """Run full discovery pipeline"""
        self.checkpointed = progress_path is not None
        if self.checkpointed and self.max_repos:
            raise ValueError("Resumable discovery must keep the entire repository inventory")
        self.deadline = time.monotonic() + time_budget_seconds if time_budget_seconds else None
        progress = None
        if progress_path is not None:
            progress_path = Path(progress_path)
            if progress_path.exists():
                progress = json.loads(progress_path.read_text(encoding="utf-8"))
                if not 0 <= progress["next_repo"] <= len(progress["repos"]):
                    raise ValueError("Discovery progress cursor is outside the repository inventory")
                if progress["next_repo"] == len(progress["repos"]):
                    progress = None
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        resumed = progress is not None

        if progress is None:
            # Finish the inventory before starting a cycle. An interrupted search is not a snapshot.
            logger.info("=== Phase 1: Topic Discovery ===")
            self.discover_by_topics()
            logger.info("\n=== Phase 2: Code Search ===")
            self.discover_by_code_search()
            repos_to_scan = sorted(self.discovered_repos)
            if self.max_repos:
                repos_to_scan = repos_to_scan[:self.max_repos]
            if self.checkpointed:
                if not repos_to_scan:
                    raise RuntimeError("Full discovery returned an empty repository inventory")
                progress = {
                    "started_at": datetime.utcnow().isoformat() + 'Z',
                    "repos": repos_to_scan,
                    "next_repo": 0,
                    "completed_at": None,
                }
        else:
            repos_to_scan = progress["repos"]
            self.discovered_repos = set(repos_to_scan)
            logger.info("Resuming full discovery at repository %s/%s",
                        progress["next_repo"], len(repos_to_scan))

        # Phase 3: Download skills from discovered repos
        logger.info("\n=== Phase 3: Download Skills ===")
        downloaded = 0

        logger.info(f"Scanning {len(repos_to_scan)} repositories for SKILL.md files")

        start = progress["next_repo"] if progress else 0
        selected_repos = []
        try:
            for index in range(start, len(repos_to_scan)):
                self._check_budget()
                repo = repos_to_scan[index]
                selected_repos.append(repo)
                repo_candidate = self._ensure_repo_candidate(repo)
                repo_candidate["selected_for_scan"] = True
                for topic in repo_candidate["topics"]:
                    self.topic_stats[topic]["repo_selected"] += 1
                logger.info(f"Scanning {repo}...")
                skill_files = self.get_skill_files_from_repo(repo)

                for skill in skill_files:
                    path_candidate = self._ensure_path_candidate(repo, skill["path"])
                    path_candidate["discovered_via_repo_scan"] = True
                    if self.download_skill(repo, skill['path'], output_dir, branch=skill.get('branch')):
                        downloaded += 1
                        self.skills.append({
                            'repo': repo,
                            'path': skill['path'],
                        })
                        repo_candidate["downloaded_skills"] += 1
                        path_candidate["downloaded"] = True
                        for topic in repo_candidate["topics"]:
                            self.topic_stats[topic]["downloaded_skills"] += 1
                        for query in repo_candidate["code_queries"]:
                            self.code_query_stats[query]["downloaded_skills"] += 1
                        logger.info(f"  ✓ Downloaded: {skill['path']}")
                if progress is not None:
                    progress["next_repo"] = index + 1
        except DiscoveryBudgetExpired:
            if progress is None:
                raise
            logger.info("Discovery batch budget reached; next repository is %s/%s",
                        progress["next_repo"], len(repos_to_scan))

        if resumed and progress["next_repo"] == start and downloaded == 0:
            raise RuntimeError("Discovery batch made no progress; retry instead of reporting success")

        # Save discovery results
        discovered_at = datetime.utcnow().isoformat() + 'Z'
        Path(output_json).parent.mkdir(parents=True, exist_ok=True)
        with open(output_json, 'w', encoding='utf-8') as f:
            json.dump({
                'discovered_at': discovered_at,
                'total_repos': len(self.discovered_repos),
                'total_skills': len(self.skills),
                'scanned_repos': progress["next_repo"] - start if progress else len(selected_repos),
                'limits': {
                    'max_repos': self.max_repos,
                    'max_topic_pages': self.max_topic_pages,
                    'max_code_pages': self.max_code_pages,
                    'skip_code_search': self.skip_code_search,
                    'request_delay': self.request_delay,
                },
                'repos': selected_repos,
                'skills': self.skills,
            }, f, indent=2, ensure_ascii=False)

        candidates_written = self._write_candidates_jsonl(
            candidates_output,
            discovered_at,
            selected_repos,
        )
        self._update_priors(priors_output, discovered_at, selected_repos)

        if progress is not None:
            if progress["next_repo"] == len(repos_to_scan):
                progress["completed_at"] = discovered_at
            progress_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = progress_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(progress, indent=2) + "\n", encoding="utf-8")
            temporary.replace(progress_path)
            logger.info("Full discovery progress: %s/%s (complete=%s)",
                        progress["next_repo"], len(repos_to_scan), bool(progress["completed_at"]))

        logger.info("\n=== Summary ===")
        logger.info(f"Repositories discovered: {len(self.discovered_repos)}")
        logger.info(f"Skills downloaded: {downloaded}")
        logger.info(f"Candidate records written: {candidates_written}")
        logger.info(f"Results saved to: {output_json}")
        logger.info(f"Priors saved to: {priors_output}")

        return self.skills


def main():
    import argparse

    parser = argparse.ArgumentParser(description='Discover skills from GitHub')
    parser.add_argument('--token', help='GitHub token (or set GITHUB_TOKEN env)')
    parser.add_argument('--output', default='skills', help='Output directory')
    parser.add_argument('--json', default='sources/discovered.json', help='JSON output')
    parser.add_argument('--progress', help='Persist a full discovery cycle cursor after each batch')
    parser.add_argument('--time-budget-seconds', type=int, default=0,
                        help='Cooperative batch budget; requires --progress (0 = unlimited)')
    parser.add_argument(
        '--max-repos',
        type=int,
        default=0,
        help='Maximum repositories to scan in download phase (0 = no limit)',
    )
    parser.add_argument(
        '--max-topic-pages',
        type=int,
        default=10,
        help='Maximum pages per topic query (default: 10)',
    )
    parser.add_argument(
        '--max-code-pages',
        type=int,
        default=10,
        help='Maximum pages per code search query (default: 10)',
    )
    parser.add_argument(
        '--skip-code-search',
        action='store_true',
        help='Skip the global code search phase for faster runs',
    )
    parser.add_argument(
        '--request-delay',
        type=float,
        default=2.0,
        help='Delay (seconds) between GitHub API requests (default: 2.0)',
    )
    parser.add_argument(
        '--candidates-output',
        default='sources/learning/discovery_candidates.jsonl',
        help='JSONL output path for candidate-level discovery events',
    )
    parser.add_argument(
        '--priors-output',
        default='sources/learning/discovery_priors.json',
        help='JSON output path for aggregated discovery priors',
    )

    args = parser.parse_args()
    if args.time_budget_seconds < 0 or (args.time_budget_seconds and not args.progress):
        parser.error('--time-budget-seconds must be non-negative and requires --progress')

    discoverer = GitHubTopicDiscovery(
        token=args.token,
        max_repos=args.max_repos,
        max_topic_pages=args.max_topic_pages,
        max_code_pages=args.max_code_pages,
        skip_code_search=args.skip_code_search,
        request_delay=args.request_delay,
    )
    discoverer.run(
        output_dir=args.output,
        output_json=args.json,
        candidates_output=args.candidates_output,
        priors_output=args.priors_output,
        progress_path=args.progress,
        time_budget_seconds=args.time_budget_seconds,
    )


if __name__ == '__main__':
    main()
