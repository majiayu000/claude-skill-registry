"""Directory case conflicts in the registry's category/skill layout."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from check_case_conflicts import find_case_conflicts  # noqa: E402


class DirectoryCaseConflictTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def add_dirs(self, *paths):
        for path in paths:
            (self.root / path).mkdir(parents=True, exist_ok=True)

    def require_case_sensitive_tree(self):
        self.add_dirs(".probe")
        if (self.root / ".PROBE").exists():
            self.skipTest("fixture needs a case-sensitive filesystem")

    def test_category_conflict_even_when_children_are_distinct(self):
        self.require_case_sensitive_tree()
        self.add_dirs("data/one", "Data/two")
        self.assertEqual(find_case_conflicts(self.root), {"data": ["Data", "data"]})

    def test_cli_shows_category_and_full_skill_path_collisions(self):
        self.require_case_sensitive_tree()
        self.add_dirs("data/reader", "Data/Reader")
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "check_case_conflicts.py"), "--skills-dir", str(self.root)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Found 2 case conflict(s)", result.stdout)
        for path in ("Data", "data", "Data/Reader", "data/reader"):
            self.assertIn(f"    - {path}\n", result.stdout)

    def test_existing_sibling_conflicts_still_report_both_original_paths(self):
        self.require_case_sensitive_tree()
        self.add_dirs("docs/tool", "docs/Tool")
        self.assertEqual(find_case_conflicts(self.root), {"docs/tool": ["docs/Tool", "docs/tool"]})

    def test_unicode_category_collision_matches_strict_archive_preflight(self):
        self.require_case_sensitive_tree()
        self.add_dirs("Straße/one", "STRASSE/two")
        self.assertEqual(find_case_conflicts(self.root), {"strasse": ["STRASSE", "Straße"]})

    def test_unicode_skill_collision_preserves_paths_and_category_scope(self):
        self.require_case_sensitive_tree()
        self.add_dirs("data/ος", "data/οσ", "docs/ος")
        self.assertEqual(find_case_conflicts(self.root), {"data/οσ": ["data/ος", "data/οσ"]})

    def test_distinct_categories_with_shared_child_names_stay_clean(self):
        self.add_dirs("docs/tool", "data/tool", ".hidden/Tool", ".hidden/tool")
        self.assertEqual(find_case_conflicts(self.root), {})
