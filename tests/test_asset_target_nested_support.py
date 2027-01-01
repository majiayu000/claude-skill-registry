"""Canonical asset liveness should notice support files with reserved basenames."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import verify_upstream_assets as liveness


@pytest.mark.parametrize("support_path", [
    "references/metadata.json",
    "references/SKILL.md",
    "references/deep/metadata.json",
    "references/guide.md",
])
@pytest.mark.parametrize("metadata_text", [None, "{", "null"])
def test_unreadable_metadata_with_support_files_is_not_omitted(
    tmp_path, support_path, metadata_text
):
    skill = tmp_path / "skills/dev/demo"
    support = skill / support_path
    support.parent.mkdir(parents=True)
    (skill / "SKILL.md").write_text("Demo", encoding="utf-8")
    support.write_text("fixture", encoding="utf-8")
    if metadata_text is not None:
        (skill / "metadata.json").write_text(metadata_text, encoding="utf-8")

    targets, errors = liveness.load_targets(tmp_path / "skills")
    assert targets == []
    assert len(errors) == 1 and errors[0]["status"] == "local_error"

    # One otherwise-live target must not make the incomplete report pass.
    rows = [*errors, {"status": "live"}]
    report = {
        "target_count": len(rows),
        "summary": liveness.summarize(rows),
        "rows": rows,
    }
    assert liveness.gate_errors(
        report, max_decayed_percent=100, max_error_percent=100, min_targets=1
    ) == ["canonical archive validation failed"]


@pytest.mark.parametrize("metadata_text", [None, "{", "null"])
def test_bare_skill_without_verification_evidence_still_skipped(tmp_path, metadata_text):
    skill = tmp_path / "skills/dev/demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("Demo", encoding="utf-8")
    if metadata_text is not None:
        (skill / "metadata.json").write_text(metadata_text, encoding="utf-8")

    assert liveness.load_targets(tmp_path / "skills") == ([], [])


@pytest.mark.parametrize("support_path", ["references/metadata.json", "references/guide.md"])
def test_ordinary_unverified_directory_still_skipped(tmp_path, support_path):
    skill = tmp_path / "skills/dev/demo"
    support = skill / support_path
    support.parent.mkdir(parents=True)
    (skill / "SKILL.md").write_text("Demo", encoding="utf-8")
    (skill / "metadata.json").write_text('{"archive_mode":"directory"}', encoding="utf-8")
    support.write_text("fixture", encoding="utf-8")

    assert liveness.load_targets(tmp_path / "skills") == ([], [])
