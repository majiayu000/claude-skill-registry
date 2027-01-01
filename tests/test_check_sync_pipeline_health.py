import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from check_sync_pipeline_health import PipelineHealthInput, validate_pipeline_health  # noqa: E402


def _security_report(total=1, passed=1, failed=0):
    return {
        "scanner": {
            "name": "claude-skill-registry-security-scanner",
            "version": "1.1.0",
            "ruleset_sha256": "a" * 64,
        },
        "generated_at": "2026-05-24T00:00:00Z",
        "total": total,
        "passed": passed,
        "failed": failed,
        "skills": [
            {
                "path": "development/demo/SKILL.md",
                "safe": failed == 0,
                "security_decision": {
                    "id": "b" * 64,
                    "status": "failed" if failed else "passed",
                    "reason": "errors_found" if failed else "no_errors",
                    "scanner": {
                        "name": "claude-skill-registry-security-scanner",
                        "version": "1.1.0",
                        "ruleset_sha256": "a" * 64,
                    },
                    "provenance": {
                        "content_sha256": "c" * 64,
                        "scanned_at": "2026-05-24T00:00:00Z",
                    },
                },
                "issues": [],
            }
        ],
    }


def test_validate_pipeline_health_accepts_successful_steps(tmp_path):
    report_path = tmp_path / "security-report.json"
    report_path.write_text(
        json.dumps(_security_report()),
        encoding="utf-8",
    )

    errors = validate_pipeline_health(
        PipelineHealthInput(
            discovery_outcome="success",
            download_outcome="success",
            security_outcome="success",
            security_report=report_path,
            require_security_report=True,
        )
    )

    assert errors == []


def test_supabase_schema_does_not_grant_anon_direct_stat_writes():
    schema = (ROOT / "supabase" / "schema.sql").read_text(encoding="utf-8")
    migration = (
        ROOT / "supabase" / "migrations" / "20260823000000_tighten_rls.sql"
    ).read_text(encoding="utf-8")

    assert 'CREATE POLICY "Anyone can update stats"' not in schema
    assert "FOR UPDATE USING (true)" not in schema
    assert "CREATE POLICY \"Anyone can insert likes\"" not in schema
    assert "CREATE POLICY \"Anyone can insert comments\"" not in schema
    assert "SET search_path = ''" in schema
    assert "p_device_id" not in schema
    assert "auth.uid()" in schema
    assert "REVOKE ALL ON TABLE public.skill_likes" in migration
    assert "pg_advisory_xact_lock" in migration


def test_validate_pipeline_health_rejects_failed_discovery(tmp_path):
    errors = validate_pipeline_health(
        PipelineHealthInput(
            discovery_outcome="failure",
            download_outcome="success",
            security_outcome="success",
            security_report=tmp_path / "security-report.json",
            require_security_report=False,
        )
    )

    assert errors == ["discovery step failed with outcome=failure"]


def test_validate_pipeline_health_requires_report_when_security_passes(tmp_path):
    errors = validate_pipeline_health(
        PipelineHealthInput(
            discovery_outcome="success",
            download_outcome="success",
            security_outcome="success",
            security_report=tmp_path / "security-report.json",
            require_security_report=True,
        )
    )

    assert errors == [f"required security report is missing: {tmp_path / 'security-report.json'}"]


def test_validate_pipeline_health_rejects_failed_security_report(tmp_path):
    report_path = tmp_path / "security-report.json"
    report_path.write_text(
        json.dumps(_security_report(passed=0, failed=1)),
        encoding="utf-8",
    )

    errors = validate_pipeline_health(
        PipelineHealthInput(
            discovery_outcome="success",
            download_outcome="success",
            security_outcome="success",
            security_report=report_path,
            require_security_report=True,
        )
    )

    assert errors == ["security report contains failed scans: failed=1"]


def test_validate_pipeline_health_rejects_incomplete_path_coverage(tmp_path):
    report_path = tmp_path / "security-report.json"
    report_path.write_text(json.dumps(_security_report()), encoding="utf-8")
    expected_paths = tmp_path / "expected-paths.txt"
    expected_paths.write_text(
        "development/demo/SKILL.md\ndevelopment/second/SKILL.md\n", encoding="utf-8"
    )

    errors = validate_pipeline_health(
        PipelineHealthInput(
            discovery_outcome="success",
            download_outcome="success",
            security_outcome="success",
            security_report=report_path,
            require_security_report=True,
            expected_security_paths=expected_paths,
        )
    )

    assert errors == [
        "security report path coverage mismatch: "
        "missing=['development/second/SKILL.md'], unexpected=[]"
    ]


def test_validate_pipeline_health_allows_empty_scan_when_archive_did_not_change(tmp_path):
    report_path = tmp_path / "security-report.json"
    report_path.write_text(
        json.dumps({**_security_report(total=0, passed=0, failed=0), "skills": []}),
        encoding="utf-8",
    )
    expected_paths = tmp_path / "expected-paths.txt"
    expected_paths.write_text("", encoding="utf-8")

    errors = validate_pipeline_health(
        PipelineHealthInput(
            discovery_outcome="success",
            download_outcome="success",
            security_outcome="success",
            security_report=report_path,
            require_security_report=True,
            expected_security_paths=expected_paths,
        )
    )

    assert errors == []


def test_validate_pipeline_health_rejects_inconsistent_aggregates(tmp_path):
    report_path = tmp_path / "security-report.json"
    report_path.write_text(
        json.dumps(_security_report(total=2, passed=2)), encoding="utf-8"
    )

    errors = validate_pipeline_health(
        PipelineHealthInput(
            discovery_outcome="success",
            download_outcome="success",
            security_outcome="success",
            security_report=report_path,
            require_security_report=True,
        )
    )

    assert errors == ["security report aggregate counts do not match skill decisions"]


def test_validate_pipeline_health_rejects_missing_security_decision(tmp_path):
    report = _security_report()
    del report["skills"][0]["security_decision"]
    report_path = tmp_path / "security-report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")

    errors = validate_pipeline_health(
        PipelineHealthInput(
            discovery_outcome="success",
            download_outcome="success",
            security_outcome="success",
            security_report=report_path,
            require_security_report=True,
        )
    )

    assert errors == ["security report missing security_decision for development/demo/SKILL.md"]


def _full_security_archive(tmp_path):
    skills_dir = tmp_path / "skills"
    skill = skills_dir / "development" / "demo" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: demo\ndescription: Demo.\n---\n", encoding="utf-8")
    report = tmp_path / "security-report.json"
    report.write_text(json.dumps(_security_report()), encoding="utf-8")
    expected = tmp_path / "expected-paths.bin"
    expected.write_bytes(b"development/demo/SKILL.md\0")
    return PipelineHealthInput(
        discovery_outcome="success",
        download_outcome="success",
        security_outcome="success",
        security_report=report,
        require_security_report=True,
        expected_security_paths=expected,
        full_security_skills_dir=skills_dir,
    )


def test_validate_pipeline_health_accepts_unchanged_full_archive(tmp_path):
    pipeline_input = _full_security_archive(tmp_path)
    bundled = pipeline_input.full_security_skills_dir / "development/demo/references/SKILL.md"
    bundled.parent.mkdir()
    bundled.write_text("# Bundled reference\n", encoding="utf-8")
    (bundled.parent.parent / "metadata.json").write_text(
        json.dumps({"bundled_files": ["references/SKILL.md"]}), encoding="utf-8"
    )

    assert validate_pipeline_health(pipeline_input) == []


def test_validate_pipeline_health_rejects_skill_added_after_full_scan(tmp_path):
    pipeline_input = _full_security_archive(tmp_path)
    added = pipeline_input.full_security_skills_dir / "development/new/SKILL.md"
    added.parent.mkdir()
    added.write_text("---\nname: new\ndescription: New.\n---\n", encoding="utf-8")

    assert validate_pipeline_health(pipeline_input) == [
        "security archive path drift: missing=[], unexpected=['development/new/SKILL.md']"
    ]


def test_validate_pipeline_health_rejects_skill_removed_after_full_scan(tmp_path):
    pipeline_input = _full_security_archive(tmp_path)
    (pipeline_input.full_security_skills_dir / "development/demo/SKILL.md").unlink()

    assert validate_pipeline_health(pipeline_input) == [
        "security archive path drift: missing=['development/demo/SKILL.md'], unexpected=[]"
    ]


def test_validate_pipeline_health_rejects_symlink_in_full_archive(tmp_path):
    pipeline_input = _full_security_archive(tmp_path)
    linked = pipeline_input.full_security_skills_dir / "development/linked/SKILL.md"
    linked.parent.mkdir()
    linked.symlink_to(pipeline_input.full_security_skills_dir / "development/demo/SKILL.md")

    errors = validate_pipeline_health(pipeline_input)

    assert len(errors) == 1
    assert "cannot inspect full security archive: security scope contains a symlink:" in errors[0]
    assert "development/linked/SKILL.md" in errors[0]


def test_validate_pipeline_health_identifies_first_repeated_path(tmp_path):
    report = _security_report(total=4, passed=4)
    paths = ["a/SKILL.md", "b/SKILL.md", "a/SKILL.md", "b/SKILL.md"]
    report["skills"] = [dict(report["skills"][0], path=path) for path in paths]
    report_path = tmp_path / "security-report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")

    errors = validate_pipeline_health(
        PipelineHealthInput("success", "success", "success", report_path, True)
    )

    assert errors == ["security report contains duplicate skill path: a/SKILL.md"]


@pytest.mark.parametrize(
    ("section", "field", "value", "diagnostic"),
    [
        ("decision", "id", "", "invalid id or reason"),
        ("decision", "id", "not-a-digest", "invalid id or reason"),
        ("decision", "reason", None, "invalid id or reason"),
        ("decision", "status", [], "invalid status"),
        ("scanner", "name", "", "scanner evidence has invalid values"),
        ("scanner", "version", True, "scanner evidence has invalid values"),
        ("scanner", "ruleset_sha256", "short", "scanner evidence has invalid values"),
        ("provenance", "content_sha256", None, "provenance has invalid values"),
        ("provenance", "content_sha256", "g" * 64, "provenance has invalid values"),
        ("provenance", "scanned_at", "unknown", "provenance has invalid values"),
        ("provenance", "scanned_at", "2026-05-24T00:00:00", "provenance has invalid values"),
        ("provenance", "scanned_at", "2026-02-30T00:00:00Z", "provenance has invalid values"),
    ],
)
def test_validate_pipeline_health_rejects_malformed_evidence_values(
    tmp_path, section, field, value, diagnostic,
):
    report = _security_report()
    decision = report["skills"][0]["security_decision"]
    target = decision if section == "decision" else decision[section]
    target[field] = value
    report_path = tmp_path / "security-report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")

    errors = validate_pipeline_health(
        PipelineHealthInput("success", "success", "success", report_path, True)
    )

    assert len(errors) == 1
    assert diagnostic in errors[0]
    assert "development/demo/SKILL.md" in errors[0]


def test_validate_pipeline_health_accepts_timezone_offset_evidence(tmp_path):
    report = _security_report()
    report["skills"][0]["security_decision"]["provenance"]["scanned_at"] = (
        "2026-05-24T08:00:00+08:00"
    )
    report_path = tmp_path / "security-report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    assert validate_pipeline_health(
        PipelineHealthInput("success", "success", "success", report_path, True)
    ) == []
