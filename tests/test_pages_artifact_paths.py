"""The browser must resolve literal artifact names, not URL syntax."""

from pathlib import Path
import subprocess
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "docs" / "js" / "artifact-api.js"

HARNESS = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('node:fs').readFileSync(0, 'utf8');
vm.runInNewContext(source + '\n' + `
const sha256 = 'a'.repeat(64);
const searchEntry = { path: 'search-shards/part-000.json', count: 1, bytes: 10, sha256 };
const categoryPart = { ...searchEntry, path: 'categories/dev/part-000.json' };
const category = {
  name: 'Development', code: 'dev', count: 1, part_count: 1,
  largest_part_bytes: 10, path: 'categories/dev.json', manifest: 'categories/dev/manifest.json'
};
const checks = [
  ['search', 'search-shards/', path => validateSearchShardEntry({ ...searchEntry, path }, new Set())],
  ['search gzip', 'search-shards/', gzip_path =>
    validateSearchShardEntry({ ...searchEntry, gzip_path, gzip_bytes: 8 }, new Set())],
  ['category part', 'categories/', path => validateCategoryPartEntry({ ...categoryPart, path }, new Set())],
  ['category gzip', 'categories/', gzip_path =>
    validateCategoryPartEntry({ ...categoryPart, gzip_path, gzip_bytes: 8 }, new Set())],
  ['category pointer', 'categories/', path => validateCategoryIndexEntry({ ...category, path }, 'dev')],
  ['category manifest', 'categories/', manifest => validateCategoryIndexEntry({ ...category, manifest }, 'dev')]
];

const failures = [];
for (const [label, prefix, check] of checks) {
  for (const suffix of [
    '%2e%2e/other.json', 'part%2f001.json', 'part.json?preview=1', 'part.json#fragment',
    'part.json ', 'part.json\\\\', 'part.json\\t', 'part.json\\n', 'part\\r.json', 'a//b.json',
    '../other.json', './part.json'
  ]) {
    const path = prefix + suffix;
    try {
      check(path);
      failures.push([label, path]);
    } catch (error) {
      assert.match(error.message, /Invalid or duplicate|identity or path mismatch/);
    }
  }
}

validateSearchShardEntry(searchEntry, new Set());
validateSearchShardEntry({ ...searchEntry, gzip_path: searchEntry.path + '.gz', gzip_bytes: 8 }, new Set());
validateCategoryPartEntry(categoryPart, new Set());
validateCategoryPartEntry({ ...categoryPart, gzip_path: categoryPart.path + '.gz', gzip_bytes: 8 }, new Set());
validateCategoryIndexEntry(category, 'dev');

assert.equal(failures.length, 0, JSON.stringify(failures));
`, { assert });
"""


class BrowserArtifactPathTests(unittest.TestCase):
    def test_all_public_manifest_paths_are_literal_artifact_names(self):
        result = subprocess.run(
            ["node", "-e", HARNESS],
            input=SOURCE.read_text(encoding="utf-8"),
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
