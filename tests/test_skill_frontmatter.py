"""Round-trip checks for description repair on the sync download path."""

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from sync_pipeline_support import normalize_skill_frontmatter_description  # noqa: E402
from utils import extract_frontmatter, split_frontmatter_content  # noqa: E402


class DescriptionRepairTests(unittest.TestCase):
    def test_shortened_description_keeps_metadata_and_body_separate(self):
        description = "Short catalog description."
        for newline, body in [
            ("\n", "# Example\n"),
            ("\n", "Start here."),
            ("\n", "\nFirst paragraph.\n"),
            ("\r\n", "# Example\r\nSecond line.\r\n"),
            ("\n", ""),
        ]:
            with self.subTest(newline=newline, body=body):
                header = newline.join(["---", "name: example", "description: " + "x" * 501, "---"])
                output = normalize_skill_frontmatter_description(
                    header + newline + body, {"description": description}
                )
                self.assertEqual(
                    extract_frontmatter(output), {"name": "example", "description": description}
                )
                self.assertEqual(split_frontmatter_content(output)[1], body)
                self.assertEqual(
                    normalize_skill_frontmatter_description(output, {"description": description}),
                    output,
                )

    def test_description_at_limit_is_not_rewritten(self):
        content = "---\nname: example\ndescription: " + "x" * 500 + "\n---\n# Example\n"
        self.assertEqual(
            normalize_skill_frontmatter_description(content, {"description": "Short description."}),
            content,
        )

    def test_acquisition_repair_preserves_markdown_breaks_and_literal_tabs(self):
        metadata = {"name": "example", "description": "Short catalog description."}
        for newline in ("\n", "\r\n"):
            body = newline.join(["First line.  ", "Second line.", "```text", "row\t", "```", ""])
            header = newline.join(["---", "name: example", "description: " + "x" * 501, "---", ""])
            for source, expected_body in [(header + body, body), (body, "\n" + body)]:
                with self.subTest(newline=newline, has_header=source.startswith("---")):
                    repaired = normalize_skill_frontmatter_description(source, metadata)
                    self.assertEqual(split_frontmatter_content(repaired)[1], expected_body)
                    self.assertEqual(extract_frontmatter(repaired), metadata)
                    self.assertEqual(normalize_skill_frontmatter_description(repaired, metadata), repaired)
