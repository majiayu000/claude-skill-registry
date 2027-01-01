#!/usr/bin/env python3
"""Reject incomplete ClamAV reports or findings that are not reviewed exceptions."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

DEFAULT_EXCEPTIONS = "security/clamav-exceptions.json"
FINDING_PATTERN = re.compile(r"^(?P<path>.+): (?P<signature>\S+) FOUND$")
INFECTED_COUNT_PATTERN = re.compile(r"^Infected files:\s*([0-9]+)$")


@dataclass(frozen=True)
class Finding:
    path: str
    signature: str


def parse_findings(report_text: str) -> list[Finding]:
    findings: list[Finding] = []
    for line in report_text.splitlines():
        match = FINDING_PATTERN.match(line.strip())
        if match:
            findings.append(Finding(match.group("path"), match.group("signature")))
    return findings


def validate_finding_count(report_text: str, findings: list[Finding]) -> None:
    summary_lines = [
        line.strip() for line in report_text.splitlines()
        if line.strip().startswith("Infected files:")
    ]
    if len(summary_lines) != 1:
        raise ValueError("expected exactly one Infected files count in the scan summary")
    match = INFECTED_COUNT_PATTERN.fullmatch(summary_lines[0])
    if match is None:
        raise ValueError("invalid Infected files count in the scan summary")

    infected = int(match.group(1))
    # Several signatures can identify the same file; the summary counts files.
    found_paths = len({finding.path for finding in findings})
    if infected != found_paths:
        raise ValueError(
            f"scan summary reports {infected} infected file(s), "
            f"but parsed findings cover {found_paths}"
        )


def load_exceptions(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    exceptions = payload.get("exceptions")
    if not isinstance(exceptions, list):
        raise ValueError(f"{path} must provide an exceptions array")
    for entry in exceptions:
        missing = (
            not isinstance(entry, dict)
            or not entry.get("path")
            or not entry.get("signature")
            or not entry.get("reason")
        )
        if missing:
            raise ValueError(f"{path} entries need path, signature and reason: {entry!r}")
        if "**" in entry["path"]:
            raise ValueError(f"{path} recursive ** globs are not supported: {entry['path']}")
    return exceptions


def matching_exception(finding: Finding, exceptions: list[dict]) -> dict | None:
    """Return the reviewed exception covering this finding, if any.

    A finding is only excused by an exact signature match, so a new signature on an
    already reviewed path still fails the scan. Match the entire path one segment
    at a time so globs cannot cover additional directories.
    """
    path_parts = finding.path.split("/")
    for entry in exceptions:
        if entry["signature"] != finding.signature:
            continue
        pattern_parts = entry["path"].split("/")
        if len(path_parts) == len(pattern_parts) and all(
            fnmatch(part, pattern) for part, pattern in zip(path_parts, pattern_parts, strict=True)
        ):
            return entry
    return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report",
        default="clamav-report.txt",
        help="clamscan log file to triage.",
    )
    parser.add_argument(
        "--exceptions",
        default=DEFAULT_EXCEPTIONS,
        help="JSON file listing reviewed path/signature exceptions.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    report_path = Path(args.report)
    if not report_path.is_file():
        print(f"ClamAV report is missing: {report_path}")
        return 1
    try:
        exceptions = load_exceptions(Path(args.exceptions))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Unusable ClamAV exception list: {error}")
        return 1

    report_text = report_path.read_text(encoding="utf-8", errors="replace")
    findings = parse_findings(report_text)
    try:
        validate_finding_count(report_text, findings)
    except ValueError as error:
        print(f"Unusable ClamAV report: {error}")
        return 1
    reviewed: list[tuple[Finding, dict]] = []
    unreviewed: list[Finding] = []
    for finding in findings:
        entry = matching_exception(finding, exceptions)
        if entry is None:
            unreviewed.append(finding)
        else:
            reviewed.append((finding, entry))

    for finding, entry in reviewed:
        print(f"Reviewed ClamAV exception: {finding.path}: {finding.signature} ({entry['reason']})")
    for finding in unreviewed:
        print(f"Unreviewed ClamAV finding: {finding.path}: {finding.signature}")
    print(
        f"ClamAV findings: {len(findings)} total, "
        f"{len(reviewed)} reviewed, {len(unreviewed)} unreviewed"
    )
    return 1 if unreviewed else 0


if __name__ == "__main__":
    raise SystemExit(main())
