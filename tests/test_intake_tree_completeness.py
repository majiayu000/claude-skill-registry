"""An incomplete or malformed recursive Git tree cannot support intake."""

import base64
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import intake_from_issue as intake

SHA = "a" * 40
REPO = "/repos/example/project"
TREE = f"{REPO}/git/trees/{SHA}?recursive=1"
ENTRIES = [
    {"path": "skills/one/SKILL.md", "type": "blob"},
    {"path": "skills/two/SKILL.md", "type": "blob"},
    {"path": "skills/directory/SKILL.md", "type": "tree"},
    {"path": "skills/submodule/SKILL.md", "type": "commit"},
]
FORM = {
    "repository": "example/project", "skill path": "skills/*/SKILL.md",
    "description": "Offline fixture.", "category": "testing", "license": "MIT",
}


class IntakeTreeTests(unittest.TestCase):
    def fake_api(self, tree):
        def api(path):
            if path == REPO:
                return {"full_name": "example/project", "default_branch": "main",
                        "private": False, "archived": False,
                        "owner": {"login": "example"}, "license": {"spdx_id": "MIT"}}
            if path == f"{REPO}/commits/main":
                return {"sha": SHA}
            if path == TREE:
                return tree
            if path.startswith(f"{REPO}/contents/"):
                return {"content": base64.b64encode(b"---\nname: fixture\n---\n").decode()}
            raise AssertionError(f"unexpected synthetic API route: {path}")
        return api

    def test_partial_or_unconfirmed_tree_rejected_before_contents(self):
        for response in (
            {"truncated": True, "tree": ENTRIES[:1]},
            {"tree": ENTRIES},
            {"truncated": 0, "tree": ENTRIES},
            {"truncated": "false", "tree": ENTRIES},
            [],
        ):
            with self.subTest(response=response):
                with patch.object(intake, "api", side_effect=self.fake_api(response)) as api:
                    with self.assertRaisesRegex(SystemExit, "complete Git tree"):
                        intake.build_rows(FORM)
                self.assertEqual([call.args[0] for call in api.call_args_list],
                                 [REPO, f"{REPO}/commits/main", TREE])

    def test_malformed_tree_rejected_before_contents(self):
        for entries in (None, {}, [None], [{"type": "blob"}],
                        [{"path": "skills/one/SKILL.md", "type": "unknown"}],
                        [{"path": "", "type": "blob"}]):
            with self.subTest(entries=entries):
                with patch.object(intake, "api", side_effect=self.fake_api(
                    {"truncated": False, "tree": entries}
                )) as api:
                    with self.assertRaisesRegex(SystemExit, "Malformed Git tree"):
                        intake.build_rows(FORM)
                self.assertEqual(api.call_count, 3)

    def test_complete_tree_preserves_all_matching_blob_paths(self):
        with patch.object(intake, "api", side_effect=self.fake_api(
            {"truncated": False, "tree": ENTRIES}
        )):
            rows, notes = intake.build_rows(FORM)
        self.assertEqual([row["path"] for row in rows], ["skills/one", "skills/two"])
        self.assertEqual([row["source_url"] for row in rows], [
            f"https://github.com/example/project/blob/{SHA}/skills/one/SKILL.md",
            f"https://github.com/example/project/blob/{SHA}/skills/two/SKILL.md",
        ])
        self.assertIn("2 row(s)", notes[0])

    def test_complete_empty_tree_remains_no_match(self):
        with patch.object(intake, "api", side_effect=self.fake_api(
            {"truncated": False, "tree": []}
        )) as api:
            with self.assertRaisesRegex(SystemExit, "No SKILL.md"):
                intake.build_rows(FORM)
        self.assertEqual(api.call_count, 3)


if __name__ == "__main__":
    unittest.main()
