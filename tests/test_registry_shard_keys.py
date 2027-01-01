"""Offline registry shard stable-key uniqueness checks."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from check_registry_shard_placement import _record_shard_id, registry_payload_errors  # noqa: E402


def _validate(skills):
    shard_id = _record_shard_id(skills[0])
    entry = {"id": shard_id}
    return registry_payload_errors(entry, {"shard": shard_id, "skills": skills})


def test_registry_payload_rejects_repeated_install_and_branch():
    first = {"repo": "fixture/repo", "path": "skills/demo", "branch": "main", "name": "demo"}
    duplicate = {**first, "name": "other label"}
    assert _validate([first, duplicate]) == ("duplicate_registry_record_key",)


def test_registry_payload_rejects_implicit_and_explicit_main_duplicate():
    absent = {"repo": "fixture/repo", "path": "", "name": "demo"}
    explicit = {**absent, "branch": "main"}
    empty = {**absent, "branch": ""}
    assert _validate([absent, explicit, empty]) == ("duplicate_registry_record_key",)


def test_registry_payload_allows_distinct_branches_in_the_same_shard():
    first = {"repo": "fixture/repo", "path": "skills/demo", "branch": "main"}
    shard_id = _record_shard_id(first)
    # Find another branch sharing the short hash prefix deterministically.
    other = next(
        {**first, "branch": f"release-{i}"}
        for i in range(4096)
        if _record_shard_id({**first, "branch": f"release-{i}"}) == shard_id
    )
    assert _validate([first, other]) == ()


def test_registry_payload_still_rejects_misplaced_records():
    first = {"repo": "fixture/repo", "path": "skills/demo", "branch": "main"}
    real_shard = _record_shard_id(first)
    wrong = "00" if real_shard != "00" else "01"
    assert registry_payload_errors({"id": wrong}, {"shard": wrong, "skills": [first]}) == (
        "registry_record_placement_mismatch",
    )
