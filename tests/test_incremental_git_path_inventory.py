"""Incremental path inventory must include both Git diff layers."""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import resolve_security_scope


ROOT = Path("/synthetic/archive")
BASE = ["git", "-C", str(ROOT)]
WORKTREE = BASE + ["diff", "--name-only", "-z", "--diff-filter=ACMRTUXB"]
STAGED = BASE + ["diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRTUXB"]
UNTRACKED = BASE + ["ls-files", "--others", "--exclude-standard", "-z"]


class IncrementalGitPathInventoryTests(unittest.TestCase):
    def mock_run(self, *, working=b"", staged=b"", untracked=b""):
        responses = {
            tuple(WORKTREE): working,
            tuple(STAGED): staged,
            tuple(UNTRACKED): untracked,
        }

        def run(command, **kwargs):
            self.assertEqual(kwargs, {"check": True, "capture_output": True})
            value = responses[tuple(command)]
            if isinstance(value, Exception):
                raise value
            return subprocess.CompletedProcess(command, 0, stdout=value)

        return patch.object(resolve_security_scope.subprocess, "run", side_effect=run)

    def test_index_only_change_is_included(self):
        with self.mock_run(staged=b"development/staged/SKILL.md\0") as run:
            self.assertEqual(
                resolve_security_scope._git_paths(ROOT),
                ["development/staged/SKILL.md"],
            )
        self.assertEqual([call.args[0] for call in run.call_args_list], [WORKTREE, STAGED, UNTRACKED])

    def test_mixed_layers_are_complete_and_deduplicated(self):
        with self.mock_run(
            working=b"development/current/SKILL.md\0development/shared/notes.md\0",
            staged=b"development/staged/SKILL.md\0development/shared/notes.md\0",
            untracked=b"development/new/SKILL.md\0development/new/line\nbreak.md\0",
        ):
            self.assertEqual(resolve_security_scope._git_paths(ROOT), [
                "development/current/SKILL.md", "development/shared/notes.md",
                "development/staged/SKILL.md", "development/new/SKILL.md",
                "development/new/line\nbreak.md",
            ])

    def test_staged_inventory_failure_cannot_return_partial_targets(self):
        error = subprocess.CalledProcessError(128, STAGED)
        with self.mock_run(working=b"development/current/SKILL.md\0", staged=error):
            with self.assertRaises(subprocess.CalledProcessError):
                resolve_security_scope._git_paths(ROOT)

    def test_staged_non_utf8_path_fails_explicitly(self):
        with self.mock_run(staged=b"development/example/\xff.md\0"):
            with self.assertRaisesRegex(RuntimeError, "non-UTF-8"):
                resolve_security_scope._git_paths(ROOT)

    def test_empty_inventory_stays_empty(self):
        with self.mock_run():
            self.assertEqual(resolve_security_scope._git_paths(ROOT), [])


if __name__ == "__main__":
    unittest.main()
