"""Root source pins must prove unambiguous selection, without verified discovery."""
import html
import json
import re
import shlex
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_static_skill_pages import build_static_skill_pages, skill_page_slug
from resolve_install_pins import git_blob_sha, resolve_pins, sha256_digest
from verify_upstream_assets import GitHubApiError

NOW = datetime(2026, 12, 26, tzinfo=timezone.utc)
COMMIT = "a" * 40
DATA = b"---\nname: root-skill\ndescription: A repository-root skill.\n---\n# Root\n"
ARCHIVE_PATH = "other/root-skill/SKILL.md"


def blob(path, data=DATA, mode="100644"):
    return {"type": "blob", "path": path, "sha": git_blob_sha(data), "mode": mode}


class Replay:
    def __init__(self, tree, commit=COMMIT, failure=None):
        self.tree, self.commit, self.failure, self.calls = tree, commit, failure, []

    def branch_sha(self, repo, branch):
        self.calls.append((repo, branch))
        if self.failure:
            raise GitHubApiError(self.failure, "unavailable")
        return self.commit

    def get_json(self, path):
        self.calls.append(path)
        return self.tree


def setup(tmp_path, data=DATA, **overrides):
    archive = tmp_path / "archive"
    (archive / ARCHIVE_PATH).parent.mkdir(parents=True, exist_ok=True)
    (archive / ARCHIVE_PATH).write_bytes(data)
    record = {"id": "r", "repo": "author/root", "branch": "main", "path": "SKILL.md",
              "name": "root-skill", "description": "A repository-root skill with enough description.", "category": "other",
              "archive_path": ARCHIVE_PATH, "install": "author/root", "stars": 10,
              "quality_grade": "A", "quality_score": 75, "security_status": "passed",
              "install_status": "known_good", "security_scan": {"scanner_version": "fixture",
              "ruleset_sha256": "a" * 64, "scanned_at": "2026-12-26", "content_sha256": "b" * 64,
              "checks": [], "finding_types": {}}, **overrides}
    return archive, record


def run(archive, record, tree, *, existing=None, budget=2, commit=COMMIT, failure=None):
    client = Replay(tree, commit=commit, failure=failure)
    pins, stats = resolve_pins([record], {record["id"]: ARCHIVE_PATH}, archive,
                               {record["id"]: existing} if existing else {}, client, budget=budget, now=NOW)
    return pins.get(record["id"]), stats, client.calls


def guide(tmp_path, archive, record, pin):
    docs = tmp_path / "docs"
    summary = build_static_skill_pages([record], docs, install_pins={record["id"]: pin}, archive_source=archive)
    page = docs / "skills" / skill_page_slug(record)
    detail = html.unescape((page / "index.html").read_text())
    commands = [shlex.split(line) for line in re.findall(r"(?:<code>|\n)(npx skills add [^<\n]+)", detail)]
    structured = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', detail).group(1))
    assert summary["pinned_count"] == 0 and not (page / ".well-known").exists()
    assert "Verified install" not in detail
    return detail, commands, structured["@graph"][0]["codeRepository"]


@pytest.mark.parametrize("path", ["", "SKILL.md"])
def test_root_source_pin_render_and_legacy_cache_migration(tmp_path, path):
    archive, record = setup(tmp_path, path=path)
    tree = {"truncated": False, "tree": [blob("SKILL.md"), blob("references/guide.md", b"guide")]}
    old = {"status": "repo_root", "repo": record["repo"], "branch": "main", "digest": sha256_digest(DATA),
           "archive_path": ARCHIVE_PATH, "checked_at": NOW.isoformat()}
    deferred, stats, calls = run(archive, record, tree, existing=old, budget=1)
    assert not deferred or "commit" not in deferred
    assert stats["deferred"] == 1 and calls == []
    pin, stats, calls = run(archive, record, tree, existing=old)
    assert stats["api_calls"] == 2 and pin["status"] == "root_source"
    assert pin["commit"] == COMMIT and pin["path"] == "SKILL.md" and pin["name"] == record["name"]
    assert pin["digest"] == sha256_digest(DATA)
    cached, stats, calls = run(archive, record, tree, existing=pin, budget=0)
    assert pin == cached and stats["reused"] == 1 and calls == []
    detail, commands, url = guide(tmp_path, archive, record, pin)
    expected = ["npx", "skills", "add", f"author/root#{COMMIT}"]
    assert commands == [expected, *(expected + ["-g", "-a", a] for a in ("claude-code", "codex", "cursor"))]
    assert url == f"https://github.com/author/root/blob/{COMMIT}/SKILL.md"
    assert f'href="{url}">View source' in detail
    assert "#main'" not in detail and "matching the archived SKILL.md" in detail


@pytest.mark.parametrize("entries", [
    [blob("SKILL.md"), blob("skills/other/SKILL.md", b"other")],
    [blob("SKILL.md"), blob("skills/mirror/SKILL.md")],
    [blob("SKILL.md"), blob("skills/mirror/skill.md", DATA + b"\nmirror")],
    [blob("SKILL.md"), blob("other/skill.md", b"other")],
    [blob("SKILL.md"), blob("skill.md", b"other")],
    [blob("SKILL.md"), blob("SKILL.md")],
    [blob("SKILL.md"), {"path": "hidden", "type": "blob", "mode": "100644"}],
    [blob("SKILL.md"), {"path": "hidden", "type": "blob", "sha": COMMIT}],
    [blob("SKILL.md"), blob("foo/../SKILL.md", b"other")],
    [blob("SKILL.md"), None],
    [blob("SKILL.md"), {"path": "nested", "mode": "160000", "type": "commit", "sha": COMMIT}],
    [blob("SKILL.md"), blob("linked", b"skills", "120000")],
    [blob("SKILL.md", mode="120000")],
    [blob("SKILL.md", b"changed")],
    [blob("skills/root/SKILL.md", b"changed")],
])
def test_untrusted_root_selection_does_not_pin(tmp_path, entries):
    archive, record = setup(tmp_path)
    pin, _, _ = run(archive, record, {"truncated": False, "tree": entries})
    assert pin["status"] != "root_source" and "commit" not in pin
    _, commands, _ = guide(tmp_path, archive, record, pin)
    assert len(commands) == 4 and all(cmd[3] == "author/root#main" for cmd in commands)


@pytest.mark.parametrize("override", [{"name": "other"}, {"path": "old/root/SKILL.md"}, {"path": "/SKILL.md"}])
def test_root_identity_and_catalog_path_must_match(tmp_path, override):
    archive, record = setup(tmp_path, **override)
    pin, _, _ = run(archive, record, {"truncated": False, "tree": [blob("SKILL.md")]})
    assert pin["status"] != "root_source" and "commit" not in pin


@pytest.mark.parametrize("data", [b"# Missing frontmatter\n",
                                   b"---\nname: duplicate\nname: root-skill\ndescription: Root.\n---\n",
                                   b"---\nname: root-skill\ndescription: A\ndescription: B\n---\n"])
def test_invalid_root_frontmatter_sha_unavailable_and_truncated_fail_closed(tmp_path, data):
    archive, record = setup(tmp_path, data)
    pin, _, _ = run(archive, record, {"truncated": False, "tree": [blob("SKILL.md", data)]})
    assert pin["status"] != "root_source" and "commit" not in pin
    archive, record = setup(tmp_path)
    for tree, kwargs in [({"truncated": True, "tree": [blob("SKILL.md")]}, {}),
                         ({"truncated": False, "tree": [blob("SKILL.md")]}, {"commit": "main"}),
                         ({"truncated": False, "tree": None}, {}),
                         ({"truncated": False, "tree": {}}, {}),
                         ({"tree": [blob("SKILL.md")]}, {}),
                         ({}, {"failure": 404})]:
        pin, _, _ = run(archive, record, tree, **kwargs)
        assert pin["status"] != "root_source" and "commit" not in pin


@pytest.mark.parametrize("override", [{"repo": "other/root"}, {"branch": "other"}, {"path": "other/SKILL.md"},
                                     {"name": "other"}, {"commit": "main"}, {"digest": "sha256:" + "0"*64},
                                     {"archive_path": "other/SKILL.md"}])
def test_invalid_cached_root_source_pin_never_renders(tmp_path, override):
    archive, record = setup(tmp_path)
    pin = {"status": "root_source", "repo": record["repo"], "branch": "main", "path": "SKILL.md",
           "name": record["name"], "archive_path": ARCHIVE_PATH, "commit": COMMIT, "digest": sha256_digest(DATA),
           "checked_at": NOW.isoformat(), **override}
    _, commands, _ = guide(tmp_path, archive, record, pin)
    assert len(commands) == 4 and all(cmd[3] == "author/root#main" for cmd in commands)
    result, stats, calls = run(archive, record, {}, existing=pin, budget=0)
    assert not result or "commit" not in result
    assert stats["deferred"] == 1 and calls == []


def test_expired_root_pin_is_not_reused_when_recheck_is_unavailable(tmp_path):
    archive, record = setup(tmp_path)
    pin, _, _ = run(archive, record, {"truncated": False, "tree": [blob("SKILL.md")]})
    assert pin["status"] == "root_source"
    pin["checked_at"] = (NOW - timedelta(days=8)).isoformat()
    for kwargs in ({"budget": 0}, {"failure": 503}):
        result, stats, _ = run(archive, record, {}, existing=pin, **kwargs)
        assert not result or "commit" not in result
        assert stats["deferred"] == 1


@pytest.mark.parametrize("checked_at", ["not-a-timestamp", None, 123, "2026-12-26", "2026-12-26T00:00:00"])
def test_root_cache_requires_timezone_aware_timestamp(tmp_path, checked_at):
    archive, record = setup(tmp_path)
    pin, _, _ = run(archive, record, {"truncated": False, "tree": [blob("SKILL.md")]})
    assert pin["status"] == "root_source"
    pin["checked_at"] = checked_at
    _, commands, _ = guide(tmp_path, archive, record, pin)
    assert len(commands) == 4 and all(cmd[3] == "author/root#main" for cmd in commands)
    result, stats, calls = run(archive, record, {}, existing=pin, budget=0)
    assert not result or "commit" not in result
    assert stats["deferred"] == 1 and calls == []


@pytest.mark.parametrize("checked_at", ["9999-01-01T00:00:00+00:00", "2026-12-26T01:00:00+00:00"])
def test_future_root_cache_is_never_fresh(tmp_path, checked_at):
    archive, record = setup(tmp_path)
    pin, _, _ = run(archive, record, {"truncated": False, "tree": [blob("SKILL.md")]})
    pin["checked_at"] = checked_at
    result, stats, calls = run(archive, record, {}, existing=pin, budget=0)
    assert not result or "commit" not in result
    assert stats["deferred"] == 1 and calls == []


@pytest.mark.parametrize("checked_at", ["2026-12-26T00:00:00Z", "2026-12-25T23:00:00-01:00"])
def test_valid_equivalent_root_timestamps_reuse_cache(tmp_path, checked_at):
    archive, record = setup(tmp_path)
    pin, _, _ = run(archive, record, {"truncated": False, "tree": [blob("SKILL.md")]})
    pin["checked_at"] = checked_at
    result, stats, calls = run(archive, record, {}, existing=pin, budget=0)
    assert result == pin and stats["reused"] == 1 and calls == []


def test_root_negative_cache_invalid_timestamp_is_retried_safely(tmp_path):
    archive, record = setup(tmp_path)
    tree = {"truncated": False, "tree": [blob("SKILL.md"), blob("child/SKILL.md", b"child")]}
    pin, _, _ = run(archive, record, tree)
    assert pin["status"] == "root_source_unavailable"
    pin["checked_at"] = None
    result, stats, calls = run(archive, record, tree, existing=pin, budget=0)
    assert result is None and stats["deferred"] == 1 and calls == []
