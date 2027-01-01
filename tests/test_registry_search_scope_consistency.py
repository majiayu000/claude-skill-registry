"""A highlighted source must belong to the same full catalog before scoring."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_highlights_are_a_subset_of_the_full_source_population():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const { scoreCase } = require('./scripts/registry_search_eval/score.cjs');
const a = 'demo/sensor/guide|main', b = 'demo/meter/guide|main';
const label = [{ id: 'sensor', original: a }];
for (const key of [a, 'demo/sensor/Guide|main', 'demo/sensor/guide|Main']) {
    // Equal row counts do not mean the highlighted and full snapshots agree.
    const full = key === a ? [b] : [a];
    assert.throws(() => scoreCase(label, [key], full, [key], full),
        /Highlighted source missing from full snapshot/);
}
// Check the whole population, including rows unrelated to evaluated labels.
assert.throws(() => scoreCase(label, [a, b], [a], [a], [a]),
    /Highlighted source missing from full snapshot/);
const valid = scoreCase(label, ['', a, a], [b, a, a], [a, a], [b, a]);
assert.equal(valid.lite.recallAt10, 1);
assert.equal(valid.requirements[0].fullRank, 2);
assert.equal(scoreCase(label, [], [a], [], [a]).requirements[0].availability, 'full_only');
"""], cwd=ROOT, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
