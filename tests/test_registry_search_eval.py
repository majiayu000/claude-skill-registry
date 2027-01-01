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


def test_probe_checks_shard_identity_even_when_hashes_match():
    run_node("""
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path');
const {evaluate, hash} = require('./scripts/registry_search_eval/evaluate.cjs');
const snapshot = path.resolve('synthetic-probe-snapshot');
const versions = {core:'1'.repeat(40), data:'2'.repeat(40), mirror:'3'.repeat(40)};
const shard = 'search-shards/part-000.json';
const valid = {schema_version:1,v:'v1',part:0,part_count:1,count:1,s:[{i:'demo/demo',b:'main'}]};
const read = fs.readFileSync;
async function probe(changes) {
  const bytes = payload => Buffer.from(JSON.stringify(payload));
  const part = bytes({...valid,...changes});
  const item = {path:shard,count:1,bytes:part.length,sha256:hash(part)};
  const files = new Map([
    [shard,part],
    ['search-index-manifest.json',bytes({v:'v1',total_count:1,shard_count:1,shards:[item]})],
    ['search-index-lite.json',bytes({version:'v1',total_count:1})],
    ['category-taxonomy.json',bytes({})],
    ['merge-source.json',bytes({core_sha:versions.core,data_sha:versions.data})]
  ]);
  const expected = {full:hash(files.get('search-index-manifest.json')),
    lite:hash(files.get('search-index-lite.json')),taxonomy:hash(files.get('category-taxonomy.json')),
    provenance:hash(files.get('merge-source.json')),
    fuse:'e3621b53cb77b4ec306dec41ed95511e6dd80d17fae5a04f3e346d214b9f8f92'};
  fs.readFileSync = function(file,...rest) {
    const relative = path.relative(snapshot,file).split(path.sep).join('/');
    if (files.has(relative)) return files.get(relative);
    if (relative === 'fuse.min.js') throw Error('Reached ranking dependency');
    return read.call(this,file,...rest);
  };
  try { await evaluate(process.cwd(),snapshot,{query:'demo',requirements:[],snapshot:versions},expected); }
  finally { fs.readFileSync = read; }
}
(async()=>{
  for (const changes of [{v:'stale'},{part:1},{part_count:2},{count:2},{schema_version:2}]) {
    await assert.rejects(probe(changes),/Search shard (identity.*count mismatch|schema_version must be 1)/);
  }
  await assert.rejects(probe({}),/Reached ranking dependency/);
})().catch(e=>{console.error(e);process.exitCode=1;});
""")
