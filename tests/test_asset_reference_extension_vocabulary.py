"""Executable-reference and sibling-file classifiers must share extensions."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import audit_skill_assets
from skill_asset_audit import EXEC_EXTENSIONS, classify_files, classify_skill_text


class AssetReferenceExtensionTests(unittest.TestCase):
    def test_executable_reference_vocabulary_matches_file_vocabulary(self):
        for extension in sorted(EXEC_EXTENSIONS):
            for suffix in (extension, extension.upper()):
                path = f"scripts/example{suffix}"
                with self.subTest(path=path):
                    self.assertEqual(classify_files([path])["exec"], 1)
                    self.assertEqual(classify_skill_text(f"See `{path}`."), "EXEC")

    def test_remote_urls_and_non_code_controls_do_not_become_executable(self):
        for path in (
            "https://example.invalid/scripts/example.cjs",
            "https://example.invalid/src/example.JSX",
            "HTTPS://example.invalid/?next=scripts/example.PY",
            "hTtPs://example.invalid/?next=scripts/example.cjs",
            "scripts/example.cjs.map",
            "scripts/example.jsx-template",
            "scripts/example.PY.bak",
            "scripts/example.cjsx",
            "scripts/example.jsxx",
            "scripts/example.json",
            "scripts/example.jſ",
            "scripts/example.pſ1",
        ):
            with self.subTest(path=path):
                self.assertEqual(classify_skill_text(f"See {path}."), "BARE")
        self.assertEqual(classify_skill_text("See references/example.md."), "REF")
        self.assertEqual(classify_skill_text("Follow the instructions below."), "BARE")

    def test_census_and_target_reports_include_code_references(self):
        # Only synthetic/in-memory rows are visible to the reporting functions.
        texts = {
            "/synthetic/a": "See scripts/example.cjs.",
            "/synthetic/b": "See src/example.jsx.",
            "/synthetic/c": "See scripts/example.PY.",
            "/synthetic/d": "See references/example.md.",
            "/synthetic/e": "No additional dependencies.",
        }
        rows = [
            (directory, {"repo": f"synthetic/repo-{index}", "name": f"skill-{index}",
                         "path": f"skills/{index}/SKILL.md", "stars": 100})
            for index, directory in enumerate(texts)
        ]
        output = io.StringIO()
        with (
            patch.object(audit_skill_assets, "_canonical_archive_rows", return_value=rows),
            patch.object(audit_skill_assets, "_read_skill", side_effect=texts.__getitem__),
            redirect_stdout(output),
        ):
            report = audit_skill_assets.run_census("/synthetic")
            audit_skill_assets.run_targets("/synthetic", min_stars=100)

        self.assertEqual(report["total_skills"], 5)
        self.assertEqual(report["buckets"], {"EXEC": 3, "REF": 1, "BARE": 1})
        self.assertEqual(report["bucket_pct"], {"EXEC": 60.0, "REF": 20.0, "BARE": 20.0})
        self.assertEqual(
            [json.loads(line)["name"] for line in output.getvalue().splitlines()],
            ["skill-0", "skill-1", "skill-2"],
        )


if __name__ == "__main__":
    unittest.main()
