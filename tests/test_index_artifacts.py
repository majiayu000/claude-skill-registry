from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import index_artifacts  # noqa: E402
import rebuild_registry  # noqa: E402

FIRST_PUBLISH = "2026-12-06T13:54:44.660328Z"
SECOND_PUBLISH = "2026-12-06T14:32:24.453341Z"


def _skill(name: str, stars: int = 1) -> dict:
    return {
        "name": name,
        "description": f"{name} skill",
        "stars": stars,
        "install": f"owner/{name}/skills/{name}/SKILL.md",
    }


def _write(categories: dict[str, list[dict]], categories_dir: Path, updated_at: str):
    return index_artifacts.write_category_artifacts(
        categories,
        categories_dir,
        updated_at=updated_at,
        category_code=lambda category: category[:3],
    )


def _snapshot(categories_dir: Path) -> dict[str, bytes]:
    return {
        path.relative_to(categories_dir).as_posix(): path.read_bytes()
        for path in sorted(categories_dir.rglob("*"))
        if path.is_file()
    }


def test_unchanged_category_parts_stay_byte_identical(tmp_path):
    categories_dir = tmp_path / "categories"
    _write(
        {"development": [_skill("alpha", 2)], "testing": [_skill("beta")]},
        categories_dir,
        FIRST_PUBLISH,
    )
    before = _snapshot(categories_dir)

    _write(
        {"development": [_skill("alpha", 2)], "testing": [_skill("beta", stars=5)]},
        categories_dir,
        SECOND_PUBLISH,
    )
    after = _snapshot(categories_dir)

    rewritten_parts = {
        name for name in before if "/part-" in name and before[name] != after.get(name)
    }
    assert rewritten_parts == {"testing/part-000.json", "testing/part-000.json.gz"}
    assert json.loads(after["development/part-000.json"])["updated_at"] == FIRST_PUBLISH
    assert json.loads(after["testing/part-000.json"])["updated_at"] == SECOND_PUBLISH

    manifest = json.loads(after["development/manifest.json"])
    assert manifest["updated_at"] == SECOND_PUBLISH
    assert manifest["parts"][0]["sha256"] == rebuild_registry.file_sha256(
        categories_dir / "development" / "part-000.json"
    )
    assert json.loads(after["index.json"])["updated_at"] == SECOND_PUBLISH


def test_part_with_changed_identity_gets_new_timestamp(tmp_path):
    categories_dir = tmp_path / "categories"
    skills = [_skill(f"skill-{idx}", stars=100 - idx) for idx in range(6)]
    _write({"development": skills}, categories_dir, FIRST_PUBLISH)

    # A new skill changes the part's contents, so its timestamp must move.
    _write({"development": [_skill("new-top", 1000), *skills]}, categories_dir, SECOND_PUBLISH)

    part = json.loads((categories_dir / "development" / "part-000.json").read_text("utf-8"))
    assert part["updated_at"] == SECOND_PUBLISH


@pytest.mark.parametrize(
    "previous_updated_at",
    ["2026-12-06T15:00:00Z", "not-a-time", "2026-12-06T13:00:00"],
)
def test_unusable_previous_timestamp_is_not_carried_forward(tmp_path, previous_updated_at):
    categories_dir = tmp_path / "categories"
    _write({"development": [_skill("alpha")]}, categories_dir, FIRST_PUBLISH)
    part_path = categories_dir / "development" / "part-000.json"
    payload = json.loads(part_path.read_text("utf-8"))
    payload["updated_at"] = previous_updated_at
    rebuild_registry.safe_write_json(part_path, payload)

    _write({"development": [_skill("alpha")]}, categories_dir, SECOND_PUBLISH)

    assert json.loads(part_path.read_text("utf-8"))["updated_at"] == SECOND_PUBLISH


@pytest.mark.parametrize("previous", ["not json", "[]", '{"schema_version": 1}'])
def test_unreadable_previous_part_is_ignored(tmp_path, previous):
    categories_dir = tmp_path / "categories"
    part_path = categories_dir / "development" / "part-000.json"
    part_path.parent.mkdir(parents=True)
    part_path.write_text(previous, encoding="utf-8")

    assert index_artifacts.load_previous_category_parts(categories_dir) == {}

    _write({"development": [_skill("alpha")]}, categories_dir, SECOND_PUBLISH)

    assert json.loads(part_path.read_text("utf-8"))["updated_at"] == SECOND_PUBLISH


@pytest.mark.parametrize("surrogate", ["\ud800", "\udfff"])
def test_invalid_unicode_history_does_not_block_other_parts(tmp_path, surrogate):
    categories_dir = tmp_path / "categories"
    good = {"updated_at": FIRST_PUBLISH, "skills": [{"name": "🧪"}]}
    bad = {"updated_at": FIRST_PUBLISH, "skills": [{"name": surrogate}]}
    for slug, payload in [("alpha", bad), ("beta", good)]:
        path = categories_dir / slug / "part-000.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")

    assert index_artifacts.load_previous_category_parts(categories_dir) == {
        "beta/part-000.json": (FIRST_PUBLISH, index_artifacts.category_part_digest(good))
    }


def test_readme_search_shard_example_matches_generated_fields(tmp_path):
    row = {"n": "alpha", "d": "", "c": "dev", "g": [], "r": 0, "i": "acme/demo"}
    index_artifacts.write_search_artifacts(
        [row], tmp_path, version="2026-01-01", updated_at=FIRST_PUBLISH
    )
    part = json.loads((tmp_path / "search-shards/part-000.json").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    example = re.search(r"interface Search(?:Index|Shard) \{([^}]+)\}", readme)
    assert example
    fields = set(re.findall(r"^\s*(\w+):", example[1], flags=re.M))
    assert fields == {"v", "count", "s"}
    assert fields <= part.keys()
    assert part["count"] == len(part["s"]) == 1


def test_readme_core_tree_only_lists_existing_docs_paths():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    tree = readme.split("## Directory Structure (Core)", 1)[1].split("\n```")[1]
    docs_tree = re.search(r"^├── docs/[^\n]*\n((?:│[^\n]*\n)+)", tree, flags=re.M)
    assert docs_tree
    docs = re.findall(r"^│   [├└]── (\S+)", docs_tree[1], flags=re.M)
    assert "index.html" in docs
    assert all((ROOT / "docs" / path).exists() for path in docs)
