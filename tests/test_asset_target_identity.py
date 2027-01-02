"""Regression tests for the public asset-audit targets JSONL command."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import audit_skill_assets as audit  # noqa: E402


class TestAssetTargetIdentity(unittest.TestCase):
    def targets(self, *rows):
        inventory = [
            (f"archive/testing/{i}", {"repo": "fixture/tools", "stars": 150, **row})
            for i, row in enumerate(rows)
        ]
        output = io.StringIO()
        with (
            patch.object(audit, "_canonical_archive_rows", return_value=inventory),
            patch.object(audit, "_read_skill", return_value="Run scripts/demo.py."),
            patch.object(sys, "argv", ["audit_skill_assets.py", "targets", "archive", "100"]),
            redirect_stdout(output),
        ):
            audit.main()
        return [
            (row["name"], row["dir"])
            for row in map(json.loads, output.getvalue().splitlines())
        ]

    def test_directory_form_siblings_are_distinct(self):
        self.assertEqual(
            self.targets({"name": "A", "path": "skills/a"}, {"name": "B", "path": "skills/b"}),
            [("A", "skills/a"), ("B", "skills/b")],
        )

    def test_github_path_siblings_are_not_root(self):
        self.assertEqual(
            self.targets(
                {"name": "A", "github_path": "skills/a"},
                {"name": "B", "github_path": "skills/b"},
            ),
            [("A", "skills/a"), ("B", "skills/b")],
        )

    def test_equivalent_aliases_are_one_target(self):
        self.assertEqual(
            self.targets(
                {"name": "A", "path": "skills/a/SKILL.md", "github_path": "skills/a"},
                {"name": "Alias", "repo": "Fixture/Tools", "path": "skills/a"},
            ),
            [("A", "skills/a")],
        )

    def test_explicit_root_and_legacy_name_fallback(self):
        self.assertEqual(
            self.targets(
                {"name": "Root", "github_path": ""},
                {"name": "Root copy", "path": "SKILL.md"},
                {"name": "Old A"},
                {"name": "Old B", "path": ""},
                {"name": "Old A"},
                {"name": "Low", "path": "skills/low", "stars": 99},
            ),
            [("Root", ""), ("Old A", ""), ("Old B", "")],
        )

    def test_contradictory_aliases_are_not_guessed(self):
        with self.assertRaisesRegex(ValueError, "conflicting_source_path_aliases"):
            self.targets({"name": "A", "path": "skills/a", "github_path": "skills/b"})

    def test_explicit_skill_files_and_root_still_work(self):
        self.assertEqual(
            self.targets(
                {"name": "A", "path": "skills/a/SKILL.md"},
                {"name": "Root", "path": "SKILL.md"},
            ),
            [("A", "skills/a"), ("Root", "")],
        )
