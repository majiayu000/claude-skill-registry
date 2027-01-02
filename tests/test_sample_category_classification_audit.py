from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path


def _load_module():
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    return importlib.import_module("sample_category_classification_audit")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def test_parse_args_status_replaces_default_ok():
    sampler = _load_module()

    args = sampler.parse_args(
        [
            "--workset-jsonl",
            "workset.jsonl",
            "--classification-jsonl",
            "classification.jsonl",
            "--status",
            "api_error",
        ]
    )

    assert args.status == ["api_error"]


def test_builds_deterministic_sample_with_input_context(tmp_path):
    sampler = _load_module()
    workset = tmp_path / "workset.jsonl"
    classification = tmp_path / "classification.jsonl"
    _write_jsonl(
        workset,
        [
            {
                "path": "other/a/SKILL.md",
                "description": "A development helper",
                "content_excerpt": "Use for coding.",
                "semantic_sources": {"name": "frontmatter"},
            },
            {
                "path": "other/b/SKILL.md",
                "description": "A document helper",
                "content_excerpt": "Use for docs.",
                "semantic_sources": {"description": "body"},
            },
        ],
    )
    _write_jsonl(
        classification,
        [
            {
                "path": "other/a/SKILL.md",
                "name": "a",
                "current_category": "other",
                "llm_category": "development",
                "confidence": 0.95,
                "status": "ok",
                "reason": "code",
                "evidence": ["coding"],
                "source_sha256": "source-a",
            },
            {
                "path": "other/b/SKILL.md",
                "name": "b",
                "current_category": "other",
                "llm_category": "documents",
                "confidence": 0.5,
                "status": "ok",
                "reason": "docs",
                "evidence": ["document"],
            },
        ],
    )

    report = sampler.build_report(
        workset_jsonl=workset,
        classification_jsonl=classification,
        output_sample_size=5,
        seed="fixed",
        statuses={"ok"},
        min_confidence=0.9,
    )

    assert report["summary"]["classification_row_count"] == 2
    assert report["summary"]["candidate_count"] == 1
    assert report["summary"]["sample_count"] == 1
    assert report["samples"][0]["path"] == "other/a/SKILL.md"
    assert report["samples"][0]["source_sha256"] == "source-a"
    assert report["samples"][0]["description"] == "A development helper"


def test_cli_refuses_mismatched_workset_evidence_before_replacing_report(tmp_path):
    from unittest import TestCase

    sampler = _load_module()
    workset = tmp_path / "workset.jsonl"
    classification = tmp_path / "classification.jsonl"
    output = tmp_path / "report.json"
    args = [
        "--workset-jsonl", str(workset), "--classification-jsonl", str(classification),
        "--output", str(output),
    ]
    digests = dict(source_sha256="1" * 64, metadata_sha256="2" * 64, semantic_text_sha256="3" * 64)
    path = "other/a/SKILL.md"
    _write_jsonl(workset, [{"path": path, "content_excerpt": "Current excerpt", **digests}])
    classified = {"path": path, "status": "ok", "llm_category": "development", **digests}
    _write_jsonl(classification, [classified])
    assert sampler.main(args) == 0
    original = output.read_text(encoding="utf-8")
    assert json.loads(original)["samples"][0]["content_excerpt"] == "Current excerpt"

    for field in digests:
        _write_jsonl(classification, [{**classified, field: "f" * 64}])
        with TestCase().assertRaisesRegex(ValueError, f"{field} mismatch for {path}"):
            sampler.main(args)
        assert output.read_text(encoding="utf-8") == original
