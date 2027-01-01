"""The normalizer's review plan must reserve the canonical name of each skill."""
import importlib
import itertools
import sys
from pathlib import Path
from unittest.mock import patch


def test_reserved_names_are_independent_of_directory_order():
    scripts = str(Path(__file__).resolve().parents[1] / "scripts")
    with patch.object(sys, "path", [scripts, *sys.path]):
        normalizer = importlib.import_module("normalize_skill_dirs")

    root = Path("synthetic-archive")
    category = root / "development"
    rows = {
        "winner": {"name": "Report", "repo": "anthropics/demo", "stars": 1},
        "other": {"name": "report", "repo": "acme/tools", "stars": 100},
        "literal": {"name": "Report Acme Tools", "repo": "someone/ordinary"},
        "numbered": {"name": "REPORT-ACME-TOOLS-2", "repo": "someone/numbered"},
    }
    expected = {
        "winner": "report",
        "other": "report-acme-tools-3",
        "literal": "report-acme-tools",
        "numbered": "report-acme-tools-2",
    }
    for order in itertools.permutations(rows):
        def children(directory):
            return iter([category] if directory == root else [category / key for key in order])

        with (
            patch.object(Path, "iterdir", children),
            patch.object(Path, "is_dir", return_value=True),
            patch.object(Path, "exists", return_value=True),
            patch.object(normalizer, "load_metadata", lambda path: rows[path.name]),
        ):
            plan = normalizer.plan_normalization(root)["development"]
        assert {entry["dir_name"]: entry["desired_name"] for entry in plan} == expected, order
