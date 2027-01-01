#!/usr/bin/env python3
"""
Check generated artifact sizes before publish.

GitHub rejects files above 100 MiB. This guard fails earlier so the publish
pipeline stops with a clear diagnosis instead of failing during git push.
"""

from __future__ import annotations

import argparse
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_WARN_MIB = 80
DEFAULT_FAIL_MIB = 90
DEFAULT_INCLUDES = ("registry.json", "registry-shards", "docs")
IGNORED_DIR_NAMES = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "htmlcov",
}


@dataclass(frozen=True)
class FileSizeRecord:
    path: Path
    size_bytes: int
    status: str


@dataclass(frozen=True)
class SizeCheckResult:
    records: list[FileSizeRecord]
    warn_bytes: int
    fail_bytes: int

    @property
    def warnings(self) -> list[FileSizeRecord]:
        return [record for record in self.records if record.status == "warning"]

    @property
    def failures(self) -> list[FileSizeRecord]:
        return [record for record in self.records if record.status == "failure"]


def mib_to_bytes(value: float) -> int:
    return int(value * 1024 * 1024)


def is_ignored(path: Path) -> bool:
    return any(part in IGNORED_DIR_NAMES for part in path.parts)


def iter_files(path: Path, root: Path) -> list[Path]:
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return []  # A future shard directory need not exist yet.
    if is_ignored(path.relative_to(root)):
        return []
    if stat.S_ISREG(mode):
        return [path]
    if not stat.S_ISDIR(mode):
        return []

    files: list[Path] = []
    pending = [path]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name in IGNORED_DIR_NAMES:
                    continue
                child = directory / entry.name
                if entry.is_dir(follow_symlinks=False):
                    pending.append(child)
                elif entry.is_file():
                    files.append(child)
    return files


def classify_size(size_bytes: int, warn_bytes: int, fail_bytes: int) -> str:
    if size_bytes >= fail_bytes:
        return "failure"
    if size_bytes >= warn_bytes:
        return "warning"
    return "ok"


def scan_generated_files(
    root: Path,
    includes: list[str],
    warn_bytes: int,
    fail_bytes: int,
) -> SizeCheckResult:
    if warn_bytes >= fail_bytes:
        raise ValueError("warn threshold must be lower than fail threshold")

    root = root.resolve()
    records: list[FileSizeRecord] = []
    seen: set[Path] = set()
    for include in includes:
        include_path = (root / include).resolve()
        for file_path in iter_files(include_path, root):
            if file_path in seen:
                continue
            seen.add(file_path)
            size_bytes = file_path.stat().st_size
            records.append(
                FileSizeRecord(
                    path=file_path.relative_to(root),
                    size_bytes=size_bytes,
                    status=classify_size(size_bytes, warn_bytes, fail_bytes),
                )
            )

    records.sort(key=lambda record: record.size_bytes, reverse=True)
    return SizeCheckResult(records=records, warn_bytes=warn_bytes, fail_bytes=fail_bytes)


def format_bytes(size_bytes: int) -> str:
    return f"{size_bytes / 1024 / 1024:.2f} MiB"


def print_report(result: SizeCheckResult, limit: int) -> None:
    print(
        "Generated artifact size check "
        f"(warn={format_bytes(result.warn_bytes)}, fail={format_bytes(result.fail_bytes)})"
    )
    if not result.records:
        print("No generated files found for the configured include paths.")
        return

    print("Largest generated files:")
    for record in result.records[:limit]:
        print(f"- {record.status:7} {format_bytes(record.size_bytes):>10} {record.path}")

    if result.warnings:
        print(f"Warnings: {len(result.warnings)} file(s) at or above warning threshold.")
    if result.failures:
        print(f"Failures: {len(result.failures)} file(s) at or above failure threshold.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check generated artifact file sizes")
    parser.add_argument("--root", default=".", help="Repository root or generated artifact root")
    parser.add_argument("--warn-mib", type=float, default=DEFAULT_WARN_MIB)
    parser.add_argument("--fail-mib", type=float, default=DEFAULT_FAIL_MIB)
    parser.add_argument(
        "--include",
        action="append",
        default=None,
        help="Generated file or directory to scan, relative to --root. Can be repeated.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Number of largest files to print.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"Generated artifact root is not a directory: {root}", file=sys.stderr)
        return 2
    includes = args.include if args.include is not None else list(DEFAULT_INCLUDES)
    try:
        result = scan_generated_files(
            root=root,
            includes=includes,
            warn_bytes=mib_to_bytes(args.warn_mib),
            fail_bytes=mib_to_bytes(args.fail_mib),
        )
    except OSError as exc:
        print(f"Cannot complete generated artifact size check: {exc}", file=sys.stderr)
        return 2
    print_report(result, args.limit)
    return 1 if result.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
