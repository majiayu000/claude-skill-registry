"""Reject malformed conflict evidence before reporting duplicate categories."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from build_residual_category_worksets import conflict_cluster, load_conflict_details


def read_report(payload):
    path = Mock()
    path.read_text.return_value = json.dumps(payload)
    return load_conflict_details(path)


class ConflictEvidenceTests(unittest.TestCase):
    def test_explicit_report_requires_conflict_array(self):
        for payload in (None, [], {}, {"details": None}, {"details": {}},
                        {"details": {"stable_key_conflicts": None}},
                        {"details": {"stable_key_conflicts": {}}}):
            with self.subTest(payload=payload), self.assertRaisesRegex(
                ValueError, "details.stable_key_conflicts"
            ):
                read_report(payload)

    def test_malformed_rows_are_not_silently_dropped(self):
        good = {"skill_content_equal": True, "metadata_identity_equal": False}
        for row in (None, [], "conflict", 0):
            with self.subTest(row=row), self.assertRaisesRegex(
                ValueError, r"conflict detail \[1\] must be an object"
            ):
                read_report({"details": {"stable_key_conflicts": [good, row]}})

    def test_conflict_flags_must_be_json_booleans(self):
        for field in ("skill_content_equal", "metadata_identity_equal"):
            for value in ("false", "true", 0, 1, None, [], {}):
                row = {"skill_content_equal": True, "metadata_identity_equal": True}
                row[field] = value
                with self.subTest(field=field, value=value), self.assertRaisesRegex(
                    ValueError, field + " must be a boolean"
                ):
                    read_report({"details": {"stable_key_conflicts": [row]}})

    def test_missing_conflict_flags_are_not_treated_as_drift(self):
        for field in ("skill_content_equal", "metadata_identity_equal"):
            row = {"skill_content_equal": True, "metadata_identity_equal": True}
            del row[field]
            with self.subTest(field=field), self.assertRaisesRegex(
                ValueError, field + " must be a boolean"
            ):
                read_report({"details": {"stable_key_conflicts": [row]}})

    def test_absent_optional_report_and_explicit_empty_report(self):
        self.assertEqual(load_conflict_details(None), [])
        self.assertEqual(read_report({"details": {"stable_key_conflicts": []}}), [])

    def test_valid_conflict_categories_are_preserved(self):
        rows = [
            {"skill_content_equal": True, "metadata_identity_equal": True},
            {"skill_content_equal": True, "metadata_identity_equal": False},
            {"skill_content_equal": False, "metadata_identity_equal": True},
            {"skill_content_equal": False, "metadata_identity_equal": False},
        ]
        self.assertEqual(read_report({"details": {"stable_key_conflicts": rows}}), rows)
        self.assertEqual([conflict_cluster(row) for row in rows], [
            "exact_duplicate",
            "content_equal_metadata_drift",
            "content_drift_metadata_equal",
            "content_and_metadata_drift",
        ])


if __name__ == "__main__":
    unittest.main()
