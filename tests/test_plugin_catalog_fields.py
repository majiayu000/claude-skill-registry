"""Keep the generated plugin catalog consumable by the Pages collection reader."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from plugin_index import (  # noqa: E402
    PluginIndexError,
    build_plugins_index,
    load_plugins_with_fallback,
)


class PluginCatalogFieldsTests(unittest.TestCase):
    def test_bad_collection_preserves_the_last_valid_catalog(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            good = {"name": "Working", "repo": "demo/working"}
            build_plugins_index([good], root)
            output = root / "plugins.json"
            before = output.read_bytes()

            for field, bad in (("skills", "guide"), ("commands", {}), ("hooks", False), ("tags", 1)):
                with self.subTest(field=field):
                    row = {"name": "Second", "repo": "demo/second", field: bad}
                    with self.assertRaises(PluginIndexError) as error:
                        build_plugins_index([good, row], root)
                    self.assertEqual(error.exception.kind, "invalid_shape")
                    self.assertEqual(error.exception.path, output)
                    self.assertIn(f"plugins[1].{field}", error.exception.detail)
                    self.assertEqual(output.read_bytes(), before)

    def test_source_rejects_bad_collection_without_using_registry_fallback(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            plugin = {"name": "Working", "repo": "demo/working"}
            registry = root / "registry.json"
            registry.write_text(json.dumps({"plugins": [plugin]}), encoding="utf-8")
            (root / "plugins.json").write_text(
                json.dumps({"plugins": [{**plugin, "commands": "build"}]}), encoding="utf-8"
            )
            with self.assertRaises(PluginIndexError) as error:
                load_plugins_with_fallback(root, registry)
            self.assertEqual(error.exception.source, "plugin_source")

    def test_optional_collections_round_trip(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            row = {
                "name": "Working",
                "repo": "demo/working",
                "skills": [],
                "commands": ["build"],
                "tags": None,
            }
            build_plugins_index([row], root)
            self.assertEqual(load_plugins_with_fallback(root, root / "registry.json"), [row])
