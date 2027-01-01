import json
import subprocess
import sys

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_registry_summary  # noqa: E402


def test_build_registry_summary_uses_registry_total_and_plugin_source(tmp_path):
    registry_path = tmp_path / "registry.json"
    plugins_path = tmp_path / "plugins.json"

    registry_path.write_text(
        json.dumps(
            {
                "updated_at": "2026-03-31T00:00:00Z",
                "total_count": 107802,
            }
        ),
        encoding="utf-8",
    )
    plugins_path.write_text(
        json.dumps(
            {
                "plugins": [
                    {"name": "a"},
                    {"name": "b"},
                    {"name": "c"},
                ]
            }
        ),
        encoding="utf-8",
    )

    summary = build_registry_summary.build_registry_summary(registry_path, plugins_path)

    assert summary == {
        "schema_version": 1,
        "registry_updated_at": "2026-03-31T00:00:00Z",
        "total_count": 107802,
        "plugin_count": 3,
    }


def test_write_summary_writes_expected_json(tmp_path):
    output_path = tmp_path / "registry_summary.json"
    summary = {
        "schema_version": 1,
        "registry_updated_at": "2026-03-31T00:00:00Z",
        "total_count": 107802,
        "plugin_count": 3,
    }

    build_registry_summary.write_summary(output_path, summary)

    assert json.loads(output_path.read_text(encoding="utf-8")) == summary


def _run_summary_cli(tmp_path, count):
    registry = tmp_path / "registry.json"
    plugins = tmp_path / "plugins.json"
    output = tmp_path / "registry_summary.json"
    registry.write_text(json.dumps({"total_count": count}), encoding="utf-8")
    plugins.write_text('{"plugins": []}', encoding="utf-8")
    return subprocess.run(
        [
            sys.executable, str(SCRIPTS_DIR / "build_registry_summary.py"),
            "--registry", str(registry), "--plugins", str(plugins), "--output", str(output),
        ],
        capture_output=True,
        text=True,
    )


def test_cli_rejects_invalid_counts_without_replacing_summary(tmp_path):
    output = tmp_path / "registry_summary.json"
    previous = '{"total_count": 5}\n'
    output.write_text(previous, encoding="utf-8")
    for count in (True, False, -1):
        result = _run_summary_cli(tmp_path, count)
        assert result.returncode != 0, f"accepted invalid total_count {count!r}"
        assert "registry total_count is missing or invalid" in result.stderr
        assert output.read_text(encoding="utf-8") == previous


def test_cli_accepts_zero_count(tmp_path):
    result = _run_summary_cli(tmp_path, 0)
    assert result.returncode == 0, result.stderr
    summary = json.loads((tmp_path / "registry_summary.json").read_text(encoding="utf-8"))
    assert type(summary["total_count"]) is int
    assert summary["total_count"] == 0


def test_cli_rejects_unnamed_plugins_without_replacing_summary(tmp_path):
    registry = tmp_path / "registry.json"
    plugins = tmp_path / "plugins.json"
    output = tmp_path / "registry_summary.json"
    registry.write_text('{"total_count": 2}', encoding="utf-8")
    previous = '{"plugin_count": 1}\n'
    output.write_text(previous, encoding="utf-8")

    for bad_plugin in (None, [], {}, {"name": 1}, {"name": "   "}):
        plugins.write_text(json.dumps({"plugins": [{"name": "valid"}, bad_plugin]}), encoding="utf-8")
        with pytest.raises(ValueError, match="plugin at index 1 is missing a valid name"):
            build_registry_summary.load_plugin_count(plugins)
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "build_registry_summary.py"), "--registry",
             str(registry), "--plugins", str(plugins), "--output", str(output)],
            capture_output=True, text=True,
        )
        assert result.returncode != 0, f"counted invalid plugin: {bad_plugin!r}"
        assert "plugin at index 1 is missing a valid name" in result.stderr
        assert output.read_text(encoding="utf-8") == previous


def test_concurrent_summary_writers_publish_their_own_data(tmp_path, monkeypatch):
    output = tmp_path / "registry_summary.json"
    first, second = {"total_count": 11}, {"total_count": 22}
    original_replace = Path.replace
    observed = []

    def interleave(staged, target):
        # Finish a second build after the first has staged, before it publishes.
        if not observed:
            observed.append("first staged")
            build_registry_summary.write_summary(output, second)
            observed.append(json.loads(output.read_text(encoding="utf-8")))
        return original_replace(staged, target)

    monkeypatch.setattr(Path, "replace", interleave)
    build_registry_summary.write_summary(output, first)

    assert observed == ["first staged", second]
    assert json.loads(output.read_text(encoding="utf-8")) == first
    assert list(tmp_path.iterdir()) == [output]
