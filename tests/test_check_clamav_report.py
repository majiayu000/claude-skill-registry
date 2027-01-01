from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest


def _load_module():
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    return importlib.import_module("check_clamav_report")


SIGNATURE = "Img.Phishing.SvgJsPhishing-10044283-0"


def _write_report(path: Path, *findings: str) -> None:
    lines = [
        "-------------------------------------------------------------------------------",
        *findings,
        "",
        "----------- SCAN SUMMARY -----------",
        "Known viruses: 3628071",
        f"Infected files: {len(findings)}",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_exceptions(path: Path, *entries: dict) -> None:
    path.write_text(json.dumps({"exceptions": list(entries)}, indent=2), encoding="utf-8")


def _run(module, tmp_path: Path, monkeypatch, report: Path, exceptions: Path) -> int:
    monkeypatch.setattr(
        sys,
        "argv",
        ["check_clamav_report.py", "--report", str(report), "--exceptions", str(exceptions)],
    )
    return module.main()


def test_clean_report_passes(tmp_path, monkeypatch, capsys):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    _write_report(report)
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(exceptions)

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 0
    assert "0 total" in capsys.readouterr().out


def test_reviewed_finding_passes_and_reports_its_reason(tmp_path, monkeypatch, capsys):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    _write_report(report, f"skills/devops/web-xss-stored/SKILL.md: {SIGNATURE} FOUND")
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(
        exceptions,
        {
            "path": "skills/devops/web-xss-stored/SKILL.md",
            "signature": SIGNATURE,
            "reason": "Quoted XSS payloads in a pentest teaching note.",
        },
    )

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 0
    output = capsys.readouterr().out
    assert "Reviewed ClamAV exception" in output
    assert "Quoted XSS payloads in a pentest teaching note." in output


def test_unreviewed_finding_fails_and_names_the_file(tmp_path, monkeypatch, capsys):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    _write_report(report, "skills/other/dropper/SKILL.md: Win.Trojan.Agent-1 FOUND")
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(exceptions)

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 1
    output = capsys.readouterr().out
    assert "Unreviewed ClamAV finding: skills/other/dropper/SKILL.md: Win.Trojan.Agent-1" in output


@pytest.mark.parametrize(
    "exception_path",
    ["skills/devops/web-xss-stored/SKILL.md", "skills/devops/web-xss-stored*/SKILL.md"],
)
def test_new_signature_on_a_reviewed_path_still_fails(tmp_path, monkeypatch, exception_path):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    _write_report(report, "skills/devops/web-xss-stored/SKILL.md: Win.Trojan.Agent-1 FOUND")
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(
        exceptions,
        {
            "path": exception_path,
            "signature": SIGNATURE,
            "reason": "Quoted XSS payloads in a pentest teaching note.",
        },
    )

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 1


@pytest.mark.parametrize("directory", ["web-xss-stored", "web-xss-stored-ajtazer-heckit"])
def test_exception_paths_accept_globs_for_renamed_archive_directories(tmp_path, monkeypatch, directory):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    _write_report(
        report,
        f"skills/devops/{directory}/SKILL.md: {SIGNATURE} FOUND",
    )
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(
        exceptions,
        {
            "path": "skills/devops/web-xss-stored*/SKILL.md",
            "signature": SIGNATURE,
            "reason": "Quoted XSS payloads in a pentest teaching note.",
        },
    )

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 0


@pytest.mark.parametrize(
    "finding_path",
    [
        "skills/devops/web-xss-stored/evil/SKILL.md",
        "skills/devops/web-xss-stored/a/b/SKILL.md",
        "skills/devops/web-xss-stored-x/nested/SKILL.md",
        "prefix/skills/devops/web-xss-stored/SKILL.md",
        "/skills/devops/web-xss-stored/SKILL.md",
    ],
)
def test_exception_globs_do_not_excuse_other_path_depths(tmp_path, monkeypatch, capsys, finding_path):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    _write_report(report, f"{finding_path}: {SIGNATURE} FOUND")
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(
        exceptions,
        {
            "path": "skills/devops/web-xss-stored*/SKILL.md",
            "signature": SIGNATURE,
            "reason": "Quoted XSS payloads in a pentest teaching note.",
        },
    )

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 1
    output = capsys.readouterr().out
    assert f"Unreviewed ClamAV finding: {finding_path}: {SIGNATURE}" in output
    assert "1 total, 0 reviewed, 1 unreviewed" in output


@pytest.mark.parametrize(
    "exception_path",
    [
        "skills/devops/**/SKILL.md",
        "skills/devops/web-xss-stored**/SKILL.md",
        "skills/**/web-xss-stored/SKILL.md",
    ],
)
def test_recursive_exception_globs_fail_closed(tmp_path, monkeypatch, capsys, exception_path):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    _write_report(report, f"skills/devops/web-xss-stored/SKILL.md: {SIGNATURE} FOUND")
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(
        exceptions,
        {"path": exception_path, "signature": SIGNATURE, "reason": "reviewed fixture"},
    )

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 1
    output = capsys.readouterr().out
    assert "Unusable ClamAV exception list" in output
    assert "recursive ** globs are not supported" in output


def test_missing_report_fails_closed(tmp_path, monkeypatch, capsys):
    module = _load_module()
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(exceptions)

    assert _run(module, tmp_path, monkeypatch, tmp_path / "absent.txt", exceptions) == 1
    assert "ClamAV report is missing" in capsys.readouterr().out


def test_exception_entry_without_a_reason_fails_closed(tmp_path, monkeypatch, capsys):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    _write_report(report, f"skills/devops/web-xss-stored/SKILL.md: {SIGNATURE} FOUND")
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(
        exceptions,
        {"path": "skills/devops/web-xss-stored/SKILL.md", "signature": SIGNATURE},
    )

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 1
    assert "Unusable ClamAV exception list" in capsys.readouterr().out


def test_repository_exception_list_is_usable(tmp_path, monkeypatch):
    module = _load_module()
    exceptions = Path(__file__).resolve().parents[1] / module.DEFAULT_EXCEPTIONS
    entries = module.load_exceptions(exceptions)

    assert entries
    finding = module.Finding("skills/devops/web-xss-stored/SKILL.md", SIGNATURE)
    assert module.matching_exception(finding, entries) is not None


@pytest.mark.parametrize(
    "report_text",
    [
        "----------- SCAN SUMMARY -----------\nInfected files: 1\n",
        "----------- SCAN SUMMARY -----------\n",
        "----------- SCAN SUMMARY -----------\nInfected files: unknown\n",
        "Infected files: 0\nInfected files: 0\n",
        "skills/dev/demo/SKILL.md: Fixture.One FOUND\nInfected files: 0\n",
        "skills/dev/demo/SKILL.md: Fixture.One FOUND\n"
        "skills/dev/second/SKILL.md: Fixture.One FOUND\nInfected files: 1\n",
    ],
)
def test_incomplete_report_never_passes_review(tmp_path, monkeypatch, capsys, report_text):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    report.write_text(report_text, encoding="utf-8")
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(
        exceptions,
        {"path": "skills/dev/*/SKILL.md", "signature": "Fixture.One", "reason": "fixture"},
    )

    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 1
    assert "Unusable ClamAV report" in capsys.readouterr().out


def test_summary_counts_files_not_signatures(tmp_path, monkeypatch, capsys):
    module = _load_module()
    report = tmp_path / "clamav-report.txt"
    report.write_text(
        "skills/dev/demo/SKILL.md: Fixture.One FOUND\n"
        "skills/dev/demo/SKILL.md: Fixture.Two FOUND\n"
        "----------- SCAN SUMMARY -----------\nInfected files: 1\n",
        encoding="utf-8",
    )
    exceptions = tmp_path / "clamav-exceptions.json"
    _write_exceptions(
        exceptions,
        {"path": "skills/dev/demo/SKILL.md", "signature": "Fixture.One", "reason": "fixture"},
        {"path": "skills/dev/demo/SKILL.md", "signature": "Fixture.Two", "reason": "fixture"},
    )
    assert _run(module, tmp_path, monkeypatch, report, exceptions) == 0
    assert "2 total, 2 reviewed, 0 unreviewed" in capsys.readouterr().out
