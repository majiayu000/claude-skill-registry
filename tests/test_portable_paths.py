"""Portable archive paths must reject device names even with spaces before the suffix."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from portable_paths import is_safe_portable_relative_path


class PortableDeviceNameTests(unittest.TestCase):
    def test_windows_reserved_stems_with_spaces_before_extension(self):
        for component in (
            "con .md", "PRN  .txt", "aux .md", "NuL .txt",
            "COM1 .py", "com¹ .txt", "LPT³  .log",
            "CONIN$ .md", "CONOUT$ .tar.gz",
        ):
            for path in (component, f"references/{component}", f"{component}/guide.md"):
                with self.subTest(path=path):
                    self.assertFalse(is_safe_portable_relative_path(path))

    def test_ordinary_stems_with_internal_spaces_remain_portable(self):
        for path in (
            "references/NULx .md", "references/important note .txt",
            "references/COM0 .md", "references/my PRN .txt",
            "references/COM1 guide.md", "references/LPT³_notes .txt",
        ):
            with self.subTest(path=path):
                self.assertTrue(is_safe_portable_relative_path(path))

    def test_existing_invalid_path_rules_remain(self):
        for path in ("CON", "references/aux.txt", "references/name.", "references/name ",
                     "references/a:b.md", "/abs.md", "../outside.md", "references//guide.md"):
            with self.subTest(path=path):
                self.assertFalse(is_safe_portable_relative_path(path))


if __name__ == "__main__":
    unittest.main()
