"""Listed-only metadata must not publish a broken GitHub source ref."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import listed_skills
from validate_sources import Report, validate_file


class ListedSourceRefTests(unittest.TestCase):
    def row(self, **fields):
        return {
            "name": "synthetic-demo",
            "repo": "synthetic-owner/tools",
            "path": "skills/demo/SKILL.md",
            "category": "development",
            "description": "Synthetic upstream-only workflow for testing reference metadata.",
            **fields,
        }

    def source(self, **fields):
        # Import the real loader and validator, but never open a real source file.
        path = Path("/synthetic/sources/listed.json")
        payload = json.dumps({"skills": [self.row(**fields)]})
        scope = (
            patch.object(Path, "exists", return_value=True),
            patch.object(Path, "read_text", return_value=payload),
            patch.object(listed_skills, "load_security_blocklist", return_value={}),
        )
        return path, scope

    def test_invalid_git_refs_fail_loader_and_validation(self):
        for branch in (
            "two words", "main\nnext", "main\tother", "main\x7f", "release..next",
            "release@{1}", "main.lock", ".hidden/main", "/main", "main/",
            "main//next", "main.", "-main", "main?", "main*", "main[",
            "main\\next", "main:next", "a" * 256, "", " main", "main ", None, 1,
        ):
            with self.subTest(branch=branch):
                path, scope = self.source(branch=branch)
                with scope[0], scope[1], scope[2]:
                    with self.assertRaisesRegex(ValueError, r"\.branch"):
                        listed_skills.load_listed_skills(path.parent)
                    report = Report()
                    validate_file(path, report)
                    self.assertEqual(report.skills_scanned, 0)
                    self.assertEqual(len(report.errors), 1)
                    self.assertEqual(report.errors[0].code, "E_LISTED")

    def test_valid_refs_round_trip_in_encoded_source_url(self):
        for branch in ("main", "release/v2", "release#1", "release%20", "中文", "@",
                       "a" * 40, "DEADBEEF" * 5):
            with self.subTest(branch=branch):
                path, scope = self.source(branch=branch)
                with scope[0], scope[1], scope[2]:
                    [row] = listed_skills.load_listed_skills(path.parent)
                    self.assertEqual(row["branch"], branch)
                    self.assertEqual(
                        row["source_url"],
                        f"https://github.com/synthetic-owner/tools/blob/{quote(branch, safe='')}/skills/demo/SKILL.md",
                    )
                    report = Report()
                    validate_file(path, report)
                    self.assertEqual(report.skills_scanned, 1)
                    self.assertEqual(report.errors, [])

    def test_omitted_branch_still_defaults_to_main(self):
        path, scope = self.source()
        with scope[0], scope[1], scope[2]:
            [row] = listed_skills.load_listed_skills(path.parent)
        self.assertEqual(row["branch"], "main")


if __name__ == "__main__":
    unittest.main()
