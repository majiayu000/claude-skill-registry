from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest


def _load_module():
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    return importlib.import_module("report_canonical_category_targets")


def _write_shard(root: Path) -> None:
    root.mkdir()
    (root / "00.json").write_text(
        json.dumps(
            {
                "skills": [
                    {"name": "canonical", "category": "development"},
                    {"name": "legacy", "category": "docs"},
                    {"name": "review", "category": "applied"},
                    {"name": "unknown", "category": "surprise"},
                ]
            }
        ),
        encoding="utf-8",
    )


def test_reports_canonical_legacy_review_and_unknown_targets(tmp_path):
    reporter = _load_module()
    shards_dir = tmp_path / "shards"
    _write_shard(shards_dir)

    report = reporter.build_report(shards_dir)

    assert report["total_skills"] == 4
    assert report["target_category_counts"]["development"] == 1
    assert report["target_category_counts"]["documents"] == 1
    assert report["target_category_counts"]["review-required"] == 1
    assert report["target_category_counts"]["unknown"] == 1
    assert report["reason_counts"] == {
        "canonical": 1,
        "legacy_migration": 1,
        "legacy_review": 1,
        "unknown": 1,
    }


def _report_args(shards_dir, output):
    return ["--registry-shards", str(shards_dir), "--output-json", str(output)]


def _run_report(shards_dir, output):
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "report_canonical_category_targets.py"
    return subprocess.run(
        [sys.executable, str(script), *_report_args(shards_dir, output)],
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("kind", ["missing", "file", "empty-directory"])
def test_cli_rejects_unavailable_shards(tmp_path, kind, capsys):
    shards = tmp_path / "shards"
    if kind == "file":
        shards.write_text("{}", encoding="utf-8")
    elif kind == "empty-directory":
        shards.mkdir()
    output = tmp_path / "report.json"
    assert _load_module().main(_report_args(shards, output)) == 1
    assert str(shards) in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize(
    ("contents", "diagnostic"),
    [
        (b"[]", "skills list"),
        (b'{"skills": {}}', "skills list"),
        (b'{"skills": [{}, null]}', "skills[1]"),
        (b"{", "invalid UTF-8 JSON"),
        (b"\xff", "invalid UTF-8 JSON"),
    ],
)
def test_cli_rejects_bad_shard_without_replacing_report(tmp_path, contents, diagnostic, capsys):
    shards = tmp_path / "shards"
    _write_shard(shards)
    bad = shards / "01.json"
    bad.write_bytes(contents)
    output = tmp_path / "report.json"
    previous = b'{"total_skills": 17}\n'
    output.write_bytes(previous)

    assert _load_module().main(_report_args(shards, output)) == 1
    stderr = capsys.readouterr().err
    assert str(bad) in stderr
    assert diagnostic in stderr
    assert output.read_bytes() == previous


def test_cli_rejects_unreadable_later_shard_without_replacing_report(tmp_path):
    shards = tmp_path / "shards"
    _write_shard(shards)
    unreadable = shards / "01.json"
    unreadable.mkdir()  # A directory can't be read as a file, even when running as root.
    output = tmp_path / "report.json"
    previous = b'{"total_skills": 17}\n'
    output.write_bytes(previous)

    result = _run_report(shards, output)

    assert result.returncode == 1
    assert str(unreadable) in result.stderr
    assert output.read_bytes() == previous


def test_cli_accepts_explicitly_empty_skills(tmp_path):
    shards = tmp_path / "shards"
    shards.mkdir()
    (shards / "00.json").write_text('{"skills": []}', encoding="utf-8")
    output = tmp_path / "report.json"

    result = _run_report(shards, output)

    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["total_skills"] == 0


def test_cli_projects_declared_nonactive_categories(tmp_path, monkeypatch):
    reporter = _load_module()
    from category_taxonomy import load_taxonomy

    config = tmp_path / "taxonomy.yaml"
    config.write_text(json.dumps({
        "schema_version": 2,
        "default_category": "work",
        "categories": [
            {"slug": "work"},
            {"slug": "retired", "status": "deprecated", "migrate_to": "work"},
            {"slug": "pending", "status": "review"},
            {"slug": "moving", "status": "review", "migrate_to": "work"},
        ],
        "legacy_migrations": [
            {"slug": "older", "target": "work"},
            {"slug": "undecided", "review_required": True},
        ],
        "audit_sampling": {
            "schema_version": 1, "seed": "s", "per_category": 1, "categories": ["work"],
        },
    }), encoding="utf-8")
    monkeypatch.setattr(reporter, "get_taxonomy", lambda: load_taxonomy(config))
    shards = tmp_path / "shards"
    shards.mkdir()
    categories = ["work", "retired", "pending", "moving", "older", "undecided", "unrecognized"]
    (shards / "00.json").write_text(json.dumps({
        "skills": [{"category": name, "name": name} for name in categories],
    }), encoding="utf-8")
    output = tmp_path / "out.json"

    assert reporter.main(_report_args(shards, output)) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["total_skills"] == 7
    assert report["target_category_counts"] == {"work": 4, "review-required": 2, "unknown": 1}
    assert report["reason_counts"] == {
        "canonical": 1, "declared_migration": 2, "declared_review": 1,
        "legacy_migration": 1, "legacy_review": 1, "unknown": 1,
    }
    assert report["review_examples"] == {
        "review-required": ["pending", "undecided"], "unknown": ["unrecognized"],
    }
