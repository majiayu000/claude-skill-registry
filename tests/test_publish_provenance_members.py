"""Ambiguous provenance must not select an arbitrary attribution baseline."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_publish_commit_message as attribution


VALID = {
    "generated_at": "2026-08-02T00:00:00Z",
    "core_repo": "example/core",
    "core_sha": "a" * 40,
    "data_repo": "example/data",
    "data_sha": "b" * 40,
}


def provenance(raw):
    path = Mock()
    path.is_file.return_value = True
    path.read_text.return_value = raw
    return path


def duplicate(key, value):
    return json.dumps(VALID)[:-1] + ", " + json.dumps(key) + ": " + json.dumps(value) + "}"


class ProvenanceMemberTests(unittest.TestCase):
    def test_unique_members_preserve_required_identity_and_extra_metadata(self):
        self.assertEqual(
            attribution.load_previous_provenance(provenance(json.dumps(VALID))),
            {key: value for key, value in VALID.items() if key != "generated_at"},
        )

    def test_duplicate_identity_members_are_rejected_even_when_identical(self):
        for key, alternate in (
            ("core_repo", "different/core"),
            ("data_repo", "different/data"),
            ("core_sha", "c" * 40),
            ("data_sha", "d" * 40),
        ):
            for value in (alternate, VALID[key]):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(
                    attribution.AttributionError, f"duplicate member: '{key}'"
                ):
                    attribution.load_previous_provenance(provenance(duplicate(key, value)))

    def test_escaped_duplicate_member_is_rejected(self):
        raw = json.dumps(VALID)[:-1] + ', "core_\\u0073ha": "' + "c" * 40 + '"}'
        with self.assertRaisesRegex(attribution.AttributionError, "duplicate member: 'core_sha'"):
            attribution.load_previous_provenance(provenance(raw))

    def test_ambiguous_baseline_is_rejected_before_collecting_coauthors(self):
        raw = duplicate("core_sha", "c" * 40)
        with patch.object(attribution, "collect_coauthors", return_value=[]) as collect:
            with self.assertRaisesRegex(attribution.AttributionError, "duplicate member"):
                attribution.build_from_provenance(
                    previous_provenance=provenance(raw),
                    core_repo=VALID["core_repo"],
                    core_dir=Path("/synthetic/core"),
                    core_sha="c" * 40,
                    data_repo=VALID["data_repo"],
                    data_dir=Path("/synthetic/data"),
                    data_sha=VALID["data_sha"],
                )
            collect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
