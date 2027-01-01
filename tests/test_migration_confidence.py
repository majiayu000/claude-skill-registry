"""Offline checks for bounded confidence in category migration plans."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import apply_category_migration as migrator


class MigrationConfidenceTests(unittest.TestCase):
    def test_invalid_jsonl_confidences_are_not_eligible(self):
        values = [float("nan"), float("inf"), -float("inf"), 1.01, -0.01,
                  10**400, True, "0.95", None]
        payload = {
            "path": "other/sample/SKILL.md", "name": "sample",
            "current_category": "other", "llm_category": "devops", "status": "ok",
        }
        raw_values = [json.dumps(value) for value in values] + ["1e400"]
        for raw in raw_values:
            with self.subTest(raw=raw):
                data = json.dumps(payload)[:-1] + ', "confidence": ' + raw + '}\n'
                with patch.object(Path, "open", return_value=io.StringIO(data)):
                    row, = migrator.load_classification_rows(Path("fixture.jsonl"))
                self.assertIsNone(row.confidence)
                self.assertEqual(self.eligible(row, 0.9), (False, "confidence below threshold"))

    def eligible(self, row, threshold):
        with patch.object(migrator, "get_taxonomy", return_value=Mock(
            category_status=Mock(return_value="active")
        )):
            return migrator.row_is_eligible(
                row, min_confidence=threshold, from_categories=set(),
                to_categories=set(), target_statuses={"active"}, allow_target_other=False,
            )

    def row(self, confidence):
        return migrator.ClassificationRow(
            "other/sample/SKILL.md", "sample", "other", "devops", confidence, "ok",
        )

    def test_direct_rows_cannot_skip_confidence_validation(self):
        for value in (float("nan"), float("inf"), 1.01, True, "0.95"):
            with self.subTest(value=value):
                self.assertEqual(self.eligible(self.row(value), 0.9),
                                 (False, "confidence below threshold"))

    def test_valid_bounds_and_threshold_are_inclusive(self):
        for value, threshold, expected in ((0, 0, True), (1, 1, True),
                                            (0.9, 0.9, True), (0.89, 0.9, False)):
            with self.subTest(value=value, threshold=threshold):
                self.assertEqual(migrator.parse_confidence(value), float(value))
                self.assertEqual(self.eligible(self.row(value), threshold)[0], expected)

    def test_invalid_threshold_is_rejected_before_plan_reads(self):
        for threshold in (float("nan"), float("inf"), -float("inf"), -0.1, 1.1,
                          True, "0.9", None, 10**400):
            with self.subTest(threshold=threshold):
                with patch.object(migrator, "get_taxonomy") as taxonomy, \
                     patch.object(migrator, "load_classification_rows") as read, \
                     patch.object(migrator, "category_state") as scan:
                    with self.assertRaisesRegex(ValueError, "min_confidence"):
                        migrator.build_apply_plan(
                            skills_dir=Path("synthetic"), classification_jsonl=Path("fixture.jsonl"),
                            min_confidence=threshold,
                        )
                taxonomy.assert_not_called()
                read.assert_not_called()
                scan.assert_not_called()
                with self.assertRaisesRegex(ValueError, "min_confidence"):
                    self.eligible(self.row(0.95), threshold)

    def test_cli_rejects_invalid_threshold_without_inspecting_paths(self):
        for threshold in ("nan", "inf", "-inf", "-0.1", "1.1"):
            with self.subTest(threshold=threshold):
                argv = ["--skills-dir", "synthetic", "--classification-jsonl",
                        "fixture.jsonl", f"--min-confidence={threshold}", "--apply"]
                with patch.object(Path, "exists") as exists, \
                     patch.object(migrator, "build_apply_plan", side_effect=AssertionError("unexpected planning")) as plan, \
                     patch.object(migrator, "apply_plan", side_effect=AssertionError("unexpected apply")) as apply, \
                     contextlib.redirect_stderr(io.StringIO()) as stderr:
                    with self.assertRaises(SystemExit) as error:
                        migrator.main(argv)
                self.assertEqual(error.exception.code, 2)
                self.assertIn("min_confidence", stderr.getvalue())
                exists.assert_not_called()
                plan.assert_not_called()
                apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()
