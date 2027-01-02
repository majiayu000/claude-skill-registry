"""Synthetic layout checks for the missing-skills dry-run source iterator."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from sync_missing_skills import build_dest_index, iter_skills  # noqa: E402


def _fixture_skill(directory):
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text("Fixture", encoding="utf-8")
    (directory / "metadata.json").write_text(
        json.dumps({"name": directory.name, "category": "development"}), encoding="utf-8"
    )


@pytest.mark.parametrize("size", [1, 2, 49, 50])
def test_auto_detects_flat_layout_at_any_positive_size(tmp_path, size):
    root = tmp_path / "flat"
    expected = set()
    for index in range(size):
        skill = root / f"item-{index}"
        _fixture_skill(skill)
        expected.add(("development", skill))

    assert set(iter_skills(root)) == expected
    index, names = build_dest_index(root, "auto")
    assert set(index.values()) == {directory for _, directory in expected}
    assert names["development"] == {directory.name for _, directory in expected}


def test_auto_keeps_bundled_guide_inside_its_flat_skill(tmp_path):
    root = tmp_path / "flat"
    skill = root / "demo"
    _fixture_skill(skill)
    _fixture_skill(skill / "references")

    assert list(iter_skills(root)) == [("development", skill)]


def test_auto_rejects_mixed_layout_and_explicit_layout_can_select(tmp_path):
    root = tmp_path / "mixed"
    direct = root / "flat-skill"
    categorized = root / "development" / "grouped-skill"
    _fixture_skill(direct)
    _fixture_skill(categorized)

    with pytest.raises(ValueError, match="mixed flat and category layouts"):
        list(iter_skills(root))
    assert list(iter_skills(root, "flat")) == [("development", direct)]
    assert list(iter_skills(root, "category")) == [("development", categorized)]


def test_auto_accepts_category_and_empty_layout(tmp_path):
    root = tmp_path / "categorized"
    categorized = root / "development" / "demo"
    _fixture_skill(categorized)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert list(iter_skills(root)) == [("development", categorized)]
    assert list(iter_skills(empty)) == []
