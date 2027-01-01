"""Verify that generated source links preserve raw Git ref and path bytes."""

import sys
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import utils


class SourceUrlEncodingTests(unittest.TestCase):
    def test_raw_git_paths_round_trip_without_fragment_or_query(self):
        for path, expected_path in (
            ("skills/guide#draft", "skills/guide#draft/SKILL.md"),
            ("skills/100%20-ready/SKILL.md", "skills/100%20-ready/SKILL.md"),
            ("skills/中文 说明/SKILL.md", "skills/中文 说明/SKILL.md"),
            ("skills/file#notes.md", "skills/file#notes.md"),
        ):
            with self.subTest(path=path):
                url = utils.build_source_url("owner/repo", path)
                self.assertTrue(url.isascii())
                parsed = urlsplit(url)
                self.assertEqual(parsed.netloc, "github.com")
                self.assertEqual(parsed.fragment, "")
                self.assertEqual(parsed.query, "")
                self.assertEqual(unquote(parsed.path), "/owner/repo/blob/main/" + expected_path)

    def test_ref_is_one_encoded_component(self):
        for branch in ("release/v2", "release#1", "release%20", "测试分支"):
            with self.subTest(branch=branch):
                parsed = urlsplit(utils.build_source_url("owner/repo", "skills/demo", branch))
                self.assertEqual(parsed.fragment, "")
                self.assertEqual(parsed.query, "")
                _, owner, repo, kind, ref, path = parsed.path.split("/", 5)
                self.assertEqual((owner, repo, kind), ("owner", "repo", "blob"))
                self.assertEqual(unquote(ref), branch)
                self.assertEqual(unquote(path), "skills/demo/SKILL.md")
                self.assertTrue(parsed.path.isascii())

    def test_generated_legal_attribution_has_exact_source_link(self):
        metadata = utils.build_legal_metadata(
            repo="owner/repo", path="skills/name#1", branch="release/v2", license_name="MIT",
        )
        expected = "https://github.com/owner/repo/blob/release%2Fv2/skills/name%231/SKILL.md"
        self.assertEqual(metadata["source_url"], expected)
        self.assertTrue(metadata["copyright"].endswith(expected))
        self.assertEqual(metadata["distribution"], "compatible")

    def test_simple_legacy_inputs_and_supplied_urls_are_preserved(self):
        self.assertEqual(utils.build_source_url("owner/repo"), "https://github.com/owner/repo")
        self.assertEqual(utils.build_source_url("owner/repo", "skills/demo", "develop"),
                         "https://github.com/owner/repo/blob/develop/skills/demo/SKILL.md")
        self.assertEqual(utils.build_source_url(), "")
        external = "https://example.invalid/a%20b.md?download=1#source"
        self.assertEqual(utils.build_source_url("owner/repo", external), external)
        self.assertEqual(utils.build_legal_metadata(repo="owner/repo", source_url=external)["source_url"],
                         external)


if __name__ == "__main__":
    unittest.main()
