"""Canonical entry preflight must not silently skip malformed SKILL.md paths."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from archive_preflight import iter_canonical_archive_paths  # noqa: E402


@pytest.mark.parametrize("strict_registry", [False, True])
@pytest.mark.parametrize(
    ("variant", "diagnostic"),
    [
        ("SKILL.md", "must be a regular file"),
        ("skill.md", "invalid casing"),
        ("Skill.MD", "invalid casing"),
    ],
)
def test_preflight_rejects_canonical_entry_directories(
    tmp_path, strict_registry, variant, diagnostic,
):
    root = tmp_path / "archive"
    entry = root / "development" / "demo" / variant
    entry.mkdir(parents=True)

    with pytest.raises(ValueError, match=diagnostic):
        list(iter_canonical_archive_paths(root, strict_registry=strict_registry))


@pytest.mark.parametrize("strict_registry", [False, True])
def test_preflight_rejects_file_and_directory_entry_case_conflict(tmp_path, strict_registry):
    root = tmp_path / "archive"
    skill_dir = root / "development" / "demo"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("Fixture", encoding="utf-8")
    if (skill_dir / "skill.md").exists():
        pytest.skip("case-insensitive filesystem")
    (skill_dir / "skill.md").mkdir()

    with pytest.raises(ValueError, match="case-conflicting SKILL.md"):
        list(iter_canonical_archive_paths(root, strict_registry=strict_registry))


@pytest.mark.parametrize("strict_registry", [False, True])
def test_preflight_keeps_regular_entry_and_metadata_only_absence(tmp_path, strict_registry):
    root = tmp_path / "archive"
    normal = root / "development" / "normal"
    withheld = root / "development" / "withheld"
    normal.mkdir(parents=True)
    withheld.mkdir(parents=True)
    (normal / "SKILL.md").write_text("Fixture", encoding="utf-8")
    (withheld / "metadata.json").write_text("{}", encoding="utf-8")

    assert list(iter_canonical_archive_paths(root, strict_registry=strict_registry)) == [
        "development/normal"
    ]
