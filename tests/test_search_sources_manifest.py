"""Offline manifest fallback checks: declared registry counts cannot be ignored."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from search_sources import load_registry_manifest_shards  # noqa: E402


def _payloads():
    rows = [{"name": "fixture", "repo": "fixture/repo", "path": "skills/demo"}]
    pointer = {
        "deprecated_full_payload": True, "manifest": "manifest.json",
        "total_count": 1, "registry_skill_count_dedup": 1,
    }
    shard = {"path": "shard.json", "count": 1}
    manifest = {"shard_count": 1, "total_count": 1, "shards": [shard]}
    payload = {"count": 1, "skills": rows}
    return pointer, manifest, shard, payload


def _load_fixture(tmp_path, pointer, manifest, payload):
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "shard.json").write_text(json.dumps(payload), encoding="utf-8")
    return load_registry_manifest_shards(tmp_path / "registry.json", pointer)


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("manifest", "shard_count", 2),
        ("manifest", "total_count", 2),
        ("shard", "count", 2),
        ("payload", "count", 2),
        ("pointer", "total_count", 2),
        ("pointer", "registry_skill_count_dedup", False),
        ("shard", "count", True),
        ("manifest", "shard_count", -1),
    ],
)
def test_fallback_rejects_declared_counts_that_do_not_match_rows(tmp_path, section, field, value):
    pointer, manifest, shard, payload = _payloads()
    {"pointer": pointer, "manifest": manifest, "shard": shard, "payload": payload}[section][field] = value
    with pytest.raises(ValueError, match="count mismatch"):
        _load_fixture(tmp_path, pointer, manifest, payload)


def test_fallback_rejects_missing_shards_array(tmp_path):
    pointer, manifest, _, payload = _payloads()
    del manifest["shards"]
    with pytest.raises(ValueError, match="missing a shards array"):
        _load_fixture(tmp_path, pointer, manifest, payload)


def test_fallback_rejects_duplicate_shard_references_even_with_matching_counts(tmp_path):
    pointer, manifest, shard, payload = _payloads()
    pointer["total_count"] = pointer["registry_skill_count_dedup"] = 2
    manifest["total_count"] = manifest["shard_count"] = 2
    manifest["shards"].append({**shard, "path": "./shard.json"})
    with pytest.raises(ValueError, match="Duplicate registry shard path"):
        _load_fixture(tmp_path, pointer, manifest, payload)


def test_fallback_rejects_compatibility_pointer_without_manifest(tmp_path):
    pointer, manifest, _, payload = _payloads()
    del pointer["manifest"]
    with pytest.raises(ValueError, match="missing a manifest"):
        _load_fixture(tmp_path, pointer, manifest, payload)


def test_fallback_accepts_valid_current_and_legacy_count_shapes(tmp_path):
    pointer, manifest, shard, payload = _payloads()
    assert _load_fixture(tmp_path, pointer, manifest, payload) == payload["skills"]

    # Older manifest readers may receive just the shard list and entry counts.
    pointer.pop("total_count")
    pointer.pop("registry_skill_count_dedup")
    manifest.pop("total_count")
    manifest.pop("shard_count")
    payload.pop("count")
    assert _load_fixture(tmp_path, pointer, manifest, payload) == payload["skills"]


def test_fallback_accepts_an_explicit_empty_manifest(tmp_path):
    pointer, manifest, _, payload = _payloads()
    pointer["total_count"] = pointer["registry_skill_count_dedup"] = 0
    manifest.update({"total_count": 0, "shard_count": 0, "shards": []})
    assert _load_fixture(tmp_path, pointer, manifest, payload) == []


def test_fallback_rejects_non_object_skill_rows(tmp_path):
    pointer, manifest, _, payload = _payloads()
    payload["skills"] = [None]
    with pytest.raises(ValueError, match="array of objects"):
        _load_fixture(tmp_path, pointer, manifest, payload)
