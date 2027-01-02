"""Stable search keys must not contain blank or padded identity fields."""

import json
import sys
import unittest
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from artifact_api_records import search_key_errors
from rebuild_registry import scan_skills as scan_registry_skills
from search_sources import scan_skills_v2


@pytest.mark.parametrize("field,ending", [("github_path", "\n"), ("path", " ")])
def test_listed_git_directory_with_trailing_whitespace_keeps_its_identity(tmp_path, field, ending):
    folder = tmp_path / "development" / "example"
    folder.mkdir(parents=True)
    directory = "skills/example" + ending
    metadata = {"name": "example", "repo": "acme/demo", field: directory, "license": "NOASSERTION"}
    (folder / "metadata.json").write_text(json.dumps(metadata))
    expected = f"{directory}/SKILL.md"
    (record,) = scan_skills_v2(tmp_path)
    assert record["tier"] == "listed"
    assert record["install"] == f"acme/demo/{expected}"
    assert record["path"] == expected
    assert not search_key_errors([{"i": record["install"], "b": record["branch"]}], set())
    assert scan_registry_skills(tmp_path)[0]["path"] == expected


class SearchKeyFieldTests(unittest.TestCase):
    def test_reject_blank_and_padded_fields_without_polluting_seen(self):
        for field in ("i", "b"):
            original = "example/repo/path" if field == "i" else "main"
            for value in (" ", "\t\n", "\u00a0", " " + original, original + " ",
                          "\t" + original, original + "\n"):
                with self.subTest(field=field, value=repr(value)):
                    record = {"i": "example/repo/path", "b": "main"}
                    record[field] = value
                    seen = {("example/existing", "main")}
                    self.assertEqual(search_key_errors([record], seen),
                                     ["invalid_search_stable_key"])
                    self.assertEqual(seen, {("example/existing", "main")})

    def test_exact_valid_keys_keep_path_spaces_unicode_and_distinct_branches(self):
        records = [
            {"i": "example/repo/path with spaces", "b": "main"},
            {"i": "example/repo/path with spaces", "b": "release/v1"},
            {"i": "example/repo/\u6771\u4eac", "b": "main"},
            {"i": "local/data/example", "b": "main"},
        ]
        seen = set()
        self.assertEqual(search_key_errors(records, seen), [])
        self.assertEqual(seen, {(row["i"], row["b"]) for row in records})
        self.assertEqual(search_key_errors([records[0]], seen),
                         ["duplicate_search_stable_key"])

    def test_bad_record_does_not_hide_later_valid_record_or_duplicate(self):
        valid = {"i": "example/repo", "b": "main"}
        malformed = {"i": " " + valid["i"], "b": valid["b"]}
        seen = set()
        self.assertEqual(search_key_errors([malformed, valid, valid], seen),
                         ["invalid_search_stable_key", "duplicate_search_stable_key"])
        self.assertEqual(seen, {(valid["i"], valid["b"])})


if __name__ == "__main__":
    unittest.main()
