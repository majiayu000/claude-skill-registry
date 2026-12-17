from __future__ import annotations

import json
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
