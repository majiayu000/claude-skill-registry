"""Do not erase explicit adjacent local dependencies while removing URLs."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from asset_claims import requires_complete_bundled_archive


class AssetClaimUrlBoundaryTests(unittest.TestCase):
    def test_adjacent_local_shell_paths_require_a_complete_bundle(self):
        paths = (
            "curl https://example.invalid/bootstrap&&scripts/setup.sh",
            "curl https://example.invalid/data||references/offline.md",
            "curl https://example.invalid/data|scripts/parse.py",
            'curl "https://example.invalid/data"&&scripts/parse.py',
            "curl 'https://example.invalid/data'||references/offline.md",
            'curl "https://example.invalid/data";scripts/parse.py',
            "curl https://example.invalid/a&&./scripts/check.py",
            "curl HTTPS://example.invalid/bootstrap&&./scripts/setup.sh",
        )
        for text in paths:
            with self.subTest(text=text):
                self.assertTrue(requires_complete_bundled_archive(text))

    def test_remote_urls_and_external_paths_are_not_bundled_assets(self):
        paths = (
            "See https://example.invalid/scripts/check.py",
            "See HTTPS://example.invalid/scripts/check.py",
            "See https://example.invalid/q?a=1&next=scripts/check.py",
            "See https://example.invalid/q?x=1&&next=scripts/check.py",
            "See https://example.invalid/q?x=1||next=references/guide.md",
            "See https://example.invalid/path;references/foo.md",
            "See https://example.invalid/author\'s/scripts/check.py",
            r'curl "https://example.invalid/a\"&&scripts/not-local.sh"',
            "curl 'https://example.invalid/data?x=1&&scripts/not-local.sh'",
            'curl "https://example.invalid/data?x=1|scripts/not-local.sh"',
        )
        for text in paths:
            with self.subTest(text=text):
                self.assertFalse(requires_complete_bundled_archive(text))

    def test_existing_absolute_and_relative_prerequisite_rules(self):
        absolute = (
            "~/.local/bin/tool",
            "/usr/local/bin/tool",
            "/opt/tool/scripts/check.py",
            r"C:\Tools\scripts\check.py",
            r'"C:\Program Files\Tool\scripts\check.py"',
            '"~/Library/Application Support/tool/scripts/check.py"',
            r"~/Library/Application\ Support/tool/scripts/check.py",
        )
        for path in absolute:
            text = f"Install separately, then run `{path}`."
            with self.subTest(path=path):
                self.assertFalse(requires_complete_bundled_archive(text))
                self.assertTrue(requires_complete_bundled_archive(text + " Read references/guide.md."))
        for text in (
            "Run ./scripts/check.py",
            "Run scripts/check.py",
            "/usr/local/bin/tool&&scripts/setup.sh",
            "/usr/local/bin/tool|scripts/setup.sh",
            "/usr/local/bin/tool;scripts/setup.sh",
            "${CLAUDE_PLUGIN_ROOT}/scripts/check.py",
            "${SKILL_DIR}/references/guide.md",
            "$(pwd)/scripts/check.py",
        ):
            with self.subTest(text=text):
                self.assertTrue(requires_complete_bundled_archive(text))


if __name__ == "__main__":
    unittest.main()
