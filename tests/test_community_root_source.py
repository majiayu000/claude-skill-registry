import json
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("path", "source", "expected"),
    [
        ("", "owner/tool/blob/main/SKILL.md", "SKILL.md"),
        (".", "owner/tool/blob/main/SKILL.md", "SKILL.md"),
        ("skills/tool", "owner/tool/blob/main/SKILL.md", "skills/tool"),
        ("", "owner/other/blob/main/SKILL.md", ""),
        ("", "owner/tool/blob/main/skills/tool/SKILL.md", ""),
    ],
)
def test_community_root_file_from_source_url(tmp_path, monkeypatch, path, source, expected):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from sync_pipeline import build_unified_registry

    entry = {
        "repo": "owner/tool",
        "name": "tool",
        "path": path,
        "source_url": f"https://github.com/{source}",
    }
    (tmp_path / "community.json").write_text(json.dumps({"skills": [entry]}))
    output = tmp_path / "registry.json"
    build_unified_registry(tmp_path, output)
    assert json.loads(output.read_text())["skills"][0]["path"] == expected
