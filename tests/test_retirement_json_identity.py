"""Retirement decisions bind exact JSON values, rather than Python coercions."""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_community_intake_diff as intake
from catalog_retirement import LEDGER_PATH, load_ledger, validate_retirement


CATALOG = Path("sources/community.json")


def row(value):
    return {"name": "demo", "repo": "example/demo", "path": "", "stars": value}


def decision(entry):
    return {
        "entry": entry,
        "reason": "Synthetic exact-row decision",
        "decision_url": "https://github.com/majiayu000/claude-skill-registry-core/issues/999999",
        "archive_policy": "retain",
    }


def render(rows):
    lines = ["{", '  "name": "Synthetic",', '  "skills": [']
    for i, entry in enumerate(rows):
        lines.append("    " + json.dumps(entry) + ("," if i + 1 < len(rows) else ""))
    return "\n".join([*lines, "  ]", "}"]) + "\n"


def validate_diff(base_rows, head_rows, prior, proposed, authorized=None):
    """All git reads are simulated; no catalog or ledger files are written."""
    if authorized is None:
        authorized = prior

    def show(ref, path):
        if path == CATALOG:
            return render(head_rows if ref == "head" else base_rows)
        if path == Path(LEDGER_PATH):
            return json.dumps({"fork": prior, "head": proposed, "base": authorized}[ref])
        raise AssertionError(path)

    def run(args, **kwargs):
        if args[:2] == ["git", "ls-tree"]:
            return SimpleNamespace(stdout=LEDGER_PATH + "\n")
        if args[:2] == ["git", "diff"]:
            return SimpleNamespace(stdout=CATALOG.as_posix() + "\n")
        raise AssertionError(args)

    with patch.object(intake, "_git_merge_base", return_value="fork"), \
            patch.object(intake, "_git_show", side_effect=show), \
            patch.object(intake.subprocess, "run", side_effect=run):
        return intake.validate_community_intake_diff(
            intake.CommunityIntakeInput("base", "head", CATALOG)
        )


class RetirementJsonIdentityTests(unittest.TestCase):
    def test_different_json_types_cannot_authorize_the_row(self):
        for current, previous in ((1, True), (0, False), (1, 1.0),
                                  ({"nested": [1]}, {"nested": [True]})):
            with self.subTest(current=current, previous=previous):
                approval = load_ledger(json.dumps([decision(row(previous))]))
                self.assertTrue(validate_retirement(render([row(current)]), render([]), approval))

    def test_a_different_type_is_not_an_exact_new_ledger_decision(self):
        for current, proposed in ((1, True), (0, False), (1, 1.0)):
            with self.subTest(current=current, proposed=proposed):
                errors = validate_diff([row(current)], [row(current)], [], [decision(row(proposed))])
                self.assertTrue(errors)
                self.assertIn("exact existing catalog row", errors[0])

    def test_changing_a_prior_decisions_field_type_is_a_ledger_rewrite(self):
        for earlier, changed in ((True, 1), (False, 0), (1.0, 1)):
            with self.subTest(earlier=earlier, changed=changed):
                errors = validate_diff(
                    [row(1)], [row(1)], [decision(row(earlier))], [decision(row(changed))]
                )
                self.assertTrue(errors)
                self.assertIn("append-only", errors[0])

    def test_non_json_numbers_cannot_become_canonical_ledger_decisions(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    load_ledger(json.dumps([decision(row(value))]))

    def test_exact_decisions_and_line_preserving_removals_remain_accepted(self):
        entries = [
            {"name": name, "repo": "example/" + name, "path": "", "stars": 1}
            for name in ("first", "middle", "last")
        ]
        for remove in ((0,), (1,), (2,), (0, 2), (0, 1, 2)):
            head = [entry for i, entry in enumerate(entries) if i not in remove]
            approvals = [decision(entries[i]) for i in remove]
            with self.subTest(remove=remove):
                self.assertEqual(validate_retirement(render(entries), render(head), approvals), [])
        valid = decision(row(1))
        self.assertEqual(validate_diff([row(1)], [row(1)], [], [valid]), [])
        self.assertEqual(validate_diff([row(1)], [], [valid], [valid]), [])
        reordered = dict(reversed(list(row(1).items())))
        self.assertEqual(validate_retirement(render([row(1)]), render([]), [decision(reordered)]), [])


if __name__ == "__main__":
    unittest.main()
