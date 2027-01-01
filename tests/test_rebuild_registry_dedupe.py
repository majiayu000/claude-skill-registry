"""Offline registry deduplication checks for the published install|branch key."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from rebuild_registry import deduplicate_registry_skills  # noqa: E402


def test_registry_dedup_preserves_branch_variants_with_same_upstream_path():
    root_main = {"repo": "fixture/repo", "path": "", "branch": "main", "name": "root"}
    root_release = {**root_main, "branch": "release"}
    nested_main = {**root_main, "path": "skills/demo"}
    nested_release = {**nested_main, "branch": "release"}
    duplicate_release = {**nested_release, "name": "duplicate descriptive label"}
    records = [root_main, root_release, nested_main, nested_release, duplicate_release]
    assert deduplicate_registry_skills(records) == [
        root_main, root_release, nested_main, nested_release,
    ]


def test_registry_dedup_treats_missing_and_empty_branch_as_main():
    main = {"repo": "fixture/repo", "path": "skills/demo", "name": "demo", "branch": "main"}
    absent = {key: value for key, value in main.items() if key != "branch"}
    empty = {**main, "branch": ""}
    explicit_other = {**main, "branch": "Main"}
    assert deduplicate_registry_skills([absent, main, empty, explicit_other]) == [absent, explicit_other]


def test_registry_dedup_preserves_distinct_local_install_paths():
    first = {"name": "demo", "category": "development", "repo": "", "path": "dev/a"}
    second = {**first, "path": "dev/b"}
    alternate_branch = {**first, "branch": "next"}
    assert deduplicate_registry_skills([first, second, alternate_branch, dict(first)]) == [
        first, second, alternate_branch,
    ]


def test_registry_dedup_keeps_first_of_true_duplicate_and_distinct_install():
    first = {"name": "demo", "repo": "fixture/a", "path": "skills/demo", "stars": 2}
    duplicate = {**first, "stars": 10}
    other = {**first, "repo": "fixture/b"}
    assert deduplicate_registry_skills([first, duplicate, other]) == [first, other]
