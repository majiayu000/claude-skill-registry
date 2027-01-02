"""A full search page is not a complete repository skill inventory."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from discover_by_topic import GITHUB_API, GitHubTopicDiscovery, IncompleteDiscoveryResults


REPO = "synthetic-owner/example"
SEARCH = f"{GITHUB_API}/search/code"
METADATA = f"{GITHUB_API}/repos/{REPO}"
TREE = f"{METADATA}/git/trees/release%2Fv2"


def search_row(path):
    return {"path": path, "html_url": f"https://github.com/{REPO}/blob/main/{path}"}


class RepositorySearchCoverageTests(unittest.TestCase):
    def discovery(self, response, *, tree_paths=(), tree_failure=None, checkpointed=True):
        discovery = GitHubTopicDiscovery.__new__(GitHubTopicDiscovery)
        discovery.checkpointed = checkpointed

        def request(url, params=None):
            if url == SEARCH:
                self.assertEqual(params, {"q": f"filename:SKILL.md repo:{REPO}", "per_page": 100})
                if isinstance(response, Exception):
                    raise response
                return response
            if url == METADATA:
                self.assertIsNone(params)
                return {"default_branch": "release/v2"}
            if url == TREE:
                self.assertEqual(params, {"recursive": "1"})
                if tree_failure:
                    raise tree_failure
                return {"truncated": False, "tree": [
                    {"type": "blob", "path": path} for path in tree_paths
                ]}
            self.fail(f"unexpected synthetic request: {url}")

        discovery._request = Mock(side_effect=request)
        return discovery

    def test_capped_search_falls_back_to_complete_tree(self):
        paths = [f"skills/example-{i:03d}/SKILL.md" for i in range(125)]
        response = {"incomplete_results": False, "total_count": len(paths),
                    "items": [search_row(path) for path in paths[:100]]}
        for checkpointed in (True, False):
            with self.subTest(checkpointed=checkpointed):
                discovery = self.discovery(response, tree_paths=paths, checkpointed=checkpointed)
                self.assertEqual(discovery.get_skill_files_from_repo(REPO), [
                    {"repo": REPO, "path": path, "branch": "release/v2",
                     "html_url": f"https://github.com/{REPO}/blob/release%2Fv2/{path}"}
                    for path in paths
                ])
                self.assertEqual(discovery._request.call_count, 3)

    def test_short_and_empty_pages_do_not_prove_absence(self):
        for rows in ([], [search_row("stale/SKILL.md")]):
            with self.subTest(rows=rows):
                response = {"incomplete_results": False, "total_count": 2, "items": rows}
                discovery = self.discovery(response, tree_paths=["current/SKILL.md"])
                self.assertEqual(
                    [row["path"] for row in discovery.get_skill_files_from_repo(REPO)],
                    ["current/SKILL.md"],
                )
                self.assertEqual(discovery._request.call_count, 3)

    def test_explicit_incomplete_index_still_uses_tree(self):
        for response in (
            IncompleteDiscoveryResults("index incomplete"),
            {"incomplete_results": True, "total_count": 0, "items": []},
        ):
            with self.subTest(response=response):
                discovery = self.discovery(response, tree_paths=["current/SKILL.md"], checkpointed=False)
                self.assertEqual(
                    [row["path"] for row in discovery.get_skill_files_from_repo(REPO)],
                    ["current/SKILL.md"],
                )
                self.assertEqual(discovery._request.call_count, 3)

    def test_tree_failure_does_not_return_partial_search_hits(self):
        response = {"incomplete_results": False, "total_count": 2,
                    "items": [search_row("first/SKILL.md")]}
        discovery = self.discovery(response, tree_failure=RuntimeError("tree unavailable"))
        with self.assertRaisesRegex(RuntimeError, "tree unavailable"):
            discovery.get_skill_files_from_repo(REPO)

    def test_complete_search_keeps_single_request(self):
        for count in (0, 1, 100):
            with self.subTest(count=count):
                rows = [search_row(f"skills/example-{i}/SKILL.md") for i in range(count)]
                response = {"incomplete_results": False, "total_count": count, "items": rows}
                discovery = self.discovery(response)
                self.assertEqual(discovery.get_skill_files_from_repo(REPO), [
                    {"repo": REPO, **row} for row in rows
                ])
                self.assertEqual(discovery._request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
