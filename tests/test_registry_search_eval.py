"""The offline probe scores scope, source alignment, and relevance separately."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_node(script):
    result = subprocess.run(
        ["node", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=20
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_catalog_scope_and_rank_are_separate():
    run_node("""
const assert = require('node:assert/strict');
const {scoreCase} = require('./scripts/registry_search_eval/score.cjs');
const A = 'demo/a/path|main', B = 'demo/b/path|main', C = 'demo/c/path|main';
const M = 'mirror/b/path|main', other = 'unrelated/b/path|main';
const items = [
  {id:'a',original:'Demo/A/path|main'},
  {id:'b',original:B,verifiedEquivalent:[M]},
  {id:'c',original:C},
];
const result = scoreCase(items,[A,other],[A,M,other],[other,A],[other,M,A]);
assert.deepEqual(result.requirements.map(r=>r.availability),['highlighted','full_only','unaligned']);
assert.equal(result.requirements[1].originalInFull,false);
assert.equal(result.requirements[1].verifiedCopyInFull,true);
assert.equal(result.requirements[1].liteRank,null);
assert.equal(result.requirements[1].fullRank,2);
assert.equal(result.lite.hitAt1,false);
assert.equal(result.lite.recallAt10,1/3);
assert.equal(result.full.recallAt10,2/3);
assert.equal(result.full.fullCoverageAt10,false);
assert.equal(scoreCase(items.slice(0,2),[A],[A,M],[A],[M,A]).full.fullCoverageAt10,true);
// Repository-case-normalized duplicate keys can survive the site's grouping.
const repeated = scoreCase(items.slice(0,2),[A],[A,M],[A,A],[M,M,A]);
assert.equal(repeated.lite.hitAt1,true);
assert.equal(repeated.requirements[1].fullRank,1);
assert.equal(repeated.requirements[0].fullRank,3);

assert.throws(()=>scoreCase([...items,{id:'d',original:M}],[],[],[],[]),/multiple requirements/);
assert.throws(()=>scoreCase([],[],[],[],[]),/No requirements/);
""")


def test_root_install_preserves_branch_case():
    run_node("""
const assert = require('node:assert/strict');
const {scoreCase} = require('./scripts/registry_search_eval/score.cjs');
const upper = 'demo/repo|Release/V1', lower = 'demo/repo|release/V1';
const item = {id:'a',original:'Demo/Repo|Release/V1'};
const exact = scoreCase([item],[upper],[upper],[upper],[upper]);
assert.equal(exact.requirements[0].originalInFull,true);
assert.equal(exact.lite.hitAt1,true);
const miss = scoreCase([item],[lower],[lower],[lower],[lower]);
assert.equal(miss.requirements[0].availability,'unaligned');
assert.equal(miss.full.recallAt10,0);
const both = scoreCase([item,{id:'b',original:lower}],[],[upper,lower],[],[lower,upper]);
assert.deepEqual(both.requirements.map(row=>row.fullRank),[2,1]);
const mirror = {id:'c',original:'source/demo/path|main',verifiedEquivalent:['Demo/Repo|Dev']};
// A malformed fixture must not silently reduce recall or be hidden by an original hit.
for (const bad of ['Demo/Repo|', 'Demo/Repo/path|   ']) {
  assert.throws(()=>scoreCase([item,{id:'bad',original:bad}],[upper],[upper],[upper],[upper]),/Missing source branch/);
  assert.throws(()=>scoreCase([{...item,verifiedEquivalent:[bad]}],[upper],[upper],[upper],[upper]),/Missing source branch/);
}
const key = 'demo/repo|Dev';
assert.equal(scoreCase([mirror],[],[key],[],[key]).requirements[0].verifiedCopyInFull,true);
assert.throws(()=>scoreCase([item,{id:'d',original:upper}],[],[],[],[]),/multiple requirements/);
""")


def test_probe_rejects_stale_snapshot_before_rank():
    run_node("""
const assert = require('node:assert/strict');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const {evaluate} = require('./scripts/registry_search_eval/evaluate.cjs');
const dir = fs.mkdtempSync(path.join(os.tmpdir(),'registry-eval-test-'));
fs.writeFileSync(path.join(dir,'search-index-manifest.json'),'{}');
assert.rejects(evaluate(process.cwd(),dir,{query:'demo',requirements:[]},{full:'0'.repeat(64)}),/SHA-256 mismatch/)
  .finally(()=>fs.rmSync(dir,{recursive:true,force:true}))
  .catch(error=>{console.error(error);process.exitCode=1;});
""")
