#!/usr/bin/env python3
"""
Build Search Index v2.0 - Generate lightweight search index.

Primary source is the archived skills tree, scanned recursively:
- <archive-root>/**/SKILL.md

Output files:
- search-index.json - Compatibility pointer to search shard manifest
- search-index-manifest.json + search-shards/*.json - Full search records
- skill-detail-shards/<id-prefix>.json - Full lite records for detail lookup
- categories/index.json + categories/<category>/manifest.json - Category parts
- featured.json - Top 100 skills by stars
- stats.json - Explicit raw/indexed/deduplicated counters
"""

import argparse
import base64
import hashlib
import json
import logging
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from build_static_skill_pages import (
    attach_security_scans,
    group_skill_copies,
    select_featured_skills,
)
from category_taxonomy import get_category_code, get_taxonomy, resolve_category
from index_artifacts import write_category_artifacts, write_search_artifacts, write_signal_artifacts
from listed_skills import load_listed_skills, merge_listed_skills
from official_sources import is_official_repo, load_official_owners
from plugin_index import build_plugins_index, load_plugins_with_fallback
from rebuild_registry import safe_write_gzip_json, safe_write_json
from search_sources import (
    asset_ranking_penalty,
    count_named_files,
    has_install_location,
    infer_compatible_agents,
    infer_install_status,
    legacy_asset_free_record,
    load_from_registry,
    load_registry_count,
    scan_skills_v2,
    validated_published_asset_fields,
)
from utils import is_registry_repo

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)
# First-paint catalog index used by the static Pages app. Full search shards
# remain available through search-index.json as a compatibility pointer.
LITE_INDEX_LIMIT = 5000


def utc_now_isoformat() -> str:
    """Return a stable UTC timestamp with trailing Z."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def truncate_text(text: Any, max_length: int) -> str:
    """Truncate text to max length with ellipsis."""
    if not text:
        return ""
    if isinstance(text, list):
        text = " ".join(str(t) for t in text if t)
    text = str(text).strip().replace("\n", " ").replace("\r", "")
    if len(text) <= max_length:
        return text
    return text[: max_length - 3] + "..."


def get_stable_id(install: str, branch: str) -> str:
    """Build a stable URL-safe skill id from install path and branch."""
    key = f"{install}|{branch or 'main'}".encode("utf-8")
    digest = hashlib.sha256(key).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=").lower()


def infer_security_status(skill: Dict[str, Any]) -> str:
    """Return per-skill security status when available; otherwise unknown."""
    status = skill.get("security_status") or skill.get("security")
    if isinstance(status, str):
        normalized = status.lower()
        if normalized in {"passed", "failed", "unknown"}:
            return normalized
    return "unknown"


def validate_security_decision(decision: Any, context: str) -> Dict[str, Any]:
    """Return a valid security decision or raise with a precise evidence error."""
    if not isinstance(decision, dict):
        raise ValueError(f"Missing security_decision for {context}")
    status = decision.get("status")
    if status not in {"passed", "failed"}:
        raise ValueError(f"Invalid security_decision.status for {context}: {status!r}")
    scanner = decision.get("scanner")
    if not isinstance(scanner, dict):
        raise ValueError(f"Missing security_decision.scanner for {context}")
    for key in ("name", "version", "ruleset_sha256"):
        if not scanner.get(key):
            raise ValueError(f"Missing security_decision.scanner.{key} for {context}")
    provenance = decision.get("provenance")
    if not isinstance(provenance, dict):
        raise ValueError(f"Missing security_decision.provenance for {context}")
    for key in ("content_sha256", "scanned_at"):
        if not provenance.get(key):
            raise ValueError(f"Missing security_decision.provenance.{key} for {context}")
    return decision


def load_security_report_decisions(
    report_path: Path,
    require_security_evidence: bool,
) -> tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Load per-skill security decisions from the required security report."""
    if not report_path.exists():
        if require_security_evidence:
            raise FileNotFoundError(f"Required security evidence is missing: {report_path}")
        return {}, {}

    with open(report_path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    skills = payload.get("skills")
    if not isinstance(skills, list):
        if require_security_evidence:
            raise ValueError(f"Security report is missing per-skill evidence: {report_path}")
        return {}, payload

    decisions: Dict[str, Dict[str, Any]] = {}
    for index, result in enumerate(skills):
        if not isinstance(result, dict):
            if require_security_evidence:
                raise ValueError(f"Security report result is not an object: skills[{index}]")
            continue
        archive_path = result.get("path")
        if not isinstance(archive_path, str) or not archive_path.strip():
            if require_security_evidence:
                raise ValueError(f"Security report result is missing path: skills[{index}]")
            continue
        decision = result.get("security_decision")
        if not isinstance(decision, dict) and not require_security_evidence:
            continue
        decisions[archive_path] = validate_security_decision(
            decision,
            archive_path,
        )

    return decisions, payload


def score_skill_quality(
    skill: Dict[str, Any], install_status: str, security_status: str
) -> Dict[str, Any]:
    """Compute a transparent first-pass quality score from existing metadata."""
    description = str(skill.get("description", "") or "")
    repo = str(skill.get("repo", "") or "")
    path = str(skill.get("path", "") or "")
    tags = skill.get("tags", []) or []
    stars = int(skill.get("stars", 0) or 0)

    components = {
        "description": 20 if len(description) >= 80 else 12 if len(description) >= 30 else 4,
        "repo": 15 if repo and "/" in repo else 0,
        "path": 15 if has_install_location(path) else 0,
        "tags": 10 if len(tags) >= 3 else 6 if tags else 0,
        "install": (
            20 if install_status == "known_good" else 8 if install_status == "unknown" else 0
        ),
        "security": 10 if security_status == "passed" else 0,
        "popularity": 10 if stars >= 1000 else 6 if stars >= 100 else 3 if stars > 0 else 0,
    }
    score = sum(components.values())
    if install_status in {"broken", "risky"}:
        score = min(score, 45)
    if security_status == "failed":
        score = min(score, 50)

    if security_status == "failed" or install_status == "broken":
        grade = "blocked"
    elif score >= 85:
        grade = "S"
    elif score >= 70:
        grade = "A"
    elif score >= 55:
        grade = "B"
    elif score >= 40:
        grade = "C"
    else:
        grade = "unknown"

    return {
        "quality_score": score,
        "quality_grade": grade,
        "score_inputs": components,
    }


def score_skill_trust(
    repo: str, path: str, install_status: str, security_status: str, stars: int
) -> int:
    """Compute trust score without treating missing security evidence as clean."""
    return min(
        100,
        (30 if repo and "/" in repo else 0)
        + (25 if has_install_location(path) else 0)
        + (20 if install_status == "known_good" else 8 if install_status == "unknown" else 0)
        + (15 if security_status == "passed" else 0)
        + (10 if stars > 0 else 0),
    )


def build_search_index(
    skills: List[Dict],
    output_dir: Path,
    source_name: str = "skills",
    archive_skill_md_count_raw: Optional[int] = None,
    archive_metadata_count_raw: Optional[int] = None,
    registry_skill_count_dedup: Optional[int] = None,
    require_security_evidence: bool = False,
    security_report_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build the lightweight search index."""
    logger.info(f"Building index from {len(skills)} {source_name}...")
    resolved_security_report_path = security_report_path or (output_dir / "security-report.json")
    security_decisions_by_path, _security_report = load_security_report_decisions(
        resolved_security_report_path,
        require_security_evidence,
    )

    # Build minimal search index
    search_index = {"v": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "t": 0, "s": []}
    records_by_key: Dict[str, Dict[str, Dict[str, Any]]] = {}
    quality_records_by_id: Dict[str, Dict[str, Any]] = {}
    security_records_by_id: Dict[str, Dict[str, Any]] = {}
    ranking_records_by_id: Dict[str, Dict[str, Any]] = {}

    for skill in skills:
        if is_registry_repo(skill.get("repo", "")):
            continue
        name = skill.get("name", "")
        description = skill.get("description", "")
        category = resolve_category(skill.get("category", "other"), allow_unknown=True)
        tags = skill.get("tags", [])
        stars = skill.get("stars", 0)
        repo = skill.get("repo", "")
        install = skill.get("install", repo)
        branch = skill.get("branch", "main")
        path = skill.get("path", "")
        archive_path = skill.get("archive_path", "")
        skill_id = get_stable_id(install, branch)
        owner = repo.split("/", 1)[0] if "/" in repo else ""
        listed = skill.get("tier") == "listed"
        install_status = "unknown" if listed else infer_install_status(repo, path, install)
        security_decision = None
        if not listed and isinstance(archive_path, str) and archive_path:
            security_decision = security_decisions_by_path.get(archive_path)
        if require_security_evidence and not listed and not security_decision:
            raise ValueError(
                f"Missing required security evidence for {archive_path or install or name}"
            )
        security_status = "unknown" if listed else (
            security_decision["status"] if security_decision else infer_security_status(skill)
        )
        compatible_agents = infer_compatible_agents(skill)
        quality = score_skill_quality(skill, install_status, security_status)
        quality_score = quality["quality_score"]
        quality_grade = quality["quality_grade"]
        trust_score = score_skill_trust(repo, path, install_status, security_status, stars)
        asset_fields = {} if listed else validated_published_asset_fields(skill)
        asset_penalty = asset_ranking_penalty(asset_fields)

        # Minimal record
        mini_record = {
            "n": name,
            "d": truncate_text(description, 80),
            "c": get_category_code(category),
            "g": tags[:5] if tags else [],
            "r": stars,
            "i": install,
            "b": branch,  # branch for GitHub URL
            **({"tier": "listed"} if listed else {}),
            **({"a": asset_fields["asset_state"]} if "asset_state" in asset_fields else {}),
            **({"l": asset_fields["asset_liveness"]} if "asset_liveness" in asset_fields else {}),
        }
        # Full record
        full_record = {
            "name": name,
            "description": truncate_text(description, 500),
            "content_fingerprint": skill.get("content_fingerprint", ""),
            "license": skill.get("license", ""),
            "author": skill.get("author", ""),
            "repo": repo,
            "path": path,
            "branch": branch,
            "category": category,
            "tags": tags[:10] if tags else [],
            "stars": stars,
            "install": install,
            "source": skill.get("source", ""),
            **({"tier": "listed"} if listed else {}),
            "id": skill_id,
            "owner": owner,
            "quality_grade": quality_grade,
            "quality_score": quality_score,
            "security_status": security_status,
            "install_status": install_status,
            "trust_score": trust_score,
            "compatible_agents": compatible_agents,
            **asset_fields,
        }

        lite_record = {
            "id": skill_id,
            "name": name,
            "description": truncate_text(description, 180),
            "category": category,
            "tags": tags[:8] if tags else [],
            "repo": repo,
            "owner": owner,
            "path": path,
            "install": install,
            "branch": branch,
            "stars": stars,
            "source": skill.get("source", ""),
            **({"tier": "listed"} if listed else {}),
            "quality_grade": quality_grade,
            "security_status": security_status,
            "install_status": install_status,
            "quality_score": quality_score,
            "trust_score": trust_score,
            "compatible_agents": compatible_agents,
            **asset_fields,
            "_asset_ranking_penalty": asset_penalty,
            "_description_length": len(description),
            **({"_listed_description": description} if listed else {}),
        }
        if archive_path:
            lite_record["archive_path"] = archive_path
        dedupe_key = f"{install}|{branch}"
        existing_records = records_by_key.get(dedupe_key)
        existing = existing_records["lite"] if existing_records else None
        candidate_rank = (
            stars,
            quality_score,
            len(description),
            json.dumps(
                legacy_asset_free_record(full_record),
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ),
            -asset_penalty,
            json.dumps(full_record, ensure_ascii=True, sort_keys=True, separators=(",", ":")),
        )
        existing_rank = (
            (
                int(existing.get("stars", 0) or 0),
                int(existing.get("quality_score", 0) or 0),
                int(existing.get("_description_length", 0) or 0),
                json.dumps(
                    legacy_asset_free_record(existing_records["full"]),
                    ensure_ascii=True,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                -float(existing.get("_asset_ranking_penalty", 0.1)),
                json.dumps(
                    existing_records["full"],
                    ensure_ascii=True,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            )
            if existing_records
            else None
        )
        if not existing or (existing_rank is not None and candidate_rank > existing_rank):
            records_by_key[dedupe_key] = {
                "mini": mini_record,
                "full": full_record,
                "lite": lite_record,
            }
            quality_records_by_id[skill_id] = {
                "id": skill_id,
                "install": install,
                "branch": branch,
                "quality_grade": quality_grade,
                "quality_score": quality_score,
                "score_inputs": quality["score_inputs"],
            }
            security_records_by_id[skill_id] = {
                "id": skill_id,
                "install": install,
                "branch": branch,
                "archive_path": archive_path,
                "security_status": security_status,
                "install_status": install_status,
            }
            if security_decision:
                security_records_by_id[skill_id]["security_decision"] = security_decision
            ranking_records_by_id[skill_id] = {
                "id": skill_id,
                "install": install,
                "branch": branch,
                "stars": stars,
                "quality_score": quality_score,
                "trust_score": trust_score,
                "asset_ranking_penalty": asset_penalty,
                "recommended_score": max(
                    0,
                    round(
                        quality_score * 0.45 + trust_score * 0.30 + min(100, stars**0.5) * 0.25,
                        2,
                    ),
                ),
            }

    # Every published search/category view must use the same stable-key winners
    # as the lite index; otherwise the strict full-index reader rejects the
    # generator's own duplicate records.
    categories: Dict[str, List[Dict]] = {}
    featured_skills = []
    for records in records_by_key.values():
        full_record = records["full"]
        category = full_record["category"]
        categories.setdefault(category, []).append(full_record)
        if full_record["stars"] > 0:
            featured_skills.append(full_record)
        search_index["s"].append(records["mini"])
    search_index["t"] = len(search_index["s"])

    # Preserve popularity ordering while breaking otherwise equal ranks by live assets.
    search_index["s"].sort(
        key=lambda x: (
            -x.get("r", 0),
            asset_ranking_penalty(
                {
                    "asset_state": x.get("a"),
                    "asset_liveness": x.get("l"),
                }
            ),
            x.get("i", ""),
            x.get("n", ""),
        )
    )
    featured_skills.sort(
        key=lambda x: (
            -x.get("stars", 0),
            asset_ranking_penalty(x),
            x.get("install", ""),
            x.get("name", ""),
        )
    )
    independent_skills = group_skill_copies(
        records["full"] for records in records_by_key.values()
    )
    canonical_sources = {}
    for group in independent_skills:
        canonical_id = group["id"]
        canonical_sources[canonical_id] = group["copies"]
        for copy in group["copies"]:
            records = records_by_key[f"{copy['install']}|{copy['branch']}"]
            for view in ("mini", "lite", "full"):
                records[view].update({
                    "canonical_id": canonical_id,
                    "copies": group["repository_count"],
                    "is_canonical": records["full"]["id"] == canonical_id,
                })
    page_records = attach_security_scans(select_featured_skills(independent_skills), security_records_by_id)
    for record in page_records:
        record["archive_path"] = records_by_key[f"{record['install']}|{record['branch']}"]["lite"].get("archive_path", "")
    safe_write_json(output_dir / "page-catalog.json", {
        "schema_version": 1,
        "updated_at": utc_now_isoformat(),
        "independent_skill_count": len(independent_skills),
        "count": len(page_records),
        "skills": page_records,
    })
    page_by_install = {
        (copy["install"], copy["branch"]): f"skills/{record['page_slug']}/"
        for record in page_records for copy in record["copies"]
    }
    for records in records_by_key.values():
        source_key = (records["full"]["install"], records["full"]["branch"])
        if source_key in page_by_install:
            for view in ("mini", "lite", "full"):
                records[view]["u"] = page_by_install[source_key]

    featured_skills = featured_skills[:100]
    all_lite_skills = sorted(
        (records["lite"] for records in records_by_key.values()),
        key=lambda x: (
            x.get("quality_score", 0),
            x.get("trust_score", 0),
            x.get("stars", 0),
            -x.get("_asset_ranking_penalty", 0.1),
        ),
        reverse=True,
    )
    all_lite_skills = [
        {key: value for key, value in skill.items() if not key.startswith("_")}
        for skill in all_lite_skills
    ]
    # Copies remain addressable in full/detail artifacts, but must not consume
    # the bounded startup slots that help users discover independent skills.
    lite_skills = [skill for skill in all_lite_skills if skill["is_canonical"]][:LITE_INDEX_LIMIT]
    # Search all must retain the description used to match each highlighted source.
    for skill in lite_skills:
        key = f"{skill['install']}|{skill['branch']}"
        records_by_key[key]["mini"]["d"] = skill["description"]
    ranking_records = sorted(
        ranking_records_by_id.values(),
        key=lambda x: (
            x.get("recommended_score", 0),
            -x.get("asset_ranking_penalty", 0.1),
        ),
        reverse=True,
    )

    # Create output directories
    output_dir.mkdir(parents=True, exist_ok=True)
    categories_dir = output_dir / "categories"
    categories_dir.mkdir(exist_ok=True)
    safe_write_json(
        output_dir / "category-taxonomy.json",
        get_taxonomy().public_contract(updated_at=utc_now_isoformat()),
    )

    search_artifacts = write_search_artifacts(
        search_index["s"],
        output_dir,
        version=search_index["v"],
        updated_at=utc_now_isoformat(),
    )
    logger.info(
        f"  search-index.json pointer: {search_artifacts.index_size_bytes / 1024 / 1024:.2f} MB"
    )
    logger.info(
        f"  search shards: {search_artifacts.shard_count} "
        f"(largest {search_artifacts.largest_shard_bytes / 1024 / 1024:.2f} MB)"
    )

    # Write SkillHub Plus lite and scoring indexes.
    lite_index = {
        "schema_version": 1,
        "version": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "updated_at": utc_now_isoformat(),
        "total_count": len(all_lite_skills),
        "included_count": len(lite_skills),
        "limit": LITE_INDEX_LIMIT,
        "raw_count": len(skills),
        "dedupe_key": "install|branch",
        "skills": lite_skills,
    }
    search_index_lite_path = output_dir / "search-index-lite.json"
    with open(search_index_lite_path, "w", encoding="utf-8") as f:
        json.dump(lite_index, f, ensure_ascii=False, separators=(",", ":"))

    search_index_lite_gz_path = output_dir / "search-index-lite.json.gz"
    safe_write_gzip_json(search_index_lite_gz_path, lite_index)

    # Detail lookups need the same deduplicated records beyond the startup cap.
    # The stable id's first character selects a small, directly addressable shard.
    detail_fields = (
        "id",
        "name",
        "description",
        "category",
        "tags",
        "stars",
        "install",
        "branch",
        "repo",
        "archive_path",
        "source",
        "quality_grade",
        "security_status",
        "install_status",
        "quality_score",
        "trust_score",
        "compatible_agents",
        "canonical_id",
        "copies",
        "is_canonical",
        "tier",
        "u",
    )
    detail_shards: Dict[str, List[Dict[str, Any]]] = {}
    for skill in all_lite_skills:
        detail_record = {field: skill[field] for field in detail_fields if field in skill}
        if skill.get("tier") == "listed":
            # Only the on-demand shard gets the full winning metadata description.
            key = f"{skill['install']}|{skill['branch']}"
            detail_record["listed_description"] = records_by_key[key]["lite"]["_listed_description"]
        if skill["is_canonical"]:
            detail_record["source_copies"] = canonical_sources[skill["canonical_id"]]
        detail_shards.setdefault(skill["id"][0], []).append(detail_record)
    detail_shards_dir = output_dir / "skill-detail-shards"
    detail_shards_dir.mkdir(exist_ok=True)
    for stale_path in detail_shards_dir.glob("*.json"):
        if stale_path.stem not in detail_shards:
            stale_path.unlink()
    detail_updated_at = utc_now_isoformat()
    detail_shard_sizes = []
    for prefix, shard_skills in sorted(detail_shards.items()):
        shard_path = detail_shards_dir / f"{prefix}.json"
        safe_write_json(
            shard_path,
            {
                "schema_version": 1,
                "updated_at": detail_updated_at,
                "prefix": prefix,
                "count": len(shard_skills),
                "skills": shard_skills,
            },
        )
        detail_shard_sizes.append(shard_path.stat().st_size)

    quality_artifacts = write_signal_artifacts(
        list(quality_records_by_id.values()),
        output_dir,
        artifact_name="quality-index",
        shard_dir_name="quality-shards",
        record_schema="quality-v1",
        shard_strategy="bounded-sequential-scan-order",
        updated_at=utc_now_isoformat(),
    )
    security_artifacts = write_signal_artifacts(
        list(security_records_by_id.values()),
        output_dir,
        artifact_name="security-index",
        shard_dir_name="security-shards",
        record_schema="security-v1",
        shard_strategy="bounded-sequential-scan-order",
        updated_at=utc_now_isoformat(),
    )
    ranking_artifacts = write_signal_artifacts(
        ranking_records,
        output_dir,
        artifact_name="ranking-index",
        shard_dir_name="ranking-shards",
        record_schema="ranking-v1",
        shard_strategy="bounded-sequential-score-desc",
        updated_at=utc_now_isoformat(),
    )

    logger.info(
        f"  search-index-lite.json: {search_index_lite_path.stat().st_size / 1024 / 1024:.2f} MB"
    )
    logger.info(
        f"  skill detail shards: {len(detail_shards)} "
        f"(largest {max(detail_shard_sizes, default=0) / 1024 / 1024:.2f} MB)"
    )
    logger.info(
        f"  quality-index.json pointer: {quality_artifacts.index_size_bytes / 1024 / 1024:.2f} MB"
    )
    logger.info(
        f"  quality shards: {quality_artifacts.shard_count} "
        f"(largest {quality_artifacts.largest_shard_bytes / 1024 / 1024:.2f} MB)"
    )
    logger.info(
        f"  security-index.json pointer: {security_artifacts.index_size_bytes / 1024 / 1024:.2f} MB"
    )
    logger.info(
        f"  security shards: {security_artifacts.shard_count} "
        f"(largest {security_artifacts.largest_shard_bytes / 1024 / 1024:.2f} MB)"
    )
    logger.info(
        f"  ranking-index.json pointer: {ranking_artifacts.index_size_bytes / 1024 / 1024:.2f} MB"
    )
    logger.info(
        f"  ranking shards: {ranking_artifacts.shard_count} "
        f"(largest {ranking_artifacts.largest_shard_bytes / 1024 / 1024:.2f} MB)"
    )

    category_artifacts = write_category_artifacts(
        categories,
        categories_dir,
        updated_at=utc_now_isoformat(),
        category_code=get_category_code,
    )
    for category in category_artifacts.categories:
        logger.info(
            f"  {category['manifest']}: {category['count']} skills in "
            f"{category['part_count']} part(s)"
        )

    # Write featured
    featured_data = {
        "schema_version": 1,
        "updated_at": utc_now_isoformat(),
        "count": len(featured_skills),
        "skills": featured_skills,
    }
    with open(output_dir / "featured.json", "w", encoding="utf-8") as f:
        json.dump(featured_data, f, ensure_ascii=False, indent=2)

    logger.info(f"  featured.json: {len(featured_skills)} skills")

    # Write stats
    repo_counts: Counter[str] = Counter()
    for record in search_index["s"]:
        install = str(record.get("i") or "")
        parts = install.split("/")
        repo = f"{parts[0]}/{parts[1]}" if len(parts) >= 2 else install
        if repo:
            repo_counts[repo] += 1

    category_counts = [
        {
            "name": category["name"],
            "code": category["code"],
            "count": category["count"],
        }
        for category in category_artifacts.categories
    ]
    official_skill_count = sum(
        1 for group in independent_skills if is_official_repo(str(group.get("repo") or ""))
    )
    asset_state_counts = Counter(
        record["asset_state"]
        for records in records_by_key.values()
        if "asset_state" in (record := records["full"])
    )
    asset_liveness_counts = Counter(
        record["asset_liveness"]
        for records in records_by_key.values()
        if "asset_liveness" in (record := records["full"])
    )

    plugins_count_path = output_dir / "plugins.json"
    plugin_count = 0
    if plugins_count_path.exists():
        try:
            with open(plugins_count_path, "r", encoding="utf-8") as f:
                plugin_count = json.load(f).get("count", 0)
        except Exception:
            pass

    # The scan-shaped public set is the stable-key winner set published by the
    # search and category artifacts. Keep the pre-dedup scan size in the
    # explicit raw archive counters and search-index-lite.json.raw_count.
    indexed_skill_count_scan_shape = len(search_index["s"])
    stats = {
        "schema_version": 1,
        "updated_at": utc_now_isoformat(),
        "archive_skill_md_count_raw": archive_skill_md_count_raw,
        "archive_metadata_count_raw": archive_metadata_count_raw,
        "indexed_skill_count_scan_shape": indexed_skill_count_scan_shape,
        "registry_skill_count_dedup": registry_skill_count_dedup,
        "total_plugins": plugin_count,
        "categories": len(categories),
        "category_counts": category_counts,
        "unique_repo_count": len(repo_counts),
        "official_skill_count": official_skill_count,
        "official_source_owners": sorted(load_official_owners()),
        "top_repositories": [
            {"repo": repo, "count": count} for repo, count in repo_counts.most_common(10)
        ],
        "featured_count": len(featured_skills),
        "independent_skill_count": len(independent_skills),
        "static_skill_page_count": len(page_records),
        "asset_state_counts": dict(sorted(asset_state_counts.items())),
        "asset_liveness_counts": dict(sorted(asset_liveness_counts.items())),
        "index_size_bytes": search_artifacts.index_size_bytes,
        "index_size_gzip_bytes": search_artifacts.index_size_gzip_bytes,
        "search_shard_count": search_artifacts.shard_count,
        "search_largest_shard_bytes": search_artifacts.largest_shard_bytes,
        "search_largest_shard_gzip_bytes": search_artifacts.largest_shard_gzip_bytes,
        "category_shard_count": category_artifacts.shard_count,
        "category_largest_part_bytes": category_artifacts.largest_part_bytes,
        "category_largest_part_gzip_bytes": category_artifacts.largest_part_gzip_bytes,
        "lite_index_count": len(all_lite_skills),
        "lite_index_included_count": len(lite_skills),
        "lite_index_size_bytes": search_index_lite_path.stat().st_size,
        "lite_index_gzip_size_bytes": search_index_lite_gz_path.stat().st_size,
        "quality_index_size_bytes": quality_artifacts.index_size_bytes,
        "quality_index_gzip_size_bytes": quality_artifacts.index_size_gzip_bytes,
        "quality_shard_count": quality_artifacts.shard_count,
        "quality_largest_shard_bytes": quality_artifacts.largest_shard_bytes,
        "quality_largest_shard_gzip_bytes": quality_artifacts.largest_shard_gzip_bytes,
        "security_index_size_bytes": security_artifacts.index_size_bytes,
        "security_index_gzip_size_bytes": security_artifacts.index_size_gzip_bytes,
        "security_shard_count": security_artifacts.shard_count,
        "security_largest_shard_bytes": security_artifacts.largest_shard_bytes,
        "security_largest_shard_gzip_bytes": security_artifacts.largest_shard_gzip_bytes,
        "ranking_index_size_bytes": ranking_artifacts.index_size_bytes,
        "ranking_index_gzip_size_bytes": ranking_artifacts.index_size_gzip_bytes,
        "ranking_shard_count": ranking_artifacts.shard_count,
        "ranking_largest_shard_bytes": ranking_artifacts.largest_shard_bytes,
        "ranking_largest_shard_gzip_bytes": ranking_artifacts.largest_shard_gzip_bytes,
        "largest_generated_file_bytes": max(
            search_artifacts.largest_shard_bytes,
            search_artifacts.largest_shard_gzip_bytes,
            category_artifacts.largest_part_bytes,
            category_artifacts.largest_part_gzip_bytes,
            search_index_lite_path.stat().st_size,
            search_index_lite_gz_path.stat().st_size,
            max(detail_shard_sizes, default=0),
            quality_artifacts.index_size_bytes,
            quality_artifacts.index_size_gzip_bytes,
            quality_artifacts.largest_shard_bytes,
            quality_artifacts.largest_shard_gzip_bytes,
            security_artifacts.index_size_bytes,
            security_artifacts.index_size_gzip_bytes,
            security_artifacts.largest_shard_bytes,
            security_artifacts.largest_shard_gzip_bytes,
            ranking_artifacts.index_size_bytes,
            ranking_artifacts.index_size_gzip_bytes,
            ranking_artifacts.largest_shard_bytes,
            ranking_artifacts.largest_shard_gzip_bytes,
            (output_dir / "featured.json").stat().st_size,
        ),
    }
    # Attach latest security scan summary if available
    if resolved_security_report_path.exists():
        try:
            with open(resolved_security_report_path, "r", encoding="utf-8") as f:
                security_report = json.load(f)
            stats["security_scan"] = {
                "total": security_report.get("total"),
                "passed": security_report.get("passed"),
                "failed": security_report.get("failed"),
            }
        except Exception:
            stats["security_scan"] = {
                "total": None,
                "passed": None,
                "failed": None,
            }
    with open(output_dir / "stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    logger.info("\nIndex build complete!")
    logger.info(f"  Indexed skills: {indexed_skill_count_scan_shape}")
    if archive_skill_md_count_raw is not None:
        logger.info(f"  Archive SKILL.md count (raw): {archive_skill_md_count_raw}")
    if archive_metadata_count_raw is not None:
        logger.info(f"  Archive metadata.json count (raw): {archive_metadata_count_raw}")
    if registry_skill_count_dedup is not None:
        logger.info(f"  Registry deduplicated count: {registry_skill_count_dedup}")
    logger.info(f"  Lite index count: {len(lite_skills)} / {len(all_lite_skills)}")
    logger.info(f"  Categories: {len(categories)}")

    return stats


def main():
    parser = argparse.ArgumentParser(description="Build search index for skill registry")
    parser.add_argument("--skills-dir", "-s", default="skills", help="Skills directory")
    parser.add_argument(
        "--registry", "-r", default="registry.json", help="Registry.json (fallback)"
    )
    parser.add_argument("--output", "-o", default="docs", help="Output directory")
    parser.add_argument(
        "--use-registry",
        action="store_true",
        help="Fallback to registry.json only when skills dir is unavailable",
    )
    parser.add_argument(
        "--allow-missing-security-evidence",
        action="store_true",
        help="Allow trust-sensitive outputs to mark security evidence unknown",
    )
    parser.add_argument(
        "--security-report",
        default=None,
        help=(
            "Path to scanner output used as security evidence. Defaults to "
            "<output>/security-report.json for local compatibility."
        ),
    )

    args = parser.parse_args()

    skills_dir = Path(args.skills_dir)
    registry_path = Path(args.registry)
    output_dir = Path(args.output)
    security_report_path = Path(args.security_report) if args.security_report else None

    archive_skill_md_count_raw: Optional[int] = None
    archive_metadata_count_raw: Optional[int] = None
    registry_skill_count_dedup: Optional[int] = None

    sources_dir = Path(__file__).parent.parent / "sources"

    # Canonical mode: recursively scan archive tree whenever available.
    if skills_dir.exists():
        logger.info(f"Scanning archive recursively from {skills_dir}")
        if args.use_registry:
            logger.info("Ignoring --use-registry because skills directory exists.")
        skills = scan_skills_v2(skills_dir)
        skills = merge_listed_skills(skills, load_listed_skills(sources_dir))
        source_name = "archived skills and upstream-only listings"
        archive_skill_md_count_raw = count_named_files(skills_dir, "SKILL.md")
        archive_metadata_count_raw = count_named_files(skills_dir, "metadata.json")
        registry_skill_count_dedup = load_registry_count(registry_path)
        if registry_skill_count_dedup is None:
            raise ValueError(f"registry total_count is required: {registry_path}")
    elif registry_path.exists():
        logger.info(f"Loading from registry: {registry_path}")
        skills = load_from_registry(registry_path)
        source_name = "registry entries"
        registry_skill_count_dedup = len(skills)
    else:
        logger.error("No skills source found!")
        exit(1)

    if not skills:
        logger.error("No skills found!")
        exit(1)

    # Load plugins
    plugins = load_plugins_with_fallback(sources_dir, registry_path)
    if plugins:
        logger.info(f"Loaded {len(plugins)} plugins")

    # Build plugins index first (so stats can read it)
    build_plugins_index(plugins, output_dir, updated_at=utc_now_isoformat())
    if plugins:
        logger.info(f"  plugins.json: {len(plugins)} plugins")

    build_search_index(
        skills,
        output_dir,
        source_name,
        archive_skill_md_count_raw=archive_skill_md_count_raw,
        archive_metadata_count_raw=archive_metadata_count_raw,
        registry_skill_count_dedup=registry_skill_count_dedup,
        require_security_evidence=not args.allow_missing_security_evidence,
        security_report_path=security_report_path,
    )


if __name__ == "__main__":
    main()
