import base64
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import intake_from_issue as intake  # noqa: E402
from intake_from_issue import clip, distribution, frontmatter, parse_form, skill_paths  # noqa: E402

TREE = ["SKILL.md", "skills/a/SKILL.md", "skills/b/SKILL.md", "skills/b/ref.md", "docs/SKILL.md"]


def test_parse_form_reads_headings_and_blank_answers():
    body = "### Repository\n\nowner/repo\n\n### Skill path\n\n_No response_\n\n### Description\n\nLine one.\nLine two."
    form = parse_form(body)
    assert form == {"repository": "owner/repo", "skill path": "", "description": "Line one.\nLine two."}


def test_skill_paths_resolves_root_dir_file_and_wildcards():
    assert skill_paths(TREE, "") == ["SKILL.md"]
    assert skill_paths(TREE, "SKILL.md (repository root)") == ["SKILL.md"]
    assert skill_paths(TREE, "skills/a") == ["skills/a/SKILL.md"]
    assert skill_paths(TREE, "`skills/b/SKILL.md`") == ["skills/b/SKILL.md"]
    assert skill_paths(TREE, "skills/<slug>/SKILL.md - 2 skills") == ["skills/a/SKILL.md", "skills/b/SKILL.md"]
    assert skill_paths(TREE, "skills/*") == ["skills/a/SKILL.md", "skills/b/SKILL.md"]
    assert skill_paths(TREE, "skills/missing") == []


def test_clip_keeps_short_text_and_cuts_long_text_at_a_sentence():
    assert clip("  a\n b ") == "a b"
    assert clip("A" * 60 + ". " + "b" * 100, 100) == "A" * 60 + "."
    cut = clip("x" * 200, 100)
    assert cut.endswith("…") and len(cut) == 100


def test_distribution_follows_license_class():
    assert distribution("MIT") == "compatible"
    assert distribution("GPL-3.0-only") == "restricted"
    assert distribution("Proprietary") is None


def test_frontmatter_reads_top_level_keys_only():
    text = "---\nname: demo\ndescription: \"Does a thing.\"\nmetadata:\n  name: nested\n---\nbody"
    assert frontmatter(text) == {"name": "demo", "description": "Does a thing.", "metadata": ""}


SHA = "a" * 40


def _b64(text):
    return {"content": base64.b64encode(text.encode()).decode()}


def fake_api(paths):
    responses = {
        "/repos/owner/repo": {"full_name": "owner/repo", "default_branch": "main", "private": False, "archived": False,
                              "stargazers_count": 3, "owner": {"login": "owner"}, "homepage": "https://example.com",
                              "license": {"spdx_id": "Apache-2.0"}},
        "/repos/owner/repo/commits/main": {"sha": SHA},
        f"/repos/owner/repo/git/trees/{SHA}?recursive=1": {"tree": [{"path": p, "type": "blob"} for p in paths]},
        f"/repos/owner/repo/contents/LICENSE?ref={SHA}": _b64("MIT License\n\nCopyright (c) 2026 Owner\n"),
        f"/repos/owner/repo/contents/skills/a/SKILL.md?ref={SHA}": _b64("---\nname: alpha\ndescription: Does A. More.\n---\n"),
        f"/repos/owner/repo/contents/skills/b/SKILL.md?ref={SHA}": _b64("---\ndescription: Does B.\n---\n"),
        "/repos/reg/core/issues/7": {"body": "### Repository\n\nhttps://github.com/owner/repo.git\n\n### Skill path\n\nskills/*/SKILL.md"
                                     "\n\n### Category\n\nDesign\n\n### Description\n\nNeeds Node. Makes things.\n\n### License\n\nMIT; link"},
    }

    def api(path):
        if path not in responses:
            raise intake.urllib.error.HTTPError(path, 404, "missing", None, None)
        return responses[path]
    return api


def test_build_rows_pins_commit_and_notes_license_mismatch(monkeypatch):
    monkeypatch.setattr(intake, "api", fake_api(["skills/a/SKILL.md", "skills/b/SKILL.md"]))
    form = parse_form(intake.api("/repos/reg/core/issues/7")["body"])
    rows, notes = intake.build_rows(form)
    assert [r["name"] for r in rows] == ["alpha", "b"]
    assert rows[0] == {
        "name": "alpha", "repo": "owner/repo", "path": "skills/a", "description": "Needs Node. Does A.",
        "category": "design", "tags": [], "stars": 3, "author": "owner",
        "source_url": f"https://github.com/owner/repo/blob/{SHA}/skills/a/SKILL.md", "homepage": "https://example.com",
        "license": "MIT", "distribution": "compatible", "copyright": "Copyright (c) 2026 Owner",
    }
    assert any("GitHub detects `Apache-2.0`" in n for n in notes)


def test_build_rows_rejects_bad_repo_and_missing_skill(monkeypatch):
    monkeypatch.setattr(intake, "api", fake_api([]))
    with pytest.raises(SystemExit, match="not owner/repo"):
        intake.build_rows({"repository": ""})
    with pytest.raises(SystemExit, match="No SKILL.md"):
        intake.build_rows({"repository": "owner/repo"})


def test_main_appends_new_rows_once(monkeypatch, tmp_path):
    community = tmp_path / "community.json"
    community.write_text('{\n  "skills": [\n    {"name": "old", "repo": "x/y", "path": "SKILL.md"}\n  ]\n}\n')
    monkeypatch.setattr(intake, "COMMUNITY", community)
    monkeypatch.setattr(intake, "api", fake_api(["skills/a/SKILL.md", "skills/b/SKILL.md"]))
    body = tmp_path / "pr.md"
    argv = ["intake_from_issue.py", "--repo", "reg/core", "--issue", "7", "--body-out", str(body)]
    monkeypatch.setattr(intake.sys, "argv", argv)
    assert intake.main() == 0
    skills = json.loads(community.read_text())["skills"]
    assert [s["name"] for s in skills] == ["old", "alpha", "b"]
    assert "Closes #7" in body.read_text()
    assert intake.main() == 3
