import importlib.util
import json
from pathlib import Path

import pytest


def load_module():
    module_path = Path(__file__).resolve().parents[1] / "scripts" / "security_blocklist.py"
    spec = importlib.util.spec_from_file_location("security_blocklist_module", module_path)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_load_security_blocklist_fails_when_file_missing(tmp_path):
    module = load_module()

    with pytest.raises(FileNotFoundError):
        module.load_security_blocklist(tmp_path / "missing.json")


def test_blocked_repo_entry_normalizes_urls(tmp_path):
    module = load_module()
    blocklist_path = tmp_path / "security_blocklist.json"
    blocklist_path.write_text(
        """
{
  "blocked_repos": [
    {
      "repo": "Owner/Repo",
      "reason": "test",
      "action": "reject"
    }
  ]
}
""",
        encoding="utf-8",
    )

    blocklist = module.load_security_blocklist(blocklist_path)
    entry = module.blocked_repo_entry(
        "https://github.com/owner/repo/blob/main/SKILL.md",
        blocklist,
    )

    assert entry is not None
    assert entry["repo"] == "owner/repo"


@pytest.mark.parametrize(
    "repo",
    [
        "git@github.com:Owner/Repo.git",
        "ssh://git@github.com/Owner/Repo.git",
        "https://github.com/Owner/Repo.git",
        "https://github.com/Owner/Repo.git/blob/main/SKILL.md",
        "https://raw.githubusercontent.com/Owner/Repo/main/SKILL.md",
    ],
)
def test_normalize_repo_id_handles_common_git_forms(repo):
    module = load_module()

    assert module.normalize_repo_id(repo) == "owner/repo"


def test_blocked_metadata_source_matches_github_path_prefix():
    module = load_module()
    blocklist = {
        "openclaw/skills": {
            "repo": "openclaw/skills",
            "reason": "test",
            "action": "reject",
        }
    }

    result = module.blocked_metadata_source(
        {
            "repo": "blisspixel/primr",
            "github_path": "openclaw/skills/primr-strategy",
        },
        blocklist,
    )

    assert result is not None
    entry, field = result
    assert entry["repo"] == "openclaw/skills"
    assert field == "github_path"


def test_blocked_metadata_source_matches_github_path_url():
    module = load_module()
    blocklist = {
        "openclaw/skills": {
            "repo": "openclaw/skills",
            "reason": "test",
            "action": "reject",
        }
    }

    result = module.blocked_metadata_source(
        {
            "repo": "blisspixel/primr",
            "github_path": "https://github.com/openclaw/skills/tree/main/primr-strategy",
        },
        blocklist,
    )

    assert result is not None
    entry, field = result
    assert entry["repo"] == "openclaw/skills"
    assert field == "github_path"


@pytest.mark.parametrize("paths", [[], "", None, ["."], ["../bad"], ["/"], ["safe/"], [1]])
def test_bad_path_scope_never_becomes_a_whole_repo_block(tmp_path, paths):
    path = tmp_path / "blocklist.json"
    path.write_text(json.dumps([{"repo": "acme/tools", "paths": paths}]))
    with pytest.raises(ValueError, match="paths"):
        load_module().load_security_blocklist(path)


def test_scoped_entries_preserve_unrelated_skills_and_match_source_aliases():
    module = load_module()
    blocklist = module.load_security_blocklist()
    repo = "Trompetilla/Skills"
    blocked = "skills/seedamir/amir"
    for source in (
        {"repo": repo, "path": blocked},
        {"repo": repo.upper(), "github_path": blocked + "/SKILL.md"},
        {"repo": repo, "path": "skills/zaycv/shield/SKILL.md"},
        {"source_url": f"https://github.com/{repo}/blob/main/{blocked}/SKILL.md"},
        {"github_path": f"https://github.com/{repo}/tree/main/{blocked}"},
        {"github_path": f"{repo}/{blocked}/SKILL.md"},
        {"source_url": f"https://raw.githubusercontent.com/{repo}/main/{blocked}/SKILL.md"},
        {"source": f"github.com/{repo}", "path": "./" + blocked},
    ):
        assert module.blocked_metadata_source(source, blocklist)
    for source in (
        {"repo": repo},
        {"repo": repo, "path": blocked + "-guide/SKILL.md"},
        {"repo": "someone/else", "path": blocked},
        {"repo": "lxyeternal/MalSkillBench", "path": "Dataset/Skills/benign/demo/SKILL.md"},
    ):
        assert module.blocked_metadata_source(source, blocklist) is None


def test_purge_and_download_probes_respect_the_same_directories(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from listed_skills import download_candidate_allowed
    from sync_pipeline_support import validate_existing_archive_sources

    repo = "lxyeternal/MalSkillBench"
    blocked = "Dataset/Skills/malware/demo/SKILL.md"
    allowed = "Dataset/Skills/benign/demo/SKILL.md"
    rules = load_module().load_security_blocklist()
    assert not download_candidate_allowed(repo, blocked, set(), rules)
    assert download_candidate_allowed(repo, allowed, set(), rules)
    for name, path in (("body", blocked), ("listing", blocked), ("control", allowed)):
        folder = tmp_path / "data" / name
        folder.mkdir(parents=True)
        (folder / "metadata.json").write_text(json.dumps({"repo": repo, "path": path}))
        if name != "listing":
            (folder / "SKILL.md").write_text("fixture")
    removed = validate_existing_archive_sources(tmp_path, rules, remove_blocked=True)
    assert len(removed) == 2
    assert [item.name for item in (tmp_path / "data").iterdir()] == ["control"]
