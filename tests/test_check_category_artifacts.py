from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path


def _load_module():
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    return importlib.import_module("check_category_artifacts")


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def test_category_artifact_guard_accepts_pointer_and_parts(tmp_path):
    guard = _load_module()
    categories_dir = tmp_path / "docs" / "categories"
    _write_json(
        categories_dir / "development.json",
        {
            "category": "development",
            "deprecated_full_payload": True,
            "manifest": "categories/development/manifest.json",
        },
    )
    _write_json(
        categories_dir / "development" / "manifest.json",
        {"parts": [{"path": "categories/development/part-000.json"}]},
    )
    _write_json(categories_dir / "development" / "part-000.json", {"skills": []})

    report = guard.build_report(categories_dir, pointer_max_bytes=1024, part_max_bytes=1024)

    assert report["error_count"] == 0
    assert report["pointer_count"] == 1
    assert report["part_count"] == 1


def test_category_artifact_guard_rejects_full_legacy_payload(tmp_path):
    guard = _load_module()
    categories_dir = tmp_path / "docs" / "categories"
    _write_json(
        categories_dir / "other.json",
        {
            "category": "other",
            "deprecated_full_payload": False,
            "skills": [{"name": "too-large"}],
        },
    )

    report = guard.build_report(categories_dir, pointer_max_bytes=1024, part_max_bytes=1024)
    codes = {item["code"] for item in report["errors"]}

    assert "category-pointer-not-marked" in codes
    assert "category-pointer-contains-skills" in codes
    assert "category-pointer-missing-manifest" in codes


def test_category_artifact_guard_rejects_oversized_pointer(tmp_path):
    guard = _load_module()
    categories_dir = tmp_path / "docs" / "categories"
    _write_json(
        categories_dir / "other.json",
        {
            "category": "other",
            "deprecated_full_payload": True,
            "manifest": "categories/other/manifest.json",
            "padding": "x" * 200,
        },
    )
    _write_json(categories_dir / "other" / "manifest.json", {"parts": []})

    report = guard.build_report(categories_dir, pointer_max_bytes=100, part_max_bytes=1024)

    assert report["error_count"] == 1
    assert report["errors"][0]["code"] == "category-pointer-too-large"


def test_category_artifact_cli_reports_malformed_pointers_and_continues(tmp_path):
    guard = _load_module()
    categories = tmp_path / "docs" / "categories"
    categories.mkdir(parents=True)
    (categories / "a.json").write_bytes(b'{"category":')
    (categories / "b.json").write_bytes(b'{"category":"\xff"}')
    _write_json(
        categories / "c.json",
        {"deprecated_full_payload": True, "manifest": "categories/c/manifest.json"},
    )
    _write_json(categories / "c" / "manifest.json", {"parts": []})
    _write_json(categories / "c" / "part-000.json", {"skills": []})
    report_path = tmp_path / "reports" / "category-artifacts.json"

    assert guard.main(["--categories-dir", str(categories), "--output-json", str(report_path)]) == 1

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["pointer_count"] == 3
    assert report["part_count"] == 1
    assert report["error_count"] == 2
    assert [(error["code"], Path(error["path"]).as_posix()) for error in report["errors"]] == [
        ("category-pointer-invalid-json", "categories/a.json"),
        ("category-pointer-invalid-json", "categories/b.json"),
    ]


def test_cli_rejects_cross_wired_and_non_file_manifests(tmp_path):
    guard = _load_module()
    categories = tmp_path / "docs" / "categories"
    for pointer, target in (("a", "b"), ("b", "b"), ("c", "c")):
        _write_json(
            categories / f"{pointer}.json",
            {
                "category": pointer,
                "deprecated_full_payload": True,
                "manifest": f"categories/{target}/manifest.json",
            },
        )
    _write_json(categories / "b" / "manifest.json", {"parts": []})
    (categories / "c" / "manifest.json").mkdir(parents=True)
    report_path = tmp_path / "report.json"

    assert guard.main(["--categories-dir", str(categories), "--output-json", str(report_path)]) == 1

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["pointer_count"] == 3
    assert [(e["code"], Path(e["path"]).as_posix()) for e in report["errors"]] == [
        ("category-pointer-manifest-mismatch", "categories/a.json"),
        ("category-manifest-missing", "categories/c/manifest.json"),
    ]


def test_cli_rejects_manifest_without_its_compatibility_pointer(tmp_path):
    guard = _load_module()
    categories = tmp_path / "docs" / "categories"
    for slug in ("development", "testing"):
        _write_json(
            categories / slug / "manifest.json",
            {"parts": [{"path": f"categories/{slug}/part-000.json"}]},
        )
        _write_json(categories / slug / "part-000.json", {"skills": []})
    _write_json(
        categories / "testing.json",
        {"deprecated_full_payload": True, "manifest": "categories/testing/manifest.json"},
    )
    report_path = tmp_path / "report.json"

    assert guard.main(["--categories-dir", str(categories), "--output-json", str(report_path)]) == 1

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["pointer_count"] == 1
    assert report["part_count"] == 2
    assert [(e["code"], Path(e["path"]).as_posix()) for e in report["errors"]] == [
        ("category-pointer-missing", "categories/development.json"),
    ]
