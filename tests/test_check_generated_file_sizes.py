import errno
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_generated_file_sizes  # noqa: E402


def write_bytes(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def test_scan_generated_files_accepts_files_below_warning_threshold(tmp_path):
    write_bytes(tmp_path / "registry.json", 10)
    write_bytes(tmp_path / "docs" / "search-index.json", 20)

    result = check_generated_file_sizes.scan_generated_files(
        root=tmp_path,
        includes=["registry.json", "docs"],
        warn_bytes=100,
        fail_bytes=200,
    )

    assert [record.status for record in result.records] == ["ok", "ok"]
    assert result.warnings == []
    assert result.failures == []


def test_scan_generated_files_warns_without_failing(tmp_path):
    write_bytes(tmp_path / "docs" / "categories" / "other.json", 120)

    result = check_generated_file_sizes.scan_generated_files(
        root=tmp_path,
        includes=["docs"],
        warn_bytes=100,
        fail_bytes=200,
    )

    assert len(result.warnings) == 1
    assert result.warnings[0].path == Path("docs/categories/other.json")
    assert result.failures == []


def test_scan_generated_files_fails_at_failure_threshold(tmp_path):
    write_bytes(tmp_path / "registry.json", 200)

    result = check_generated_file_sizes.scan_generated_files(
        root=tmp_path,
        includes=["registry.json"],
        warn_bytes=100,
        fail_bytes=200,
    )

    assert len(result.failures) == 1
    assert result.failures[0].path == Path("registry.json")


def test_scan_generated_files_skips_missing_future_shard_paths(tmp_path):
    write_bytes(tmp_path / "registry.json", 10)

    result = check_generated_file_sizes.scan_generated_files(
        root=tmp_path,
        includes=["registry.json", "registry-shards"],
        warn_bytes=100,
        fail_bytes=200,
    )

    assert [record.path for record in result.records] == [Path("registry.json")]


def test_scan_generated_files_ignores_cache_and_git_directories(tmp_path):
    write_bytes(tmp_path / "docs" / "visible.json", 10)
    write_bytes(tmp_path / ".git" / "objects" / "large", 500)
    write_bytes(tmp_path / "docs" / "__pycache__" / "large.pyc", 500)

    result = check_generated_file_sizes.scan_generated_files(
        root=tmp_path,
        includes=["."],
        warn_bytes=100,
        fail_bytes=200,
    )

    assert [record.path for record in result.records] == [Path("docs/visible.json")]


def test_main_returns_failure_when_any_file_exceeds_limit(tmp_path, monkeypatch, capsys):
    write_bytes(tmp_path / "registry.json", 200)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_generated_file_sizes.py",
            "--root",
            str(tmp_path),
            "--include",
            "registry.json",
            "--warn-mib",
            "0.0001",
            "--fail-mib",
            "0.00015",
        ],
    )

    exit_code = check_generated_file_sizes.main()

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "Failures: 1 file(s)" in captured.out


@pytest.mark.parametrize("file_exists", [False, True], ids=["missing", "regular-file"])
def test_main_rejects_invalid_scan_root(tmp_path, monkeypatch, capsys, file_exists):
    root = tmp_path / "publish"
    if file_exists:
        root.write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["check_generated_file_sizes.py", "--root", str(root)])

    assert check_generated_file_sizes.main() == 2
    captured = capsys.readouterr()
    assert str(root) in captured.err
    assert "not a directory" in captured.err
    assert "No generated files" not in captured.out


def test_main_scans_checkout_beneath_ignored_ancestor(tmp_path, monkeypatch, capsys):
    root = tmp_path / ".pytest_cache" / "publish"
    write_bytes(root / "registry.json", 200)
    write_bytes(root / "docs" / "search-index.json", 200)
    write_bytes(root / "docs" / "__pycache__" / "ignored.pyc", 200)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_generated_file_sizes.py",
            "--root",
            str(root),
            "--warn-mib",
            "0.0001",
            "--fail-mib",
            "0.00015",
        ],
    )

    assert check_generated_file_sizes.main() == 1
    output = capsys.readouterr().out
    assert "Failures: 2 file(s)" in output
    assert "registry.json" in output
    assert str(Path("docs/search-index.json")) in output
    assert "ignored.pyc" not in output


def test_main_counts_each_path_once_across_overlapping_includes(tmp_path, monkeypatch, capsys):
    write_bytes(tmp_path / "docs" / "categories" / "large.json", 200)
    write_bytes(tmp_path / "docs" / "warning.json", 120)
    write_bytes(tmp_path / "other" / "warning.json", 120)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_generated_file_sizes.py", "--root", str(tmp_path),
            "--include", "docs", "--include", "docs/categories",
            "--include", "docs/categories/large.json", "--include", "docs",
            "--include", "other", "--warn-mib", "0.0001", "--fail-mib", "0.00015",
        ],
    )

    assert check_generated_file_sizes.main() == 1
    output = capsys.readouterr().out
    assert "Failures: 1 file(s)" in output
    assert "Warnings: 2 file(s)" in output
    for path in ["docs/categories/large.json", "docs/warning.json", "other/warning.json"]:
        assert output.count(str(Path(path))) == 1


@pytest.mark.parametrize(("entry", "error"), [
    ("docs", errno.EACCES), ("docs/parts", errno.EACCES),
    ("docs/parts", errno.EIO), ("docs/__pycache__", errno.EACCES),
])
def test_main_requires_complete_traversal(tmp_path, monkeypatch, capsys, entry, error):
    write_bytes(tmp_path / "docs" / "parts" / "oversize.json", 200)
    write_bytes(tmp_path / "docs" / "__pycache__" / "ignored.bin", 200)
    blocked = tmp_path / entry
    scandir = os.scandir

    def checked_scandir(path):
        if Path(path) == blocked:
            raise OSError(error, os.strerror(error), str(blocked))
        return scandir(path)

    monkeypatch.setattr(os, "scandir", checked_scandir)
    monkeypatch.setattr(sys, "argv", [
        "check_generated_file_sizes.py", "--root", str(tmp_path), "--include", "docs",
        "--warn-mib", "0.0001", "--fail-mib", "0.00015",
    ])

    status = check_generated_file_sizes.main()
    captured = capsys.readouterr()
    if entry.endswith("__pycache__"):
        assert status == 1
        assert "Failures: 1 file(s)" in captured.out
        assert captured.err == ""
    else:
        assert status == 2
        assert str(blocked) in captured.err
        assert "Largest generated files" not in captured.out
        assert "No generated files" not in captured.out
