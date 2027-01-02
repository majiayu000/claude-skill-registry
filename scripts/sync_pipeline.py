#!/usr/bin/env python3
# ruff: noqa: E402
"""Source sync and registry build helpers."""

import json
import sys
from datetime import datetime
from pathlib import Path

# Add parent to path for imports
SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(SCRIPT_DIR))

from discover_by_topic import GitHubTopicDiscovery
from sync_download import download_skills as download_skills
from sync_pipeline_support import _source_count, logger
from utils import build_skill_key, build_source_url, is_registry_repo, iter_source_skills

from crawler.skillsmp_sync import SkillsMPSync


def sync_skillsmp(output_path: str, max_skills: int = 50000, keep_on_empty: bool = True) -> int:
    """Sync skills from SkillsMP."""
    logger.info("=" * 60)
    logger.info("STEP 1: Syncing from SkillsMP.com")
    logger.info("=" * 60)

    output_file = Path(output_path)
    existing_count = _source_count(output_file) if output_file.exists() else 0

    syncer = SkillsMPSync()
    skills = syncer.sync(max_skills=max_skills)
    synced_count = len(skills)

    # Guardrail: avoid replacing a known non-empty source with empty output.
    if keep_on_empty and synced_count == 0 and existing_count > 0:
        logger.warning(
            "SkillsMP sync returned 0; keeping existing source file "
            f"({existing_count} skills) at {output_path}."
        )
        return existing_count

    syncer.save(output_path)

    logger.info(f"Synced {synced_count} skills to {output_path}")
    return synced_count


def sync_github_discovery(
    output_dir: str,
    output_json: str,
    token: str = "",
    max_repos: int = 0,
    max_topic_pages: int = 10,
    max_code_pages: int = 10,
    skip_code_search: bool = False,
    request_delay: float = 2.0,
) -> int:
    """Refresh discovered source via GitHub topics + code search."""
    logger.info("=" * 60)
    logger.info("STEP 1B: Syncing from GitHub discovery")
    logger.info("=" * 60)

    effective_skip_code_search = bool(skip_code_search)
    if not token and not effective_skip_code_search:
        logger.warning(
            "No GITHUB_TOKEN provided for GitHub discovery; "
            "forcing skip_code_search to avoid repeated 401 errors."
        )
        effective_skip_code_search = True

    discoverer = GitHubTopicDiscovery(
        token=token or None,
        max_repos=max_repos,
        max_topic_pages=max_topic_pages,
        max_code_pages=max_code_pages,
        skip_code_search=effective_skip_code_search,
        request_delay=request_delay,
    )
    skills = discoverer.run(output_dir=output_dir, output_json=output_json)
    logger.info(f"GitHub discovery synced {len(skills)} skills to {output_json}")
    return len(skills)


def build_unified_registry(
    sources_dir: Path,
    output_path: Path,
    include_skillsmp: bool = False,
) -> int:
    """Build unified registry from all sources."""
    logger.info("=" * 60)
    logger.info("STEP 2: Building unified registry")
    logger.info("=" * 60)

    from listed_skills import load_listed_skills, source_identity

    # The downloader probes branches itself. Do not acquire a listed source
    # through an independent discovery catalog either.
    listed_locations = {source_identity(s)[:2] for s in load_listed_skills(sources_dir)}
    all_skills = []
    seen = set()

    # First-wins deduplication must not let automatic discovery shadow a
    # reviewed source row, especially its exact commit pin and license.
    discovery_files = {"discovered.json", "github_search.json", "crawled.json", "skillsmp.json"}
    source_files = sorted(sources_dir.glob("*.json"), key=lambda path: path.name in discovery_files)
    for source_file in source_files:
        if source_file.name == "listed.json":
            continue
        if not include_skillsmp and source_file.name == "skillsmp.json":
            logger.info("Skipping skillsmp.json (SkillsMP source disabled)")
            continue
        logger.info(f"Loading {source_file.name}...")
        with open(source_file) as f:
            source = json.load(f)

        source_name = source.get("name", source_file.stem)

        for skill in iter_source_skills(source):
            if source_identity(skill)[:2] in listed_locations:
                continue
            # Create unique key
            repo = skill.get("repo", "")
            if is_registry_repo(repo):
                continue
            name = skill.get("name", "")
            path = skill.get("path", "")
            if isinstance(path, str) and path.strip().strip("/") == ".":
                path = ""
            # An explicit root file must precede guesses about nested skill folders.
            if (
                source_file.name == "community.json"
                and not path
                and repo
                and skill.get("source_url") == build_source_url(repo, "SKILL.md")
            ):
                path = "SKILL.md"
            key = build_skill_key(
                repo,
                path,
                name=name,
                category=skill.get("category", "development"),
            )

            if key in seen:
                continue
            seen.add(key)

            record = {
                "name": name,
                "description": skill.get("description", ""),
                "repo": repo,
                "path": path,
                "category": skill.get("category", "development"),
                "tags": skill.get("tags", []),
                "stars": skill.get("stars", 0),
                "source": source_name,
                "featured": skill.get("featured", False),
            }
            for legal_key in (
                "author",
                "source_url",
                "license",
                "copyright",
                "permission_note",
                "distribution",
            ):
                raw_value = skill.get(legal_key)
                if raw_value is None:
                    continue
                value = str(raw_value).strip()
                if value:
                    record[legal_key] = value

            all_skills.append(record)

    # Sort by stars (descending) then name
    all_skills.sort(key=lambda x: (-x.get("stars", 0), x["name"].lower()))

    registry = {
        "version": "2.0.0",
        "updated_at": datetime.utcnow().isoformat() + "Z",
        "total_count": len(all_skills),
        "skills": all_skills,
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2, ensure_ascii=False)

    logger.info(f"Built registry with {len(all_skills)} unique skills")
    return len(all_skills)

def should_fail_on_empty_download(stats: dict) -> bool:
    """Return True when the download pass failed on an empty archive."""
    downloaded = int(stats.get("downloaded", 0))
    failed = int(stats.get("failed", 0))
    skipped = int(stats.get("skipped", 0))
    return downloaded == 0 and failed > 0 and skipped == 0
