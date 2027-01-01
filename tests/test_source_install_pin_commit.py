"""Static guides must never advertise a movable ref as an exact install pin."""

import hashlib
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from source_install_pins import current_install_pin


DATA = b"---\nname: demo\ndescription: Synthetic fixture\n---\n"
ARCHIVE = Path("/synthetic-archive")
ARCHIVE_PATH = "other/demo/SKILL.md"
DIGEST = "sha256:" + hashlib.sha256(DATA).hexdigest()
RECORD = {"repo": "example/demo", "branch": "main", "archive_path": ARCHIVE_PATH}


def pin_for(status, commit):
    return {
        "status": status,
        "commit": commit,
        "repo": RECORD["repo"],
        "archive_path": ARCHIVE_PATH,
        "path": "skills/demo/SKILL.md",
        "digest": DIGEST,
    }


class InstallPinCommitTests(unittest.TestCase):
    def checked_pin(self, pin):
        # No archive checkout, external files or network needed.
        with patch.object(Path, "resolve", lambda self: self), \
                patch.object(Path, "is_file", lambda self: self == ARCHIVE / ARCHIVE_PATH), \
                patch.object(Path, "read_bytes", return_value=DATA):
            return current_install_pin(RECORD, pin, ARCHIVE)

    def test_non_commit_references_never_qualify_as_pins(self):
        for status in ("pinned", "bundled_files"):
            for commit in ("main", "release/v2", "a" * 7, "z" * 40, "A" * 40,
                           "a" * 40 + "\n", ["a" * 40], 123, {"ref": "main"}):
                with self.subTest(status=status, commit=commit):
                    self.assertIsNone(self.checked_pin(pin_for(status, commit)))

    def test_malformed_pin_envelopes_fail_closed(self):
        for pin in (True, ["pinned"], "main"):
            with self.subTest(pin=pin):
                self.assertIsNone(self.checked_pin(pin))

    def test_exact_commit_and_archive_digest_remain_required(self):
        for status in ("pinned", "bundled_files"):
            good = pin_for(status, "a" * 40)
            self.assertEqual(self.checked_pin(good), good)
            self.assertIsNone(self.checked_pin({**good, "digest": "sha256:" + "0" * 64}))


if __name__ == "__main__":
    unittest.main()
