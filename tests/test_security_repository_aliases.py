"""Repository path words must not be confused with GitHub URL route markers."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from security_blocklist import (
    blocked_metadata_source,
    blocked_repo_entry,
    load_security_blocklist,
    normalize_repo_id,
)


class SecurityRepositoryAliasTests(unittest.TestCase):
    def test_literal_route_words_are_preserved_in_repository_identity(self):
        cases = {
            "tree/tools": (
                "tree/tools", "https://github.com/tree/tools",
                "https://github.com/tree/tools/blob/main/SKILL.md",
                "https://raw.githubusercontent.com/tree/tools/main/SKILL.md",
            ),
            "owner/tree": (
                "owner/tree", "https://github.com/owner/tree/",
                "https://github.com/owner/tree/tree/main/skills/demo",
                "https://raw.githubusercontent.com/owner/tree/main/SKILL.md",
            ),
            "blob/tree": (
                "blob/tree", "https://github.com/blob/tree",
                "https://github.com/blob/tree/blob/main/SKILL.md",
                "git@github.com:blob/tree.git",
            ),
            "owner/blob": (
                "owner/blob", "https://github.com/owner/blob/blob/main/SKILL.md",
                "www.github.com/owner/blob/tree/main",
                "https://raw.githubusercontent.com/owner/blob/main/SKILL.md",
            ),
        }
        for repo, aliases in cases.items():
            for alias in aliases:
                with self.subTest(alias=alias):
                    self.assertEqual(normalize_repo_id(alias), repo)
                    entry = {"repo": repo, "action": "reject"}
                    self.assertIs(blocked_repo_entry(alias, {repo: entry}), entry)
                    self.assertEqual(
                        blocked_metadata_source({"repo": "other/safe", "source_url": alias}, {repo: entry}),
                        (entry, "source_url"),
                    )

    def test_blocklist_load_preserves_real_repository_keys(self):
        path = Path("/synthetic/security_blocklist.json")
        payload = {"blocked_repos": [
            {"repo": "https://github.com/tree/tools/blob/main/SKILL.md"},
            {"repo": "https://github.com/owner/blob/tree/main"},
        ]}
        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(Path, "read_text", return_value=json.dumps(payload)),
        ):
            entries = load_security_blocklist(path)
        self.assertEqual(set(entries), {"tree/tools", "owner/blob"})
        self.assertTrue(all(row["action"] == "reject" for row in entries.values()))

    def test_ordinary_aliases_and_nonmatches_are_unchanged(self):
        for alias in (
            "OWNER/Repo.git",
            "git@github.com:owner/repo.git",
            "https://github.com/OWNER/Repo/blob/main/SKILL.md?plain=1#readme",
            "https://github.com/owner/repo/tree/feature/docs",
            "https://raw.githubusercontent.com/owner/repo/main/SKILL.md",
        ):
            with self.subTest(alias=alias):
                self.assertEqual(normalize_repo_id(alias), "owner/repo")
        entries = {"owner/tree": {"repo": "owner/tree", "action": "reject"}}
        self.assertIsNone(blocked_repo_entry("https://github.com/owner/trees/blob/main", entries))
        self.assertIsNone(blocked_repo_entry("https://github.com/other/tree/blob/main", entries))


if __name__ == "__main__":
    unittest.main()
