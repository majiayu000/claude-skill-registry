#!/usr/bin/env python3
"""Generate crawlable skill guides from the full, content-deduplicated catalog."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shlex
import shutil
import tempfile
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator
from urllib.parse import quote

from official_sources import is_official_repo
from security_rules import SECURITY_CHECK_GROUPS

PUBLIC_SITE = "https://majiayu000.github.io/claude-skill-registry/"
REGISTRY_REPO_URL = "https://github.com/majiayu000/claude-skill-registry"
STATIC_PAGE_LIMIT = 5800
README_GUIDE_LIMIT = 40
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Keep dotted initialisms intact: a following capital can be a proper noun.
# Ambiguous sentence-final initialisms fall through to a later stop or ellipsis.
# Titles and legal citation markers also introduce following text.
_NONTERMINAL_ABBREVIATION_END = re.compile(
    r"\b(?:(?i:(?:[a-z]\.){2,})|(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|Rev|Proc|Treas|Reg)\.)$"
)
# Other abbreviations can end a sentence; keep that boundary before a capital letter.
_ABBREVIATION_END = re.compile(r"\b(?:vs|etc)\.$", re.IGNORECASE)
FEATURED_START = "<!-- static-featured:start -->"
FEATURED_END = "<!-- static-featured:end -->"
GENERATED_MARKER = ".generated-static-skill-pages"
REMOVAL_URL = "https://github.com/majiayu000/claude-skill-registry-core/issues/new?template=removal-request.yml"
SKILLS_CLI_URL = "https://github.com/vercel-labs/skills"
BADGE_URL = f"{PUBLIC_SITE}assets/listed-badge.svg"
# Global install targets documented by the skills CLI (agent flag, install path).
RUNTIME_TARGETS = (
    ("Claude Code", "claude-code", "~/.claude/skills/"),
    ("Codex", "codex", "~/.agents/skills/"),
    ("Cursor", "cursor", "~/.cursor/skills/"),
)
# Agent Skills well-known discovery index (agentskills.io, discovery schema 0.2.0).
DISCOVERY_SCHEMA = "https://schemas.agentskills.io/discovery/0.2.0/schema.json"
WELL_KNOWN_DIR = Path(".well-known") / "agent-skills"
HISTORY_ENTRY_LIMIT = 10
# Pin outcomes recorded by skill_content_history.py, worded for readers.
STATUS_LABELS = {
    "pinned": "Matches the author's file",
    "bundled_files": "Matches the author's file; the skill ships extra files",
    "invalid_frontmatter": "Matches the author's file; frontmatter is not installable",
    "repo_root": "Matches a repository-root SKILL.md",
    "upstream_changed": "Author's current file differs from this scanned version",
    "upstream_unavailable": "Source repository or branch is not reachable",
    "ambiguous": "Several upstream SKILL.md files match this content",
    "tree_truncated": "Upstream repository is too large to verify",
}


def group_skill_copies(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group exact Markdown-body copies; a shared description is not identity."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        name = str(record.get("name") or "").strip().casefold()
        fingerprint = record.get("content_fingerprint")
        identity = f"{name}|{fingerprint}" if fingerprint else f"{record.get('install')}|{record.get('branch', 'main')}"
        groups[identity].append(record)
    grouped = []
    for identity, copies in sorted(groups.items()):
        # An official publisher's copy is the primary source; otherwise choose a
        # documented, scanned copy. The fallback ranking does not establish
        # original authorship; every matching source remains attributed.
        representative = max(copies, key=lambda item: (
            is_official_repo(str(item.get("repo") or "")),
            item.get("security_status") == "passed",
            item.get("install_status") == "known_good",
            bool(item.get("license") and item.get("license") != "NOASSERTION"),
            int(item.get("quality_score", 0) or 0),
            int(item.get("stars", 0) or 0),
            str(item.get("install") or ""),
            str(item.get("branch") or "main"),
        ))
        record = dict(representative)
        record["copies"] = sorted(
            [{key: copy.get(key, "") for key in ("repo", "install", "path", "branch", "name", "archive_path")} for copy in copies],
            key=lambda item: (item["repo"], item["install"], item["branch"]),
        )
        record["repository_count"] = len({copy.get("repo") for copy in copies if copy.get("repo")})
        record["page_identity"] = identity
        record["page_slug"] = skill_page_slug(record)
        grouped.append(record)
    return grouped


def select_featured_skills(
    records: Iterable[dict[str, Any]], limit: int = STATIC_PAGE_LIMIT
) -> list[dict[str, Any]]:
    """Select first-wave guides with scan evidence and substantive descriptions."""
    eligible = [record for record in records if (
        record.get("security_status") == "passed"
        and record.get("install_status") == "known_good"
        and "/" in str(record.get("repo") or "")
        and record.get("name")
        and len(str(record.get("description") or "").strip()) >= 30
        and int(record.get("quality_score", 0) or 0) >= 70
    )]
    return sorted(eligible, key=lambda record: (
        -int(record.get("repository_count", 1) or 1),
        -int(record.get("quality_score", 0) or 0),
        -int(record.get("stars", 0) or 0),
        skill_page_slug(record),
    ))[:limit]


def attach_security_scans(
    records: list[dict[str, Any]], security_records_by_id: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Copy each guide's scan evidence summary from its representative decision."""
    for record in records:
        decision = security_records_by_id.get(record["id"], {}).get("security_decision")
        if not decision:
            continue
        record["security_scan"] = {
            "scanner_version": decision["scanner"]["version"],
            "ruleset_sha256": decision["scanner"]["ruleset_sha256"],
            "scanned_at": decision["provenance"]["scanned_at"],
            "content_sha256": decision["provenance"]["content_sha256"],
            **{key: decision[key] for key in ("checks", "finding_types") if key in decision},
        }
    return records


def _render_security_scan(record: dict[str, Any], slug: str) -> str:
    """Explain which scanner checks ran and what they flagged, from recorded evidence."""
    scan = record.get("security_scan")
    required = ("scanner_version", "ruleset_sha256", "scanned_at", "content_sha256", "checks", "finding_types")
    if not isinstance(scan, dict) or any(key not in scan for key in required):
        raise ValueError(f"Skill guide {slug} is missing security scan evidence")
    unknown = [check for check in scan["checks"] if check not in SECURITY_CHECK_GROUPS]
    if unknown:
        raise ValueError(f"Skill guide {slug} has unknown security checks: {unknown}")

    def esc(value: Any) -> str:
        return html.escape(str(value), quote=True)

    checks = "".join(f"<li>{esc(SECURITY_CHECK_GROUPS[check])}</li>" for check in scan["checks"])
    totals: dict[str, int] = defaultdict(int)
    details: dict[str, list[str]] = defaultdict(list)
    for finding, count in sorted(scan["finding_types"].items()):
        severity, _, issue_type = finding.partition(":")
        totals[severity] += int(count)
        details[severity].append(f"{issue_type.replace('_', ' ')} ({count})")
    findings = " ".join(
        f"{total} {severity}{'' if total == 1 else 's'}: {', '.join(details[severity])}."
        for severity, total in sorted(totals.items())
    ) or "Nothing was flagged."
    return f'''<section class="scan-details"><h2>What the registry checked</h2>
      <p>Scanned {esc(str(scan["scanned_at"])[:10])} by registry scanner {esc(scan["scanner_version"])} (ruleset <code>{esc(str(scan["ruleset_sha256"])[:12])}</code>, content <code>{esc(str(scan["content_sha256"])[:12])}</code>).</p>
      <ul>{checks}</ul>
      <p><strong>Findings:</strong> {esc(findings)}</p>
      <p class="note">Checks are pattern-based and cover the archived copy; they do not guarantee the skill is safe.</p></section>'''


def skill_page_slug(record: dict[str, Any]) -> str:
    """Build a readable slug that stays stable when a copy's rank changes."""
    base = re.sub(r"[^a-z0-9]+", "-", str(record.get("name") or "").casefold()).strip("-") or "skill"
    identity = str(record.get("page_identity") or record.get("id") or f"{record.get('install', '')}|{record.get('branch', 'main')}")
    suffix = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
    return f"{base[:90]}-{suffix}"


def _skill_directory(path: str) -> str:
    """The CLI takes a folder; catalog paths can be folders or SKILL.md files."""
    path = path.strip("/")
    parent, _, name = path.rpartition("/")
    return parent if name.casefold() == "skill.md" else path


def _source_url(record: dict[str, Any], *, directory: bool = False) -> str:
    repo = quote(str(record.get("repo") or ""), safe="/")
    branch = quote(str(record.get("branch") or "main"), safe="")
    path = quote(_skill_directory(str(record.get("path") or "")), safe="/")
    base = f"https://github.com/{repo}/{'tree' if directory else 'blob'}/{branch}"
    if directory:
        return f"{base}/{path}" if path else base
    return f"{base}/{path + '/' if path else ''}SKILL.md"


def _install_source(record: dict[str, Any]) -> str:
    repo = str(record.get("repo") or "")
    path = _skill_directory(str(record.get("path") or ""))
    # These delimiters cannot be represented as subpaths by the skills CLI.
    if not repo or repo.startswith("local/") or any(char in path for char in "#:"):
        return ""
    branch = quote(str(record.get("branch") or "main"), safe="")
    return f"{repo}{'/' + path if path else ''}#{branch}"


def _pinned_skill_url(pin: dict[str, Any]) -> str:
    return f"https://raw.githubusercontent.com/{quote(pin['repo'], safe='/')}/{pin['commit']}/{quote(pin['path'], safe='/')}"


def _current_install_pin(record, pin, archive_source):
    """Publish a cached pin only for the current archived bytes behind this guide.

    ``pinned`` pins back the verified discovery install; ``bundled_files`` pins
    only fix the source install command to the commit whose SKILL.md matched.
    """
    archive_path = record.get("archive_path")
    if (not pin or pin.get("status") not in ("pinned", "bundled_files") or not pin.get("commit")
            or archive_source is None or not archive_path):
        return None
    if pin.get("archive_path") != archive_path or pin.get("repo") != record.get("repo"):
        return None
    if pin["status"] == "bundled_files" and not _skill_directory(str(pin.get("path") or "")):
        return None  # A missing or repository-root path cannot identify a bundle directory.
    root = Path(archive_source).resolve()
    source = (root / archive_path).resolve()
    if not source.is_relative_to(root) or not source.is_file():
        return None
    digest = "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
    return pin if pin.get("digest") == digest else None


def _discovery_index(pin: dict[str, Any]) -> dict[str, Any]:
    """One-skill index pointing at the author's file at the commit that matched the scan."""
    return {"$schema": DISCOVERY_SCHEMA, "skills": [{
        "name": pin["name"], "type": "skill-md", "description": pin["description"],
        "url": _pinned_skill_url(pin), "digest": pin["digest"],
    }]}


BRAND_MARK = ('<svg class="brand-mark" viewBox="0 0 24 24" aria-hidden="true">'
              '<path d="M4 5h7l2.2 2.6H20V19H4z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
              '<path d="M4 12h16" stroke="currentColor" stroke-width="1.8"/></svg>')
FONTS_LINK = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
              '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700'
              '&amp;family=JetBrains+Mono:wght@400;500&amp;display=swap">')
# Signal vocabularies from build_search_index.py, grouped for the stamp colours.
STAMP_CLASSES = {
    "passed": "stamp-ok", "known_good": "stamp-ok", "pinned": "stamp-ok",
    "warning": "stamp-warn", "risky": "stamp-warn", "upstream_changed": "stamp-warn",
    "failed": "stamp-bad", "broken": "stamp-bad", "blocked": "stamp-bad",
}


def _site_header(primary_label: str, primary_href: str) -> str:
    return (f'<header class="site-header"><a class="brand" href="{PUBLIC_SITE}">{BRAND_MARK}'
            '<span class="brand-text"><span class="brand-eyebrow">Claude Code</span><span class="brand-name">Skills Registry</span></span></a>'
            f'<nav class="header-links"><a href="{primary_href}">{primary_label}</a><a href="{PUBLIC_SITE}choose-a-skill.html">How to choose</a>'
            f'<a class="star" href="{REGISTRY_REPO_URL}">Star on GitHub</a></nav></header>')


def _site_footer(extra: str = "") -> str:
    return (f'<footer class="site-footer"><a href="{PUBLIC_SITE}">Claude Skills Registry</a> · '
            f'<a href="{PUBLIC_SITE}skills/">All guides</a> · <a href="{REGISTRY_REPO_URL}">Star on GitHub</a>{extra}</footer>')


def _stamp(value: Any) -> str:
    status = str(value or "unknown")
    label = html.escape(status.replace("_", " "), quote=True)
    return f'<span class="stamp {STAMP_CLASSES.get(status, "")}">{label}</span>'


def _render_content_history(entries: list[dict[str, Any]] | None) -> str:
    """Periods in which the scanned files and their upstream match stayed the same, newest first."""
    if not entries:
        return ""

    def esc(value: Any) -> str:
        return html.escape(str(value), quote=True)

    items = []
    for entry in reversed(entries[-HISTORY_ENTRY_LIMIT:]):
        status = entry.get("status", "")
        label = esc(STATUS_LABELS.get(status, status.replace("_", " ")))
        if status == "pinned" and entry.get("repo") and entry.get("commit") and entry.get("path"):
            url = _pinned_skill_url(entry)
            label += f' at commit <a href="{esc(url)}">{esc(entry["commit"][:12])}</a>'
        period = esc(entry["first_seen"][:10]) + ("" if entry["last_seen"][:10] == entry["first_seen"][:10] else " → " + esc(entry["last_seen"][:10]))
        count = len(entry.get("files") or {})
        files = f' · {count} file{"s" if count != 1 else ""}' if count else ""
        items.append(f'<li><span class="period">{period}</span> {label}<span class="digest">{esc(str(entry.get("digest", ""))[:19])}{files}</span></li>')
    latest = entries[-1]
    notice = ""
    if latest.get("status") == "upstream_changed":
        notice = (f'<p class="notice">The author\'s current SKILL.md no longer matches the version the registry scanned '
                  f'(change detected {esc(latest["first_seen"][:10])}). Review the source before installing its latest version.</p>')
    return (f'<section><h2>Content history</h2>{notice}<ol class="history">{"".join(items)}</ol>'
            '<p class="note">Each entry is a period in which the archived files (SHA-256 per file) and their match against the '
            'author\'s repository stayed the same. Upstream checks run at most weekly, so detection can lag.</p></section>')


def _plain(value: Any) -> str:
    return " ".join(str(value or "").split())


def _category_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").casefold()).strip("-")
    return slug or "other"


def _category_page_url(slug: str) -> str:
    return f"{PUBLIC_SITE}skills/category/{slug}/"


def _meta_description(record: dict[str, Any]) -> str:
    """Install-oriented snippet that stays unique without cutting a sentence in half."""
    name = _plain(record.get("name")) or "this skill"
    body = _plain(record.get("description"))
    tail = f" Install {name} for Claude Code."
    if len(tail) > 90:
        tail = " Install this Claude Code skill."
    room = 160 - len(tail)
    if len(body) > room:
        first_sentence = None
        for ending in re.finditer(r"[.!?](?=\s|$)|[。！？]", body):
            if ending.end() > room:
                break
            if ending.group() == ".":
                prefix = body[: ending.end()]
                # _plain normalizes the separating whitespace to one space.
                next_letter = body[ending.end() + 1 : ending.end() + 2]
                if _NONTERMINAL_ABBREVIATION_END.search(prefix) or (
                    _ABBREVIATION_END.search(prefix) and not next_letter.isupper()
                ):
                    continue
            first_sentence = ending
            break
        if first_sentence:
            body = body[: first_sentence.end()]
        else:
            candidate = body[: room - 1]
            trimmed = candidate.rsplit(" ", 1)[0].rstrip(" ,;:-")
            body = f"{trimmed or candidate.rstrip()}…"
    return (f"{body}{tail}" if body else tail.strip())[:160]


def _iso_day(value: Any) -> str | None:
    day = str(value or "")[:10]
    if not _DAY.fullmatch(day):
        return None
    try:
        date.fromisoformat(day)
    except ValueError:
        return None
    return day


def _page_lastmod(record: dict[str, Any], history: list[dict[str, Any]] | None) -> str | None:
    """Latest calendar day from content history, otherwise the registry scan day."""
    days = [day for entry in history or [] for day in (_iso_day(entry.get("last_seen")), _iso_day(entry.get("first_seen"))) if day]
    scanned = _iso_day((record.get("security_scan") or {}).get("scanned_at") if isinstance(record.get("security_scan"), dict) else None)
    if scanned:
        days.append(scanned)
    return max(days) if days else None


def _json_script(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return f'<script type="application/ld+json">{encoded}</script>'


def _guide_structured_data(record: dict[str, Any], slug: str, canonical: str, category_name: str, category_url: str, source_url: str) -> dict[str, Any]:
    code: dict[str, Any] = {
        "@type": "SoftwareSourceCode",
        "name": str(record.get("name") or slug),
        "description": _plain(record.get("description")) or f"{record.get('name') or slug} skill",
        "url": canonical,
        "codeRepository": source_url,
        "runtimePlatform": "Claude Code",
        "isPartOf": {"@type": "WebSite", "name": "Claude Skills Registry", "url": PUBLIC_SITE},
    }
    license_name = record.get("license")
    if license_name and license_name != "NOASSERTION":
        code["license"] = str(license_name)
    author = _plain(record.get("author"))
    if author:
        code["author"] = {"@type": "Person", "name": author}
    crumbs = [
        ("Claude Skills Registry", PUBLIC_SITE),
        ("Skill guides", f"{PUBLIC_SITE}skills/"),
        (category_name, category_url),
        (str(record.get("name") or slug), canonical),
    ]
    return {"@context": "https://schema.org", "@graph": [code, {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": index, "name": name, "item": url}
            for index, (name, url) in enumerate(crumbs, start=1)
        ],
    }]}


def _md_text(value: Any) -> str:
    return _plain(value).replace("[", "(").replace("]", ")")


def _matching_archive_records(directory_name: str, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    slug = _category_slug(directory_name)
    prefix = f"{directory_name.strip('/')}/"
    matched = []
    for record in records:
        category = str(record.get("category") or "")
        archive_path = str(record.get("archive_path") or "").replace("\\", "/").lstrip("/")
        if category == directory_name or _category_slug(category) == slug or archive_path.startswith(prefix):
            matched.append(record)
    return matched


def _render_archive_readme(directory_name: str, records: list[dict[str, Any]], category_slugs: set[str]) -> str:
    """Point GitHub archive visitors at the Pages guides for this category."""
    slug = _category_slug(directory_name)
    label = _md_text(directory_name)
    lines = [
        f"# {label}",
        "",
        "These files are archived snapshots. Install from the Claude Skills Registry, which publishes source-linked guides and scan signals.",
        "",
        f"- **[Search and install skills]({PUBLIC_SITE})**",
    ]
    if slug in category_slugs:
        lines.append(f"- **[{label} skill guides]({_category_page_url(slug)})**")
    else:
        lines.append(f"- **[Browse skill guides]({PUBLIC_SITE}skills/)**")
    lines.append(f"- **[Star the registry on GitHub]({REGISTRY_REPO_URL})**")
    lines.append("")
    shown = records[:README_GUIDE_LIMIT]
    if shown:
        lines.append("## Guides for skills in this folder")
        lines.append("")
        for record in shown:
            lines.append(f"- [{_md_text(record.get('name') or 'skill')}]({PUBLIC_SITE}skills/{skill_page_slug(record)}/)")
        remaining = records[README_GUIDE_LIMIT:]
        if remaining:
            # An archive path can match even when a guide's category has changed.
            on_hub = slug in category_slugs and all(
                _category_slug(str(item.get("category") or "other")) == slug for item in remaining
            )
            target = f"[category page]({_category_page_url(slug)})" if on_hub else f"[guide index]({PUBLIC_SITE}skills/)"
            more = "1 more guide is" if len(remaining) == 1 else f"{len(remaining)} more guides are"
            lines.extend(["", f"{more} listed on the {target}."])
        lines.append("")
    lines.append("Archived files retain their original ownership and license terms. " f"[Request removal]({REMOVAL_URL}).")
    lines.append("")
    return "\n".join(lines)


def _render_category_page(category: str, slug: str, items: list[dict[str, Any]]) -> str:
    label = html.escape(category, quote=True)
    canonical = _category_page_url(slug)
    description = f"Install {category} skills for Claude Code. Browse source-linked guides, scan signals, and installation commands."
    meta = html.escape(description[:160], quote=True)
    structured = _json_script({"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "name": f"{category} skills", "description": description[:160], "url": canonical,
         "isPartOf": {"@type": "WebSite", "name": "Claude Skills Registry", "url": PUBLIC_SITE}},
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Claude Skills Registry", "item": PUBLIC_SITE},
            {"@type": "ListItem", "position": 2, "name": "Skill guides", "item": f"{PUBLIC_SITE}skills/"},
            {"@type": "ListItem", "position": 3, "name": category, "item": canonical},
        ]},
    ]})

    def card(item: dict[str, Any]) -> str:
        name = html.escape(str(item["name"]), quote=True)
        summary = html.escape(str(item.get("description") or "")[:180], quote=True)
        stars = int(item.get("stars") or 0)
        grade = html.escape(str(item.get("quality_grade") or ""), quote=True)
        meta_parts = [f"★ {stars:,}"] if stars else []
        if grade:
            meta_parts.append(f"quality {grade}")
        meta_html = f'<span class="meta">{" · ".join(meta_parts)}</span>' if meta_parts else ""
        return f'<a class="guide-card" href="../../{skill_page_slug(item)}/"><strong>{name}</strong><span>{summary}</span>{meta_html}</a>'

    cards = "".join(card(item) for item in items)
    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{label} skills — Claude Skills Registry</title>
  <meta name="description" content="{meta}">
  <link rel="canonical" href="{canonical}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{label} skills — Claude Skills Registry">
  <meta property="og:description" content="{meta}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{PUBLIC_SITE}assets/registry-social-preview.png">
  <meta property="og:image:alt" content="Claude Skills Registry — source-linked skill guides">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{label} skills — Claude Skills Registry">
  <meta name="twitter:description" content="{meta}">
  <meta name="twitter:image" content="{PUBLIC_SITE}assets/registry-social-preview.png">
  <meta name="twitter:image:alt" content="Claude Skills Registry — source-linked skill guides">
  {structured}
  {FONTS_LINK}
  <link rel="stylesheet" href="../../../css/skill-detail.css">
  <script defer src="../../../js/analytics.js"></script>
</head>
<body>
{_site_header("All guides", f"{PUBLIC_SITE}skills/")}
<main>
  <nav class="crumbs" aria-label="Breadcrumb"><a href="{PUBLIC_SITE}">Registry</a> / <a href="{PUBLIC_SITE}skills/">Guides</a> / <span aria-current="page">{label}</span></nav>
  <p class="kicker">Category · {len(items):,} guide{"" if len(items) == 1 else "s"}</p>
  <h1>{label} skills</h1>
  <p class="intro">{meta}</p>
  <div class="guide-grid">{cards}</div>
</main>
{_site_footer()}
</body>
</html>
'''


def _render_detail_page(record: dict[str, Any], slug: str, related: list[dict[str, Any]], pin: dict[str, Any] | None = None,
                        history: list[dict[str, Any]] | None = None) -> str:
    def esc(value: Any) -> str:
        return html.escape(str(value), quote=True)

    name = esc(record["name"])
    description = esc(record.get("description") or "No description provided.")
    canonical = f"{PUBLIC_SITE}skills/{slug}/"
    category_name = str(record.get("category") or "other")
    category_slug = _category_slug(category_name)
    category_url = _category_page_url(category_slug)
    meta_description = esc(_meta_description(record))
    verified = pin if pin and pin.get("status") == "pinned" else None
    install_heading = "Verified install" if verified else "Install"
    cta_attr = ' class="cta"' if verified else ""
    repo = esc(record.get("repo") or "")
    tags = "".join(f'<span class="tag">{esc(tag)}</span>' for tag in record.get("tags", []))
    copies = record.get("copies", [record])
    copy_links = "".join(f'<li><a href="{esc(_source_url(copy))}">{esc(copy.get("install") or copy.get("repo"))}</a> ({esc(copy.get("branch") or "main")})</li>' for copy in copies)
    similar = "".join(f'<a class="related" href="../{skill_page_slug(item)}/"><strong>{esc(item["name"])}</strong><span>{esc(str(item.get("description") or "")[:160])}</span></a>' for item in related)
    license_name = record.get("license") or "Not declared in registry metadata"
    if license_name == "NOASSERTION":
        license_name = "Not declared in registry metadata"
    license_notice = "Check the original repository for permission and license terms before reuse. Registry metadata does not grant a license."
    scan_details = _render_security_scan(record, slug)
    source_record = record
    # The resolver can find a matching file after a move. A cached pin from a
    # different branch still verifies the download, but not a path on this branch.
    if verified and verified.get("branch") == (record.get("branch") or "main"):
        source_record = {**record, "path": verified["path"]}
    source_commit = None
    if pin and pin["status"] == "bundled_files":
        # The resolver can match the archived bytes after the skill moved upstream.
        source_commit = pin["commit"]
        source_record = {**pin, "branch": source_commit}
    source_url = _source_url(source_record)
    structured = _json_script(_guide_structured_data(record, slug, canonical, category_name, category_url, source_url))
    install_source = _install_source(source_record)
    source = shlex.quote(install_source)
    command = f"npx skills add {source}"
    runtime_commands = "\n".join(
        f"# {label} → {path}\nnpx skills add {source} -g -a {agent}" for label, agent, path in RUNTIME_TARGETS
    )
    install_details = (
        f'<p>Install with the <a href="{SKILLS_CLI_URL}">skills CLI</a>. It asks which coding agents to install into:</p>'
        + (f'<p>The command is pinned to {esc(record.get("repo") or "")} at commit {esc(source_commit[:12])}, where SKILL.md matches '
           'the version the registry scanned; the skill\'s bundled files come from the same commit.</p>' if source_commit else '')
        + f'<pre class="cmd"><code>{esc(command)}</code></pre><p>Or install globally for one agent:</p><pre class="cmd multi"><code>{esc(runtime_commands)}</code></pre>'
        if install_source else
        '<p>Open the source above and copy the folder containing SKILL.md into your agent’s skills directory.</p>'
    )
    badge_markdown = f"[![Listed on Claude Skills Registry]({BADGE_URL})]({PUBLIC_SITE})"
    if verified:
        install_details = (
            f'<p>Verified install: the <a href="{SKILLS_CLI_URL}">skills CLI</a> reads this guide\'s discovery index and installs SKILL.md '
            f'from <a href="{esc(_pinned_skill_url(pin))}">{esc(pin["repo"])} at commit {esc(pin["commit"][:12])}</a>, '
            f'checking its SHA-256 against the version the registry scanned:</p><pre class="cmd"><code>{esc("npx skills add " + canonical)}</code></pre>'
            '<p>Or install the latest version from source:</p>' + install_details
        )
    quality_score = int(record.get("quality_score") or 0)
    trust_score = int(record.get("trust_score") or 0)
    repository_total = int(record.get("repository_count") or 1)
    repository_count = esc(repository_total)
    repository_word = "repository" if repository_total == 1 else "repositories"
    stars = int(record.get("stars") or 0)
    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{name} — Claude Skills Registry</title>
  <meta name="description" content="{meta_description}">
  <link rel="canonical" href="{canonical}">
  <meta property="og:type" content="article">
  <meta property="og:title" content="{name} — Claude Skills Registry">
  <meta property="og:description" content="{meta_description}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{PUBLIC_SITE}assets/registry-social-preview.png">
  <meta property="og:image:alt" content="Claude Skills Registry — source-linked skill guides">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{name} — Claude Skills Registry">
  <meta name="twitter:description" content="{meta_description}">
  <meta name="twitter:image" content="{PUBLIC_SITE}assets/registry-social-preview.png">
  <meta name="twitter:image:alt" content="Claude Skills Registry — source-linked skill guides">
  {structured}
  {FONTS_LINK}
  <link rel="stylesheet" href="../../css/skill-detail.css">
  <script defer src="../../js/analytics.js"></script>
</head>
<body>
{_site_header("Explore skills", PUBLIC_SITE)}
<main>
  <nav class="crumbs" aria-label="Breadcrumb"><a href="{PUBLIC_SITE}">Registry</a> / <a href="{PUBLIC_SITE}skills/">Guides</a> / <a href="../category/{category_slug}/">{esc(category_name)}</a> / <span aria-current="page">{name}</span></nav>
  <section class="page-hero">
    <p class="kicker">{esc(category_name)} · Found in {repository_count} {repository_word}</p>
    <h1>{name}</h1><p class="intro">{description}</p>
    <div class="tags">{tags}</div>
    <div class="hero-actions"><a class="button primary" href="#install">{install_heading}</a><a class="source" href="{esc(source_url)}">View source: {repo} ↗</a></div>
  </section>
  <div class="layout">
    <article>
      <section{cta_attr} id="install"><h2>{install_heading}</h2>{install_details}
      <p class="note">Manual install locations: Claude Code ~/.claude/skills/, Codex ~/.agents/skills/, Cursor ~/.cursor/skills/. Source-path status is inferred from metadata; it does not verify a live download. Scan and quality scores describe registry checks and are not a guarantee of safety.</p></section>
      {scan_details}
      {_render_content_history(history)}
      <section><h2>Attribution and permissions</h2><p>{esc(license_notice)}</p><p>This guide links to the author’s instructions and includes metadata only.</p>
      <a href="{REMOVAL_URL}">Request removal or correct attribution</a></section>
      <section><h2>For the skill author</h2><p>Add this badge to your README to link readers to the registry home:</p>
      <p><img src="{BADGE_URL}" alt="Listed on Claude Skills Registry" width="140" height="20"></p>
      <pre><code>{esc(badge_markdown)}</code></pre></section>
      <section><h2>Copies with matching content</h2><p>Exact Markdown body copies across {repository_count} {repository_word}. This count does not identify the original author.</p><ul class="copies">{copy_links}</ul></section>
      <section><h2>More in <a href="../category/{category_slug}/">{esc(category_name)}</a></h2><div class="related-grid">{similar}</div></section>
    </article>
    <aside>
      <h2>Signals</h2>
      <dl><dt>Quality score</dt><dd><strong class="grade">{esc(record.get('quality_grade', 'unknown'))}</strong><span class="meter"><i style="width:{max(0, min(100, quality_score))}%"></i></span>{esc(quality_score)}/100</dd>
      <dt>Registry scan</dt><dd>{_stamp(record.get('security_status'))}</dd>
      <dt>Source path</dt><dd>{_stamp(record.get('install_status'))}</dd>
      <dt>Trust score</dt><dd><span class="meter"><i style="width:{max(0, min(100, trust_score))}%"></i></span>{esc(trust_score)}/100</dd></dl>
      <h2>Metadata</h2>
      <dl><dt>Category</dt><dd><a href="../category/{category_slug}/">{esc(category_name)}</a></dd>
      <dt>Repository stars</dt><dd>{stars:,}</dd>
      <dt>Author</dt><dd>{esc(record.get('author') or 'See original repository')}</dd>
      <dt>License</dt><dd>{esc(license_name)}</dd></dl>
    </aside>
  </div>
</main>
{_site_footer(f' · <a href="{REMOVAL_URL}">Removal requests</a>')}
</body>
</html>
'''


def _render_homepage_links(records: list[dict[str, Any]]) -> str:
    items = "\n".join(f'      <li><a href="skills/{skill_page_slug(record)}/">{html.escape(str(record["name"]))}</a></li>' for record in records[:20])
    return f'''{FEATURED_START}
<section class="featured-static" aria-labelledby="featured-static-heading">
  <h2 id="featured-static-heading">Skill guides</h2>
  <p>{len(records):,} content-deduplicated guides with source links, quality signals, and installation instructions. <a href="skills/">Browse all guides</a>.</p>
  <ul>
{items}
  </ul>
</section>
{FEATURED_END}'''


def _update_homepage(output_dir: Path, records: list[dict[str, Any]], stage: Callable[[Path], Path]) -> None:
    homepage_path = output_dir / "index.html"
    _check_output(homepage_path, directory=False)
    if not homepage_path.exists():
        return
    homepage = homepage_path.read_text(encoding="utf-8")
    start, end = homepage.find(FEATURED_START), homepage.find(FEATURED_END)
    if start < 0 or end < 0 or end < start:
        raise ValueError("docs/index.html is missing a valid static featured block")
    stage(homepage_path).write_text(homepage[:start] + _render_homepage_links(records) + homepage[end + len(FEATURED_END):], encoding="utf-8")


def _write_sitemap(output_dir: Path, entries: list[tuple[str, str | None]], stage: Callable[[Path], Path]) -> None:
    if (output_dir / "guides" / "code-review.html").is_file():
        entries.append((f"{PUBLIC_SITE}guides/code-review.html", None))
    entries.extend((f"{PUBLIC_SITE}{path.parent.relative_to(output_dir).as_posix()}/", None)
                   for path in sorted((output_dir / "reports").glob("*/index.html")))
    rows = []
    for url, lastmod in entries:
        extra = f"<lastmod>{lastmod}</lastmod>" if lastmod else ""
        rows.append(f"  <url><loc>{html.escape(url)}</loc>{extra}</url>")
    stage(output_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(rows) + "\n</urlset>\n",
        encoding="utf-8",
    )


def _check_output(target: Path, *, directory: bool) -> None:
    if target.is_symlink():
        raise ValueError(f"Refusing to replace symbolic link: {target}")
    if not target.exists():
        return
    if directory:
        marker = target / GENERATED_MARKER
        if not target.is_dir() or (any(target.iterdir()) and (marker.is_symlink() or not marker.is_file())):
            raise ValueError(f"Refusing to replace {target}: directory is not marked as generated")
    elif not target.is_file():
        raise ValueError(f"Expected a regular file: {target}")
    elif not os.access(target, os.W_OK):
        raise PermissionError(f"Cannot update read-only output: {target}")


def _restore_output(backup: Path, target: Path) -> None:
    try:
        backup.replace(target)
    except OSError as exc:
        raise RuntimeError(f"Could not restore {target}; previous output retained at {backup}") from exc


@contextmanager
def _staged_outputs() -> Iterator[Callable[[Path], Path]]:
    """Finish rendering before replacing any output. Assumes a single writer."""
    pending: dict[Path, Path] = {}
    committed = False

    def stage(target: Path) -> Path:
        # Each rename must stay on one filesystem, including optional archive READMEs.
        folder = Path(tempfile.mkdtemp(prefix=".skill-pages-", dir=target.parent))
        pending[target] = folder / target.name
        return pending[target]

    try:
        yield stage
        seen_files: set[tuple[int, int]] = set()
        for target, candidate in pending.items():
            _check_output(target, directory=candidate.is_dir())
            if target.is_file():
                info = target.stat()
                key = (info.st_dev, info.st_ino)
                if key in seen_files:
                    raise ValueError(f"Multiple outputs alias the same file: {target}")
                seen_files.add(key)
                shutil.copymode(target, candidate)

        # A directory and several individual files cannot be swapped atomically
        # as a group. Reverse every completed move if a later one fails.
        with ExitStack() as rollback:
            for target, candidate in pending.items():
                if target.exists():
                    backup = candidate.with_name("previous")
                    target.replace(backup)
                    rollback.callback(_restore_output, backup, target)
                candidate.replace(target)
                rollback.callback(target.replace, candidate)
            rollback.pop_all()
            committed = True
    finally:
        for candidate in pending.values():
            # Never delete the last good copy if restoring it also failed.
            if committed or not candidate.with_name("previous").exists():
                shutil.rmtree(candidate.parent)


def build_static_skill_pages(
    catalog_records: Iterable[dict[str, Any]],
    output_dir: Path,
    archive_dir: Path | None = None,
    install_pins: dict[str, dict[str, Any]] | None = None,
    archive_source: Path | None = None,
    content_history: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Stage and publish guides and navigation; archive outputs must be outside the docs tree."""
    output_dir = Path(output_dir)
    docs = output_dir.resolve()
    if archive_dir is not None:
        archive = Path(archive_dir).resolve()
        if docs.is_relative_to(archive) or archive.is_relative_to(docs):
            raise ValueError("Archive and docs outputs must not overlap")
    if archive_source is not None:
        source = Path(archive_source).resolve()
        if source.is_relative_to(docs / "skills") or docs.is_relative_to(source):
            raise ValueError("Archive source must not overlap generated pages")
    output_dir.mkdir(parents=True, exist_ok=True)
    records = select_featured_skills(catalog_records)
    slugs = [skill_page_slug(record) for record in records]
    if len(slugs) != len(set(slugs)):
        raise ValueError("Duplicate generated skill page slug")
    _check_output(output_dir / "skills", directory=True)
    with _staged_outputs() as stage:
        return _write_pages(
            records, slugs, output_dir, archive_dir, install_pins, archive_source, content_history, stage
        )


def _write_pages(
    records: list[dict[str, Any]],
    slugs: list[str],
    output_dir: Path,
    archive_dir: Path | None,
    install_pins: dict[str, dict[str, Any]] | None,
    archive_source: Path | None,
    content_history: dict[str, list[dict[str, Any]]] | None,
    stage: Callable[[Path], Path],
) -> dict[str, Any]:
    generated_root = stage(output_dir / "skills")
    generated_root.mkdir()
    (generated_root / GENERATED_MARKER).write_text("generated\n", encoding="utf-8")
    categories: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        categories[str(record.get("category") or "other")].append(record)
    pinned_count = history_count = 0
    lastmods: dict[str, str | None] = {}
    for record, slug in zip(records, slugs, strict=True):
        detail_dir = generated_root / slug
        detail_dir.mkdir()
        related = [item for item in categories[str(record.get("category") or "other")] if item is not record][:4]
        pin = (install_pins or {}).get(str(record.get("id") or ""))
        pin = _current_install_pin(record, pin, archive_source)
        history = (content_history or {}).get(str(record.get("id") or ""))
        history_count += bool(history)
        lastmods[slug] = _page_lastmod(record, history if isinstance(history, list) else None)
        (detail_dir / "index.html").write_text(_render_detail_page(record, slug, related, pin, history if isinstance(history, list) else None), encoding="utf-8")
        if pin and pin.get("status") == "pinned":
            index_path = detail_dir / WELL_KNOWN_DIR / "index.json"
            index_path.parent.mkdir(parents=True)
            index_path.write_text(json.dumps(_discovery_index(pin), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            pinned_count += 1
    hub_items: dict[str, list[dict[str, Any]]] = defaultdict(list)
    hub_labels: dict[str, str] = {}
    for category, items in categories.items():
        hub_slug = _category_slug(category)
        hub_items[hub_slug].extend(items)
        hub_labels.setdefault(hub_slug, category)
    category_root = generated_root / "category"
    category_lastmod: dict[str, str | None] = {}
    for hub_slug, items in sorted(hub_items.items()):
        page_dir = category_root / hub_slug
        page_dir.mkdir(parents=True)
        (page_dir / "index.html").write_text(_render_category_page(hub_labels[hub_slug], hub_slug, items), encoding="utf-8")
        dates = [day for item in items if (day := lastmods.get(skill_page_slug(item)))]
        category_lastmod[hub_slug] = max(dates) if dates else None
    browse_structured = _json_script({"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "name": "Skill guides", "url": f"{PUBLIC_SITE}skills/",
         "isPartOf": {"@type": "WebSite", "name": "Claude Skills Registry", "url": PUBLIC_SITE}},
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Claude Skills Registry", "item": PUBLIC_SITE},
            {"@type": "ListItem", "position": 2, "name": "Skill guides", "item": f"{PUBLIC_SITE}skills/"},
        ]},
    ]})
    category_nav = "".join(
        f'<a href="category/{hub_slug}/">{html.escape(hub_labels[hub_slug])}</a>' for hub_slug in sorted(hub_items)
    )
    total = sum(len(items) for items in categories.values())
    browse = f'''<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Skill guides — Claude Skills Registry</title>
<meta name="description" content="Browse skill guides by category with source links, installation commands, and registry quality and scan signals.">
<link rel="canonical" href="{PUBLIC_SITE}skills/">
<meta property="og:type" content="website">
<meta property="og:title" content="Skill guides — Claude Skills Registry">
<meta property="og:description" content="Browse source-linked skill guides and installation instructions by category.">
<meta property="og:url" content="{PUBLIC_SITE}skills/">
<meta property="og:image" content="{PUBLIC_SITE}assets/registry-social-preview.png">
<meta property="og:image:alt" content="Claude Skills Registry — source-linked skill guides">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="Skill guides — Claude Skills Registry">
<meta name="twitter:description" content="Browse source-linked skill guides and installation instructions by category.">
<meta name="twitter:image" content="{PUBLIC_SITE}assets/registry-social-preview.png">
<meta name="twitter:image:alt" content="Claude Skills Registry — source-linked skill guides">
{browse_structured}
{FONTS_LINK}
<link rel="stylesheet" href="../css/skill-detail.css"><script defer src="../js/analytics.js"></script></head><body>
{_site_header("Search", PUBLIC_SITE)}
<main><nav class="crumbs" aria-label="Breadcrumb"><a href="{PUBLIC_SITE}">Registry</a> / <span aria-current="page">Guides</span></nav>
<p class="kicker">{total:,} guides · {len(categories)} categories</p>
<h1>Browse skill guides</h1>
<p class="intro">Every guide links to the author’s source and records what the registry scan checked. Pick a category, or <a href="{PUBLIC_SITE}">search the full catalog</a>.</p>
<nav class="category-nav" aria-label="Categories">{category_nav}</nav>'''
    for category, items in sorted(categories.items()):
        hub_slug = _category_slug(category)
        browse += (f'<section class="browse-section" id="{html.escape(category, quote=True)}"><h2><a href="category/{hub_slug}/">{html.escape(category)}</a>'
                   f'<small>{len(items):,}</small></h2><ul class="guide-index">')
        browse += ''.join(f'<li><a href="{skill_page_slug(item)}/">{html.escape(str(item["name"]))}</a></li>' for item in items) + '</ul></section>'
    (generated_root / "index.html").write_text(browse + '</main>' + _site_footer() + '</body></html>', encoding="utf-8")
    if archive_dir is not None:
        for directory in sorted(Path(archive_dir).iterdir()):
            if directory.is_dir() and not directory.name.startswith('.'):
                if directory.is_symlink():
                    raise ValueError(f"Refusing to write through an archive directory link: {directory}")
                matched = _matching_archive_records(directory.name, records)
                stage(directory / "README.md").write_text(
                    _render_archive_readme(directory.name, matched, set(hub_items)), encoding="utf-8"
                )
    _update_homepage(output_dir, records, stage)
    sitemap_entries: list[tuple[str, str | None]] = [
        (PUBLIC_SITE, None),
        (f"{PUBLIC_SITE}choose-a-skill.html", None),
        (f"{PUBLIC_SITE}skills/", None),
        *[( _category_page_url(hub_slug), category_lastmod[hub_slug]) for hub_slug in sorted(hub_items)],
        *[(f"{PUBLIC_SITE}skills/{slug}/", lastmods.get(slug)) for slug in slugs],
    ]
    _write_sitemap(output_dir, sitemap_entries, stage)
    return {"generated_count": len(records), "slugs": slugs, "pinned_count": pinned_count, "history_count": history_count}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--install-pins", type=Path, help="install-pins.json from resolve_install_pins.py")
    parser.add_argument("--archive-source", type=Path, help="Read-only current archive used to verify install pins")
    parser.add_argument("--content-history", type=Path, help="skill-content-history.json from skill_content_history.py")
    args = parser.parse_args()
    payload = json.loads(args.catalog.read_text(encoding="utf-8"))
    records = payload.get("skills") if isinstance(payload, dict) else None
    if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
        raise ValueError(f"Catalog artifact has no valid skills list: {args.catalog}")
    pins = None
    if args.install_pins is not None:
        pins = json.loads(args.install_pins.read_text(encoding="utf-8")).get("pins")
        if not isinstance(pins, dict):
            raise ValueError(f"Install pin artifact has no valid pins map: {args.install_pins}")
    history = None
    if args.content_history is not None:
        payload = json.loads(args.content_history.read_text(encoding="utf-8"))
        history = payload.get("skills") if payload.get("schema_version") == 1 else None
        if not isinstance(history, dict):
            raise ValueError(f"Content history artifact is not a schema_version 1 skills map: {args.content_history}")
    summary = build_static_skill_pages(records, args.output, args.archive, pins, args.archive_source, history)
    print(f"Generated {summary['generated_count']} static skill pages ({summary['pinned_count']} with verified install, "
          f"{summary['history_count']} with content history)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
