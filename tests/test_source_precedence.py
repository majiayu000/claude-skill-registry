"""Reviewed source rows take precedence over automatic discovery duplicates."""

import io
import json
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import listed_skills
import sync_pipeline

PIN = "a" * 40
REVIEWED = {
    "name": "reviewed-demo", "repo": "example/project", "path": "skills/demo",
    "description": "Reviewed source.", "category": "development",
    "source_url": f"https://github.com/example/project/blob/{PIN}/skills/demo/SKILL.md",
    "license": "GPL-3.0-only", "distribution": "restricted", "stars": 4,
}
DISCOVERED = {
    **REVIEWED, "name": "discovered-demo", "description": "Discovery result.",
    "source_url": "https://github.com/example/project/blob/main/skills/demo/SKILL.md",
    "license": "MIT", "distribution": "compatible", "stars": 100,
}
UNIQUE = {
    "name": "other", "repo": "example/other", "path": "skills/other",
    "description": "Another source.", "category": "development",
}


class SourcePrecedenceTests(unittest.TestCase):
    def build(self, catalogs, order, *, include_skillsmp=False, listed=()):
        root = Path("synthetic/sources")
        output = Path("synthetic/unified.json")
        payload = io.StringIO()

        def fake_open(path, mode="r", **kwargs):
            if Path(path) == output and mode == "w":
                return nullcontext(payload)
            if mode == "r" and Path(path).parent == root:
                return io.StringIO(json.dumps(catalogs[Path(path).name]))
            raise AssertionError(f"unexpected file access: {path}, {mode}")

        with patch.object(Path, "glob", return_value=[root / name for name in order]), \
             patch.object(sync_pipeline, "open", side_effect=fake_open, create=True), \
             patch.object(listed_skills, "load_listed_skills", return_value=list(listed)):
            count = sync_pipeline.build_unified_registry(root, output, include_skillsmp)
        result = json.loads(payload.getvalue())
        self.assertEqual(result["total_count"], count)
        self.assertEqual(len(result["skills"]), count)
        return {row["repo"]: row for row in result["skills"]}

    def test_reviewed_pin_and_license_survive_all_discovery_orders(self):
        for discovery in ("discovered.json", "github_search.json", "crawled.json", "skillsmp.json"):
            catalogs = {
                "community.json": {"name": "community", "skills": [REVIEWED]},
                discovery: {"name": "discovery", "skills": [DISCOVERED, UNIQUE]},
            }
            for order in ([discovery, "community.json"], ["community.json", discovery]):
                with self.subTest(discovery=discovery, order=order):
                    rows = self.build(catalogs, order, include_skillsmp=True)
                    self.assertEqual(set(rows), {"example/project", "example/other"})
                    reviewed = rows["example/project"]
                    for field in ("name", "description", "source_url", "license", "distribution", "stars"):
                        self.assertEqual(reviewed[field], REVIEWED[field])
                    self.assertEqual(reviewed["source"], "community")

    def test_disabled_skillsmp_stays_excluded(self):
        catalogs = {
            "skillsmp.json": {"skills": [DISCOVERED, UNIQUE]},
            "community.json": {"skills": [REVIEWED]},
        }
        rows = self.build(catalogs, ["skillsmp.json", "community.json"])
        self.assertEqual(set(rows), {"example/project"})
        self.assertEqual(rows["example/project"]["source_url"], REVIEWED["source_url"])

    def test_listed_source_still_excluded_from_acquisition(self):
        catalogs = {
            "discovered.json": {"skills": [DISCOVERED, UNIQUE]},
            "community.json": {"skills": [REVIEWED]},
        }
        rows = self.build(catalogs, ["discovered.json", "community.json"], listed=[REVIEWED])
        self.assertEqual(set(rows), {"example/other"})

    def test_curated_relative_precedence_is_unchanged(self):
        first = {**REVIEWED, "name": "first-curated"}
        catalogs = {
            "custom.json": {"skills": [first]},
            "community.json": {"skills": [REVIEWED]},
        }
        rows = self.build(catalogs, ["custom.json", "community.json"])
        self.assertEqual(rows["example/project"]["name"], "first-curated")


if __name__ == "__main__":
    unittest.main()
