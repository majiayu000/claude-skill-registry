"""Official publisher identity must agree with the browser source filter."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from official_sources import is_official_repo, load_official_owners


class OfficialSourceIdentityTests(unittest.TestCase):
    def setUp(self):
        load_official_owners.cache_clear()
        self.addCleanup(load_official_owners.cache_clear)

    def policy(self, *owners):
        return patch.object(
            Path, "read_text", return_value=json.dumps({"owners": list(owners)})
        )

    def test_malformed_policy_owners_are_rejected(self):
        for owner in ("bad owner", "bad_owner", "-bad", "bad-", "a--b", "truſted",
                      "trusted.com", "trusted@other", "local", "LOCAL", "a/b", "", 1):
            with self.subTest(owner=owner), self.policy("trusted", owner):
                load_official_owners.cache_clear()
                with self.assertRaises(ValueError):
                    load_official_owners()

    def test_valid_policy_owners_keep_ascii_case_normalization(self):
        with self.policy(" Trusted ", "Another-Owner", "TRUSTED", "team2"):
            self.assertEqual(
                load_official_owners(),
                frozenset({"trusted", "another-owner", "team2"}),
            )

    def test_only_exact_repository_identity_counts_as_official(self):
        with self.policy("Trusted"):
            for repo in (
                "truſted/tools", "Trusted/", "Trusted//", "Trusted/.",
                "Trusted/..", "Trusted/../another", "Trusted/tools/branch",
                "Trusted/repo?ref=main", "Trusted/repo#ref", "Trusted/re po",
                "Trusted/repo\\other", "Trusted/tools//",
                "https://github.com/Trusted/tools/blob/main",
            ):
                with self.subTest(repo=repo):
                    self.assertFalse(is_official_repo(repo))

    def test_valid_repository_aliases_remain_supported(self):
        with self.policy("Trusted", "Another-Owner"):
            for repo in (
                "trusted/tools", "TRUSTED/Tools", " trusted/tools ",
                "Trusted/tools/", "https://github.com/Trusted/tools",
                "https://github.com/Trusted/tools/", "Another-Owner/tool.v2_name",
            ):
                with self.subTest(repo=repo):
                    self.assertTrue(is_official_repo(repo))
            for repo in ("other/tools", "Trusted", "", None, 1, "local/tools"):
                with self.subTest(repo=repo):
                    self.assertFalse(is_official_repo(repo))


if __name__ == "__main__":
    unittest.main()
