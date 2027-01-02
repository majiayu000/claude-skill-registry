from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path


def _load_module():
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    return importlib.import_module("build_publish_readiness_report")


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def test_publish_readiness_report_accepts_matching_artifacts(tmp_path):
    reporter = _load_module()
    _write_json(
        tmp_path / "docs" / "stats.json",
        {
            "archive_skill_md_count_raw": 199253,
            "archive_metadata_count_raw": 199253,
            "registry_skill_count_dedup": 157403,
            "categories": 42,
            "category_counts": [
                {"name": "development", "count": 10},
                {"name": "other", "count": 437},
            ],
        },
    )
    _write_json(
        tmp_path / "docs" / "categories" / "other" / "manifest.json",
        {"category": "other", "count": 437, "parts": []},
    )
    _write_json(
        tmp_path / "registry-manifest.json",
        {"total_count": 157403, "shards": [{"path": "registry-shards/000.json"}]},
    )
    _write_json(
        tmp_path / "provenance" / "merge-source.json",
        {"core_sha": "core123", "data_sha": "data123"},
    )
    _write_json(
        tmp_path / "provenance" / "publish-status.json",
        {"status": "passed", "checks": [{"name": "canary", "status": "passed"}]},
    )

    report = reporter.build_report(tmp_path)

    assert report["readiness"] == "ready"
    assert report["category_count"] == 437
    assert report["provenance"]["core_sha"] == "core123"
    assert report["publish_status"]["check_status_counts"] == {"passed": 1}
    assert report["error_count"] == 0


def test_publish_readiness_report_reports_count_mismatch(tmp_path):
    reporter = _load_module()
    _write_json(
        tmp_path / "docs" / "stats.json",
        {"category_counts": [{"name": "other", "count": 999}]},
    )
    _write_json(
        tmp_path / "docs" / "categories" / "other" / "manifest.json",
        {"category": "other", "count": 437},
    )
    _write_json(tmp_path / "registry-manifest.json", {"shards": []})
    _write_json(tmp_path / "provenance" / "merge-source.json", {})
    _write_json(tmp_path / "provenance" / "publish-status.json", {"status": "passed"})

    report = reporter.build_report(tmp_path)

    assert report["readiness"] == "not_ready"
    assert report["error_count"] == 1
    assert report["issues"][0]["code"] == "category-count-mismatch"


def _run_cli(root, output):
    script = Path(__file__).resolve().parents[1] / "scripts" / "build_publish_readiness_report.py"
    result = subprocess.run(
        [sys.executable, str(script), "--main-dir", str(root), "--output-json", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_cli_reports_invalid_artifact_roots_without_gating(tmp_path):
    inputs = (
        "docs/stats.json",
        "docs/categories/other/manifest.json",
        "registry-manifest.json",
        "provenance/merge-source.json",
        "provenance/publish-status.json",
    )
    for name in inputs:
        _write_json(tmp_path / name, {})
    output = tmp_path / "report.json"

    for name, invalid_value in zip(inputs, ([], None, 0, "unknown", False), strict=True):
        artifact = tmp_path / name
        _write_json(artifact, invalid_value)
        assert "Readiness: not_ready" in _run_cli(tmp_path, output)
        report = json.loads(output.read_text(encoding="utf-8"))
        assert report["readiness"] == "not_ready"
        assert report["error_count"] == 1
        (issue,) = report["issues"]
        assert (issue["code"], issue["path"]) == ("invalid-artifact-shape", str(artifact))
        _write_json(artifact, {})


def test_cli_writes_report_for_broken_artifacts(tmp_path):
    stats = tmp_path / "docs" / "stats.json"
    stats.parent.mkdir()
    stats.write_bytes(b"\xff")
    (tmp_path / "registry-manifest.json").mkdir()
    _write_json(tmp_path / "provenance" / "publish-status.json", {"status": "passed"})
    provenance = tmp_path / "provenance" / "merge-source.json"
    provenance.write_text("{", encoding="utf-8")
    output = tmp_path / "report.json"

    assert "Readiness: not_ready" in _run_cli(tmp_path, output)
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["readiness"] == "not_ready"
    assert report["error_count"] == 4
    assert {
        Path(item["path"]).relative_to(tmp_path).as_posix(): item["code"]
        for item in report["issues"]
    } == {
        "docs/categories/other/manifest.json": "missing-artifact",
        "docs/stats.json": "invalid-json",
        "provenance/merge-source.json": "invalid-json",
        "registry-manifest.json": "unreadable-artifact",
    }


def test_build_report_collects_mixed_artifact_errors(tmp_path):
    reporter = _load_module()
    stats = tmp_path / "docs" / "stats.json"
    stats.parent.mkdir()
    stats.write_bytes(b"\xff")
    (tmp_path / "registry-manifest.json").mkdir()
    _write_json(tmp_path / "provenance" / "publish-status.json", False)
    provenance = tmp_path / "provenance" / "merge-source.json"
    provenance.write_text("{", encoding="utf-8")

    report = reporter.build_report(tmp_path)

    assert report["readiness"] == "not_ready"
    assert report["error_count"] == 5
    assert all(issue["severity"] == "error" for issue in report["issues"])
    assert {
        Path(issue["path"]).relative_to(tmp_path).as_posix(): issue["code"]
        for issue in report["issues"]
    } == {
        "docs/categories/other/manifest.json": "missing-artifact",
        "docs/stats.json": "invalid-json",
        "provenance/merge-source.json": "invalid-json",
        "provenance/publish-status.json": "invalid-artifact-shape",
        "registry-manifest.json": "unreadable-artifact",
    }


def test_cli_checks_deduplicated_registry_totals_independently_of_category_totals(tmp_path):
    stats = tmp_path / "docs" / "stats.json"
    manifest = tmp_path / "registry-manifest.json"
    _write_json(tmp_path / "docs/categories/other/manifest.json", {"count": 2})
    _write_json(tmp_path / "provenance/merge-source.json", {"core_sha": "a", "data_sha": "b"})
    _write_json(tmp_path / "provenance/publish-status.json", {"status": "passed"})
    output = tmp_path / "report.json"
    for stats_total, manifest_total in ((12, 11), (0, 12), (12, 12), (None, 12)):
        _write_json(stats, {
            "archive_skill_md_count_raw": 25,
            "indexed_skill_count_scan_shape": 22,
            "registry_skill_count_dedup": stats_total,
            "category_counts": [{"name": "other", "count": 2}],
        })
        _write_json(manifest, {"total_count": manifest_total})
        stdout = _run_cli(tmp_path, output)
        report = json.loads(output.read_text(encoding="utf-8"))
        if stats_total is not None and stats_total != manifest_total:
            assert "Readiness: not_ready" in stdout
            assert report["readiness"] == "not_ready"
            assert report["error_count"] == 1
            (issue,) = report["issues"]
            assert (issue["code"], issue["path"]) == ("registry-count-mismatch", "registry-manifest.json")
            assert f"registry_skill_count_dedup={stats_total}" in issue["message"]
            assert f"manifest reports {manifest_total}" in issue["message"]
        else:
            assert report["readiness"] == "ready"
            assert report["issues"] == []
        assert report["registry_skill_count_dedup"] == stats_total
        assert report["registry_manifest"]["record_count"] == manifest_total


def test_cli_checks_that_publish_status_describes_the_reported_sources(tmp_path):
    reporter = _load_module()
    merged = {
        "core_repo": "example/core",
        "core_sha": "a" * 40,
        "data_repo": "example/data",
        "data_sha": "b" * 40,
    }
    _write_json(tmp_path / "provenance/merge-source.json", merged)
    _write_json(tmp_path / "docs/stats.json", {"category_counts": {"other": 2}})
    _write_json(tmp_path / "docs/categories/other/manifest.json", {"count": 2})
    _write_json(tmp_path / "registry-manifest.json", {"total_count": 2})
    status = tmp_path / "provenance/publish-status.json"
    output = tmp_path / "report.json"
    mismatches = {
        "core_repo": "example/other-core",
        "core_sha": "c" * 40,
        "data_repo": "example/other-data",
        "data_sha": "d" * 40,
    }

    for changes in [{key: value} for key, value in mismatches.items()] + [mismatches]:
        _write_json(status, {"status": "passed", **merged, **changes})
        report = reporter.build_report(tmp_path)
        assert report["readiness"] == "not_ready"
        assert report["publish_status"]["status"] == "passed"
        (issue,) = report["issues"]
        assert issue["code"] == "publish-provenance-mismatch"
        assert issue["path"] == "provenance/publish-status.json"
        for field, different in changes.items():
            assert f"{field}: merge source {merged[field]!r}, publish status {different!r}" in issue["message"]

    # The CLI still writes its diagnosis and exits successfully: it is not a publish gate.
    assert "Readiness: not_ready" in _run_cli(tmp_path, output)
    assert json.loads(output.read_text(encoding="utf-8"))["issues"] == report["issues"]

    # Matching, case-only and older partial status files do not contradict the source.
    uppercase = {key: value.upper() for key, value in merged.items()}
    for checked in (merged, uppercase, {"core_sha": merged["core_sha"]}, {}):
        _write_json(status, {"status": "passed", **checked})
        report = reporter.build_report(tmp_path)
        assert report["readiness"] == "ready"
        assert report["issues"] == []


def test_report_checks_declared_category_even_when_counts_match(tmp_path):
    reporter = _load_module()
    target = "development"
    relative = f"docs/categories/{target}/manifest.json"
    _write_json(tmp_path / "docs/stats.json", {"category_counts": {target: 2, "other": 2}})
    _write_json(tmp_path / "registry-manifest.json", {"total_count": 2})
    _write_json(tmp_path / "provenance/merge-source.json", {})
    _write_json(tmp_path / "provenance/publish-status.json", {"status": "passed"})

    for declaration, expected in (
        ({"category": target}, "ready"),
        ({}, "ready"),
        ({"category": "other"}, "not_ready"),
        ({"category": None}, "not_ready"),
    ):
        _write_json(tmp_path / relative, {"count": 2, **declaration})
        report = reporter.build_report(tmp_path, category=target)
        assert report["category_count"] == report["stats_category_count"] == 2
        assert report["readiness"] == expected
        if expected == "not_ready":
            assert report["error_count"] == 1
            (issue,) = report["issues"]
            assert (issue["severity"], issue["code"], issue["path"]) == (
                "error", "category-identity-mismatch", relative,
            )
        else:
            assert report["issues"] == []


def test_report_reconciles_category_manifest_count_aliases(tmp_path):
    manifest = "docs/categories/other/manifest.json"
    reporter = _load_module()
    _write_json(tmp_path / "registry-manifest.json", {})
    _write_json(tmp_path / "provenance/merge-source.json", {})
    _write_json(tmp_path / "provenance/publish-status.json", {"status": "passed"})

    for fields, stats_count, reported_count, issue_codes in (
        ({"count": 2, "total_count": 3}, 2, 3, ["category-count-alias-mismatch", "category-count-mismatch"]),
        ({"count": 2, "total_count": 3}, 3, 3, ["category-count-alias-mismatch"]),
        ({"count": True, "total_count": 1}, 1, 1, ["category-count-alias-mismatch"]),
        ({"count": 1, "total_count": True}, 1, None, ["category-count-alias-mismatch"]),
        ({"count": -1, "total_count": -1}, 1, None, ["category-count-alias-mismatch"]),
        ({"count": 0, "total_count": 0}, 0, 0, []),
        ({"count": 2}, 2, 2, []),
        ({"total_count": 3}, 3, 3, []),
    ):
        _write_json(tmp_path / "docs/stats.json", {"category_counts": {"other": stats_count}})
        _write_json(tmp_path / manifest, fields)
        report = reporter.build_report(tmp_path)
        assert report["readiness"] == ("not_ready" if issue_codes else "ready")
        assert report["category_count"] == reported_count
        assert [issue["code"] for issue in report["issues"]] == issue_codes
        assert all(issue["path"] == manifest for issue in report["issues"])

        output = tmp_path / "report.json"
        _run_cli(tmp_path, output)
        published = json.loads(output.read_text(encoding="utf-8"))
        for key in ("readiness", "category_count", "issues"):
            assert published[key] == report[key]
