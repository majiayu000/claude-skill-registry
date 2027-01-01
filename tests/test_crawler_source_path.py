"""Parser paths preserve upstream directory identity."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from crawler import SkillParser


class SkillParserSourcePathTests(unittest.TestCase):
    def setUp(self):
        self.parser = SkillParser()

    def parse(self, path, *, named=False):
        body = "# Synthetic Skill\n\nExample metadata, with no actual upstream content."
        if named:
            body = "---\nname: explicit-name\n---\n" + body
        return self.parser.parse(body, "synthetic-owner/tools", path)

    def test_interior_filename_like_components_are_preserved(self):
        for path, expected_path, expected_name in (
            ("skills/SKILL.md/alpha/SKILL.md", "skills/SKILL.md/alpha", "alpha"),
            ("skills/SKILL.md-tools/SKILL.md", "skills/SKILL.md-tools", "skill.md-tools"),
            ("skills/preSKILL.md-post/SKILL.md", "skills/preSKILL.md-post", "preskill.md-post"),
            ("skills/demo/SKILL.md.backup/child/SKILL.md", "skills/demo/SKILL.md.backup/child", "child"),
            ("skills/SKILL.md.backup", "skills/SKILL.md.backup", "skill.md.backup"),
        ):
            with self.subTest(path=path):
                record = self.parse(path)
                self.assertEqual(record["path"], expected_path)
                self.assertEqual(record["name"], expected_name)

    def test_terminal_filename_recognition_is_case_insensitive(self):
        for path, expected_path, expected_name in (
            ("skills/example/skill.md", "skills/example", "example"),
            ("skills/example/Skill.MD", "skills/example", "example"),
            ("skill.md", "", "unknown"),
        ):
            with self.subTest(path=path):
                record = self.parse(path)
                self.assertEqual(record["path"], expected_path)
                self.assertEqual(record["name"], expected_name)

    def test_valid_standard_and_directory_forms_are_preserved(self):
        for path, expected_path, expected_name in (
            ("SKILL.md", "", "unknown"),
            ("", "", "unknown"),
            ("skills/example/SKILL.md", "skills/example", "example"),
            ("skills/example/", "skills/example", "example"),
            ("skills/example", "skills/example", "example"),
        ):
            with self.subTest(path=path):
                record = self.parse(path)
                self.assertEqual(record["path"], expected_path)
                self.assertEqual(record["name"], expected_name)
        explicit = self.parse("skills/SKILL.md-tools/SKILL.md", named=True)
        self.assertEqual(explicit["name"], "explicit-name")
        self.assertEqual(explicit["path"], "skills/SKILL.md-tools")


if __name__ == "__main__":
    unittest.main()
