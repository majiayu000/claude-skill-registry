import base64
import json
import re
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


def fake_api(paths, detected="Apache-2.0"):
    responses = {
        "/repos/owner/repo": {"full_name": "owner/repo", "default_branch": "main", "private": False, "archived": False,
                              "stargazers_count": 3, "owner": {"login": "owner"}, "homepage": "https://example.com",
                              "license": {"spdx_id": detected}},
        "/repos/owner/repo/commits/main": {"sha": SHA},
        f"/repos/owner/repo/git/trees/{SHA}?recursive=1": {"truncated": False, "tree": [{"path": p, "type": "blob"} for p in paths]},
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


LINK = "[MIT](https://example.org/LICENSE)"


@pytest.mark.parametrize(("claim", "detected", "expected", "dist", "mismatch"), [
    (LINK, "MIT", "MIT", "compatible", False),
    (LINK, "Apache-2.0", LINK, None, True),
    (LINK, None, LINK, None, False),
    (LINK, "NOASSERTION", LINK, None, False),
    ("[NOASSERTION](https://example.org/LICENSE)", "NOASSERTION", None, None, False),
    (LINK + " OR GPL-3.0-only", "MIT", None, None, True),
    ("GPL-3.0-only OR " + LINK, "MIT", None, None, True),
    (LINK + " " + LINK, "MIT", None, None, True),
    ("[MIT](https:///LICENSE)", "MIT", None, None, True),
    ("[MIT](LICENSE)", "MIT", None, None, True),
    ("MIT; https://example.org/LICENSE", "MIT", "MIT", "compatible", False),
])
def test_linked_license_intake(monkeypatch, claim, detected, expected, dist, mismatch):
    monkeypatch.setattr(intake, "api", fake_api(["skills/a/SKILL.md"], detected))
    rows, notes = intake.build_rows({"repository": "owner/repo", "skill path": "skills/a", "license": claim})
    assert rows[0]["license"] == (expected or claim)
    assert rows[0].get("distribution") == dist
    assert any("not auto-classified" in note for note in notes) == (dist is None)
    assert any("GitHub detects" in note for note in notes) == mismatch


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
    report = body.read_text()
    assert not re.search(r"(?i)\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?):?\s+#\d+\b", report)
    assert "Keep #7 open after merge." in report
    assert "Verify the archive and public catalog" in report
    assert f"Pinned `owner/repo` at `{SHA}`" in report
    assert intake.main() == 3


def test_main_skips_file_aliases_without_replacing_reviewed_pins(monkeypatch, tmp_path, capsys):
    community = tmp_path / "community.json"
    old = {
        "name": "alpha", "repo": "Owner/Repo", "path": "skills/a/SKILL.md",
        "source_url": f"https://github.com/Owner/Repo/blob/{'b' * 40}/skills/a/SKILL.md",
    }
    community.write_text(json.dumps({"skills": [old]}, indent=2) + "\n")
    monkeypatch.setattr(intake, "COMMUNITY", community)
    monkeypatch.setattr(intake, "api", fake_api(["skills/a/SKILL.md", "skills/b/SKILL.md"]))
    body = tmp_path / "pr.md"
    argv = ["intake_from_issue.py", "--repo", "reg/core", "--issue", "7", "--body-out", str(body)]
    monkeypatch.setattr(intake.sys, "argv", argv)

    assert intake.main() == 0
    saved = community.read_text()
    reviewed, added = json.loads(saved)["skills"]
    assert reviewed == old
    assert added["path"] == "skills/b"
    assert "1 row(s) already in community.json were skipped." in body.read_text()
    assert "- `alpha`" not in body.read_text()
    assert "- `b` (skills/b)" in body.read_text()

    assert intake.main() == 3
    assert community.read_text() == saved
    assert "every submitted source is already in community.json" in capsys.readouterr().out


def test_append_rows_matches_root_aliases_and_keeps_distinct_sources(monkeypatch, tmp_path):
    community = tmp_path / "community.json"
    original = [
        {"repo": "owner/root", "path": ""},
        {"repo": "owner/other", "path": "."},
        {"repo": "owner/repo", "path": "skills/Example"},
    ]
    community.write_text(json.dumps({"skills": original}, indent=2) + "\n")
    monkeypatch.setattr(intake, "COMMUNITY", community)
    fresh = [{"repo": "owner/repo", "path": "skills/example"}, {"repo": "owner/new", "path": "SKILL.md"}]
    submitted = [
        {"repo": "Owner/Root", "path": "SKILL.md"},
        {"repo": "owner/other", "path": "SKILL.md"},
        *fresh,
        {"repo": "owner/repo", "path": "skills/example/SKILL.md"},
    ]
    assert intake.append_rows(submitted) == fresh
    assert json.loads(community.read_text())["skills"] == original + fresh
