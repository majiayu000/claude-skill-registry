"""Evidence scalar types must fail through the structured CLI result."""

import copy
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_category_sample_review as checker


def evidence():
    row = {
        "path": "integration/example/SKILL.md",
        "name": "example",
        "current_category": "integration",
        "description": "Example",
        "content_excerpt": "E",
        "semantic_sources": {},
        "source_sha256": "a" * 64,
        "metadata_sha256": "b" * 64,
        "sample_key": "c" * 64,
    }
    stratum = {
        "category": "integration",
        "population_count": 1,
        "sample_count": 1,
        "quota": 1,
        "digest": checker.canonical_digest([row]),
        "samples": [row],
    }
    sample = {
        "schema_version": 1,
        "status": "complete",
        "skills_dir": "/synthetic/skills",
        "policy": {"seed": "test", "per_category": 1,
                   "categories": ["integration"], "content_chars": 1},
        "sample_count": 1,
        "digest": checker.canonical_digest([
            {"category": "integration", "digest": stratum["digest"]}
        ]),
        "strata": [stratum],
        "errors": [],
    }
    review = {
        "schema_version": 1,
        "sample_digest": sample["digest"],
        "reviews": [{
            "path": row["path"],
            "source_sha256": row["source_sha256"],
            "metadata_sha256": row["metadata_sha256"],
            "expected_category": "integration",
        }],
    }
    return sample, review


class CategoryReviewInputTypes(unittest.TestCase):
    def cli(self, sample, review):
        fresh, _ = evidence()
        taxonomy = SimpleNamespace(
            audit_sampling=SimpleNamespace(
                schema_version=1, seed="test", per_category=1,
                categories=("integration",),
            ),
            publishable_categories=lambda: {"integration"},
        )
        inputs = {"sample.json": json.dumps(sample), "review.json": json.dumps(review)}
        output = io.StringIO()
        with (
            patch.object(checker, "get_taxonomy", return_value=taxonomy),
            patch.object(checker, "build_stratified_sample", return_value=copy.deepcopy(fresh)),
            patch.object(Path, "resolve", lambda self: self),
            patch.object(Path, "read_text", lambda self, **_: inputs[self.name]),
            patch.object(Path, "is_file", return_value=True),
            patch.object(checker, "file_sha256", side_effect=lambda path: (
                "b" * 64 if path.name == "metadata.json" else "a" * 64
            )),
            redirect_stdout(output),
        ):
            status = checker.main(["--sample", "sample.json", "--review", "review.json"])
        return status, json.loads(output.getvalue())

    def assert_failed(self, sample, review, message):
        status, report = self.cli(sample, review)
        self.assertEqual(status, 1)
        self.assertEqual(report["status"], "failed")
        self.assertIn(message, report["error"])

    def test_valid_canonical_evidence_still_passes(self):
        status, report = self.cli(*evidence())
        self.assertEqual(status, 0)
        self.assertEqual((report["status"], report["correct"], report["total"]), ("passed", 1, 1))

    def test_schema_versions_require_json_integers(self):
        for target in ("sample", "review"):
            for value in (True, 1.0):
                sample, review = evidence()
                (sample if target == "sample" else review)["schema_version"] = value
                with self.subTest(target=target, value=value):
                    self.assert_failed(sample, review, "schema v1" if target == "sample" else "review digest")

    def test_sample_counts_and_policy_require_json_integers(self):
        for scope, field, message in (
            ("policy", "per_category", "sample policy identity"),
            ("policy", "content_chars", "sample policy identity"),
            ("stratum", "population_count", "sample stratum count"),
            ("stratum", "sample_count", "sample stratum count"),
            ("stratum", "quota", "sample stratum count"),
            ("sample", "sample_count", "sample total count"),
        ):
            for value in (True, 1.0):
                sample, review = evidence()
                target = sample["policy"] if scope == "policy" else (
                    sample["strata"][0] if scope == "stratum" else sample
                )
                target[field] = value
                with self.subTest(scope=scope, field=field, value=value):
                    self.assert_failed(sample, review, message)

    def test_unhashable_policy_categories_report_failure(self):
        for value in ([], {}):
            sample, review = evidence()
            sample["policy"]["categories"] = [value]
            with self.subTest(value=value):
                self.assert_failed(sample, review, "sample policy identity")

    def test_review_identifiers_report_failure_instead_of_typeerror(self):
        for field, message in (
            ("path", "invalid review path"),
            ("expected_category", "non-canonical expected category"),
        ):
            for value in ([], {}, None, 1, True, ""):
                sample, review = evidence()
                review["reviews"][0][field] = value
                with self.subTest(field=field, value=value):
                    self.assert_failed(sample, review, message)

    def test_invalid_archive_root_reports_failure(self):
        for value in ([], {}, None, True, ""):
            sample, review = evidence()
            sample["skills_dir"] = value
            with self.subTest(value=value):
                self.assert_failed(sample, review, "sample skills_dir")


if __name__ == "__main__":
    unittest.main()
