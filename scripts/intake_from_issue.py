#!/usr/bin/env python3
"""Turn an "Add Skill" intake issue into rows appended to sources/community.json.

Reads the issue form, pins every row to the repository's current default-branch
commit, and writes a PR body to --body-out. The issue text is untrusted data:
it is only parsed here, never passed to a shell.

Usage: intake_from_issue.py --repo owner/name --issue 123 --body-out pr.md
Needs GITHUB_TOKEN (or GH_TOKEN) for the GitHub REST API.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from listed_skills import source_identity  # noqa: E402
from utils import classify_license, is_unresolved_license, normalize_repo  # noqa: E402

COMMUNITY = Path(__file__).resolve().parent.parent / "sources" / "community.json"
MAX_DESCRIPTION = 500
API = "https://api.github.com"


def api(path: str) -> dict | list:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN", "")
    request = urllib.request.Request(f"{API}{path}", headers={
        "Accept": "application/vnd.github+json",
        **({"Authorization": f"Bearer {token}"} if token else {}),
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def parse_form(body: str) -> dict[str, str]:
    """Split an issue-form body into {heading: value}; "_No response_" is empty."""
    fields: dict[str, str] = {}
    for block in re.split(r"^### ", body or "", flags=re.M)[1:]:
        heading, _, value = block.partition("\n")
        value = value.strip()
        fields[heading.strip().lower()] = "" if value == "_No response_" else value
    return fields


def one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", one_line(text), maxsplit=1)[0]


def clip(text: str, limit: int = MAX_DESCRIPTION) -> str:
    text = one_line(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("; "))
    return cut[: end + 1] if end > limit // 2 else cut[: limit - 1].rstrip() + "…"


def frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    meta: dict[str, str] = {}
    for line in (match.group(1) if match else "").splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "\t")):
            meta[key.strip()] = value.strip().strip("'\"")
    return meta


def skill_paths(tree: list[str], requested: str) -> list[str]:
    """Resolve the submitted path to SKILL.md files present at the pinned commit.

    Accepts a SKILL.md path, its directory, the repository root (empty), or one
    wildcard segment written as "*" or "<slug>" (for example skills/*/SKILL.md).
    """
    path = re.split(r"\s", requested.strip(), maxsplit=1)[0].strip("`/") if requested.strip() else ""
    if path and not path.endswith("SKILL.md"):
        path = f"{path}/SKILL.md"
    path = path or "SKILL.md"
    if "*" in path or "<" in path:
        pattern = "^" + "/".join(
            "[^/]+" if ("*" in seg or "<" in seg) else re.escape(seg) for seg in path.split("/")
        ) + "$"
        return sorted(p for p in tree if re.match(pattern, p))
    return [path] if path in tree else []


def license_id(submitted: str, detected: str | None) -> str:
    value = submitted.strip()
    if "[" in value:
        # Link text is a claim. Only unwrap a standalone ID confirmed by GitHub.
        link = re.fullmatch(
            r"\[([A-Za-z0-9][A-Za-z0-9.+-]*)\]"
            r"\(https://[A-Za-z0-9.-]+(?:/[^\s()\[\]<>\\]*)?\)",
            value,
        )
        if link and link[1] == detected and not is_unresolved_license(detected):
            return link[1]
        return value
    token = re.split(r"[;,\s]", value, maxsplit=1)[0]
    return token or (detected or "")


def distribution(license_name: str) -> str | None:
    if "[" in license_name:  # Unverified links and mixed declarations require review.
        return None
    if classify_license(license_name) == "compatible":
        return "compatible"
    if license_name.upper().startswith("GPL-3.0"):
        return "restricted"
    return None


def copyright_line(repo: str, sha: str) -> str:
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt"):
        try:
            blob = api(f"/repos/{repo}/contents/{name}?ref={sha}")
        except urllib.error.HTTPError:
            continue
        text = base64.b64decode(blob.get("content", "")).decode("utf-8", "replace")
        match = re.search(r"^\s*(Copyright\s.+)$", text, re.M | re.I)
        if match and "[" not in match.group(1):
            return one_line(match.group(1))
    return ""


def build_rows(form: dict[str, str]) -> tuple[list[dict], list[str]]:
    notes: list[str] = []
    repo = normalize_repo(form.get("repository", "")).removesuffix(".git")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise SystemExit(f"Repository is not owner/repo: {repo!r}")
    meta = api(f"/repos/{repo}")
    if meta.get("private") or meta.get("archived"):
        raise SystemExit(f"{repo} is private or archived")
    repo = meta["full_name"]
    sha = api(f"/repos/{repo}/commits/{meta['default_branch']}")["sha"]
    tree_response = api(f"/repos/{repo}/git/trees/{sha}?recursive=1")
    if not isinstance(tree_response, dict) or tree_response.get("truncated") is not False:
        raise SystemExit(f"Cannot establish complete Git tree for {repo} at {sha}; refusing partial intake")
    entries = tree_response.get("tree")
    if not isinstance(entries, list) or any(
        not isinstance(entry, dict)
        or entry.get("type") not in ("blob", "tree", "commit")
        or not isinstance(entry.get("path"), str)
        or not entry["path"]
        for entry in entries
    ):
        raise SystemExit(f"Malformed Git tree for {repo} at {sha}; refusing intake")
    tree = [entry["path"] for entry in entries if entry["type"] == "blob"]
    paths = skill_paths(tree, form.get("skill path", ""))
    if not paths:
        raise SystemExit(f"No SKILL.md matches {form.get('skill path') or 'the repository root'} at {sha}")

    detected = (meta.get("license") or {}).get("spdx_id")
    lic = license_id(form.get("license", ""), detected)
    if detected and detected != "NOASSERTION" and detected != lic:
        notes.append(f"Submitted license `{lic}` but GitHub detects `{detected}`.")
    dist = distribution(lic)
    if dist is None:
        notes.append(f"License `{lic}` is not auto-classified; set `distribution` by hand or decline bundling.")
    copyright_text = copyright_line(repo, sha)
    submitted = form.get("description", "")

    rows = []
    for skill_md in paths:
        raw = api(f"/repos/{repo}/contents/{skill_md}?ref={sha}")
        fm = frontmatter(base64.b64decode(raw.get("content", "")).decode("utf-8", "replace"))
        directory = skill_md.rsplit("/", 1)[0] if "/" in skill_md else ""
        name = fm.get("name") or (directory.rsplit("/", 1)[-1] if directory else repo.split("/")[1])
        if len(paths) == 1:
            description = clip(submitted)
        else:  # one submission, many skills: shared prerequisites + each skill's own summary
            description = clip(f"{first_sentence(submitted)} {first_sentence(fm.get('description', ''))}")
        row = {
            "name": name,
            "repo": repo,
            "path": directory or "SKILL.md",
            "description": description,
            "category": one_line(form.get("category", "")).lower(),
            "tags": [],
            "stars": meta.get("stargazers_count", 0),
            "author": meta["owner"]["login"],
            "source_url": f"https://github.com/{repo}/blob/{sha}/{skill_md}",
        }
        if meta.get("homepage"):
            row["homepage"] = meta["homepage"]
        row["license"] = lic
        if dist:
            row["distribution"] = dist
        if copyright_text:
            row["copyright"] = copyright_text
        rows.append(row)
    notes.insert(0, f"Pinned `{repo}` at `{sha}`; {len(rows)} row(s).")
    return rows, notes


def append_rows(rows: list[dict]) -> list[dict]:
    """Append rows, one JSON object per line like the existing file; skip known repo+path."""
    text = COMMUNITY.read_text()
    # Intake keys on repo and path, not a branch or revision. Match the catalog's
    # root and directory/SKILL.md aliases without rewriting reviewed rows.
    existing = {source_identity(s)[:2] for s in json.loads(text)["skills"]}
    fresh = []
    for row in rows:
        key = source_identity(row)[:2]
        if key not in existing:
            existing.add(key)
            fresh.append(row)
    if not fresh:
        return []
    tail = "\n  ]\n}"
    head = text.rstrip()
    if not head.endswith(tail.strip()):
        raise SystemExit("sources/community.json no longer ends with the skills array")
    head = head[: -len(tail.strip())].rstrip()
    lines = "".join(",\n    " + json.dumps(r, ensure_ascii=False) for r in fresh)
    COMMUNITY.write_text(head + lines + tail + "\n")
    return fresh


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="registry repository, owner/name")
    parser.add_argument("--issue", required=True, type=int)
    parser.add_argument("--body-out", required=True, type=Path)
    args = parser.parse_args()

    issue = api(f"/repos/{args.repo}/issues/{args.issue}")
    rows, notes = build_rows(parse_form(issue.get("body") or ""))
    added = append_rows(rows)
    skipped = len(rows) - len(added)
    if skipped:
        notes.append(f"{skipped} row(s) already in community.json were skipped.")
    if not added:
        print("Nothing to add: every submitted source is already in community.json.")
        return 3
    listing = "\n".join(f"- `{r['name']}` ({r['path']})" for r in added)
    args.body_out.write_text(
        f"Automated intake for #{args.issue}. Review the rows before merging; "
        "descriptions come from the issue (multi-skill submissions add each SKILL.md's first sentence), "
        "and `tags` are left empty for the reviewer.\n\n"
        + "\n".join(f"- {n}" for n in notes)
        + f"\n\n{listing}\n\n"
        + f"Keep #{args.issue} open after merge. Verify the archive and public catalog "
        "against the reviewed commit before closing the issue.\n"
    )
    print("\n".join(notes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
