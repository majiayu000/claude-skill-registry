"""Complete bundled inventories cannot have multiple entries for one path."""

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from sync_download_support import (
    BundledListingError,
    collect_pinned_tree_entries,
    select_bundled_file_entries,
)


REPO = "synthetic-owner/tools"
REV = "a" * 40
SOURCE = "skills/demo/SKILL.md"
SUPPORT = "skills/demo/scripts/example.py"


def blob(path, **overrides):
    return {"path": path, "sha": "b" * 40, "type": "blob", "mode": "100644", "size": 1,
            **overrides}


class NoNetwork:
    def get(self, *args, **kwargs):
        raise AssertionError("cached synthetic inventory must not use a network session")


class Response:
    status = 200

    def __init__(self, entries):
        self.entries = entries

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def json(self):
        return {"truncated": False, "tree": self.entries}


class FakeSession:
    def __init__(self, entries):
        self.entries = entries

    def get(self, *_args, **_kwargs):
        return Response(self.entries)


class BundleInventoryIdentityTests(unittest.TestCase):
    def collect(self, entries, *, cached=True, cache=None):
        if cache is None:
            cache = {}
        if cached:
            cache[(REPO, REV)] = entries
        return asyncio.run(collect_pinned_tree_entries(
            NoNetwork() if cached else FakeSession(entries), REPO, REV, SOURCE,
            timeout=None, tree_cache=cache,
        ))

    def test_duplicate_relative_paths_never_count_as_two_files(self):
        one = {"relative_path": "scripts/example.py", "size": 1, "sha": "b" * 40}
        for other in (dict(one), {**one, "size": 2, "sha": "c" * 40}):
            with self.subTest(other=other):
                with self.assertRaisesRegex(BundledListingError, "duplicate bundled paths"):
                    select_bundled_file_entries([one, other])
        selected, truncated = select_bundled_file_entries([
            one, {"relative_path": "scripts/another.py", "size": 1},
        ])
        self.assertEqual(len(selected), 2)
        self.assertFalse(truncated)

    def test_duplicate_exact_git_paths_cannot_prove_complete_tree(self):
        for path in (SOURCE, SUPPORT, "unrelated/example.txt"):
            for conflict in (False, True):
                entries = [blob(SOURCE), blob(SUPPORT)]
                if path not in (SOURCE, SUPPORT):
                    entries.append(blob(path))
                entries.append(blob(path, sha="c" * 40 if conflict else "b" * 40))
                with self.subTest(path=path, conflict=conflict):
                    with self.assertRaisesRegex(BundledListingError, "duplicate Git tree path"):
                        self.collect(entries)

    def test_malformed_path_evidence_fails_as_inventory_error(self):
        for path in (None, "", [], {}, 1):
            with self.subTest(path=path):
                with self.assertRaisesRegex(BundledListingError, "invalid path"):
                    self.collect([blob(SOURCE), blob(SUPPORT), blob(path)])

    def test_invalid_fetched_inventory_is_not_cached(self):
        cache = {}
        with self.assertRaisesRegex(BundledListingError, "duplicate Git tree path"):
            self.collect([blob(SOURCE), blob(SUPPORT), blob(SUPPORT)], cached=False, cache=cache)
        self.assertEqual(cache, {})

    def test_distinct_regular_source_and_support_remain_valid(self):
        entries = [blob(SOURCE), blob(SUPPORT), blob("unrelated/example.txt")]
        for cached in (True, False):
            with self.subTest(cached=cached):
                cache = {}
                selected, truncated, source = self.collect(entries, cached=cached, cache=cache)
                self.assertEqual([item["repo_path"] for item in selected], [SUPPORT])
                self.assertEqual(source["repo_path"], SOURCE)
                self.assertFalse(truncated)
                self.assertEqual(cache[(REPO, REV)], entries)


if __name__ == "__main__":
    unittest.main()
