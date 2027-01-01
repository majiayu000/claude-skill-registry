'use strict';
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm'), {createHash}=require('node:crypto');
const {scoreCase}=require('./score.cjs');
function hash(bytes){return createHash('sha256').update(bytes).digest('hex');}
async function evaluate(repo, snapshot, {query,requirements,snapshot: provenance}, expected) {
  const read = name => fs.readFileSync(path.join(snapshot,name));
  const checked=(name,expectedHash)=>{
    const bytes=read(name);
    if (!/^[a-f0-9]{64}$/.test(expectedHash)||hash(bytes)!==expectedHash) throw Error('SHA-256 mismatch: '+name);
    return bytes;
  };
  const manifest=JSON.parse(checked('search-index-manifest.json',expected.full));
  const rawLite=JSON.parse(checked('search-index-lite.json',expected.lite));
  const taxonomy=JSON.parse(checked('category-taxonomy.json',expected.taxonomy));
  const source=JSON.parse(checked('merge-source.json',expected.provenance));
  if(!provenance||!['core','data','mirror'].every(k=>/^[a-f0-9]{40}$/.test(provenance[k]))||
     source.core_sha!==provenance.core||source.data_sha!==provenance.data) throw Error('Wrong source provenance');
  if (typeof query!=='string'||!query.trim()) throw Error('No search query');
  const installed=fs.readFileSync(path.join(repo,'docs/index.html'),'utf8');
  if (!installed.includes('fuse.js@7.0.0/dist/fuse.min.js')) throw Error('Site Fuse version changed');
  if (expected.fuse!=='e3621b53cb77b4ec306dec41ed95511e6dd80d17fae5a04f3e346d214b9f8f92') throw Error('Unexpected Fuse dependency digest');
  if(manifest.v!==rawLite.version||manifest.total_count!==rawLite.total_count) throw Error('Scope snapshots disagree');
  if(manifest.shards.length!==manifest.shard_count) throw Error('Shard counts disagree');
  const rawFull=[], paths=new Set();
  const key=r=>{
    const [owner,name,...folder]=r.i.split('/');
    if(!owner||!name||!r.b||r.missingInstall) return '';
    return [owner.toLowerCase(),name.toLowerCase(),...folder].join('/')+'|'+r.b;
  };
  const siteFiles = ['skill-source.js', 'app-render.js', 'artifact-api.js', 'search-results.js', 'app.js'];
  const siteCode = new Map(siteFiles.map(name => [
    name, fs.readFileSync(path.join(repo, 'docs/js', name))
  ]));
  const siteCodeSha256 = Object.fromEntries([...siteCode].map(([name, bytes]) => [name, hash(bytes)]));
  const script = name => siteCode.get(name).toString('utf8');
  const nodes=new Map();
  function dom(){return {textContent:'',innerHTML:'',value:'',dataset:{},classList:{add(){},remove(){},contains(){return false;},toggle(){}},addEventListener(){},setAttribute(){},removeAttribute(){},appendChild(){},querySelector:dom,insertAdjacentHTML(){}};}
  const node=id=>nodes.get(id)||nodes.set(id,dom()).get(id);
  const ctx=vm.createContext({rawFull,rawLite, taxonomy, version:manifest.v,total:manifest.total_count,query,
    document:{getElementById:node,querySelector:dom,querySelectorAll:()=>[],addEventListener(){},createElement:dom,documentElement:dom()},window:{},
    localStorage:{getItem:()=>null},performance:{now:()=>0},setTimeout,clearTimeout,fetch:()=>{throw Error('Offline evaluation must not fetch');}});
  for (const n of ['skill-source.js','app-render.js','artifact-api.js','search-results.js']) vm.runInContext(script(n),ctx);
  for (const [index,item] of manifest.shards.entries()) {
    const file=item.path;
    if (paths.has(file)||!/^search-shards\/part-\d+\.json$/.test(file)) throw Error('Invalid shard path');
    paths.add(file);
    const bytes=checked(file,item.sha256);
    if(bytes.length!==item.bytes) throw Error('Shard bytes differ');
    const payload=JSON.parse(bytes);
    ctx.validateSearchShardPayload(payload,item,index,manifest);
    for (const row of payload.s) rawFull.push(row);
  }
  if (rawFull.length!==manifest.total_count) throw Error('Full snapshot row count mismatch');
  const fuseFile='fuse.min.js';checked(fuseFile,expected.fuse);
  ctx.Fuse=require(path.join(snapshot,fuseFile));
  const app=script('app.js');
  const init=/\ninit\(\);\s*$/;
  if(!init.test(app)) throw Error('Unexpected Registry bootstrap');
  vm.runInContext(app.replace(init,''),ctx);
  const result=await vm.runInContext(`(async()=>{
    validateCategoryTaxonomy(taxonomy);
    configureCategoryTaxonomy(taxonomy);
    const lite=normalizeSearchIndex(rawLite);
    const full=normalizeSearchIndex({v:version,t:total,s:rawFull});
    state.index=lite;
    state.fuse=new Fuse(lite.s,CONFIG.FUSE_OPTIONS);
    elements.searchInput.value=query;
    let autoExpand=false;
    const realActivate=activateFullSearch;
    activateFullSearch=()=>{autoExpand=true};
    search(query);
    activateFullSearch=realActivate;
    const liteResults=state.results.slice(0,10).map(r=>r.item);
    loadFullSearchIndex=async()=>full;
    await activateFullSearch();
    if (state.fullSearchError) throw Error(state.fullSearchError);
    await state.pendingSearch;
    return {lite:lite.s,full:full.s,liteResults,fullResults:state.results.slice(0,10).map(r=>r.item),autoExpand};
  })()`,ctx);
  return {snapshot:provenance,siteCodeSha256,query,snapshotRows:{lite:result.lite.length,full:result.full.length},...scoreCase(requirements,result.lite.map(key),result.full.map(key),result.liteResults.map(key),result.fullResults.map(key)),autoExpand:result.autoExpand};
}
module.exports={evaluate,hash};
if(require.main===module) {
 const [repo,snapshot,fixture]=process.argv.slice(2);
 if(!repo||!snapshot||!fixture) {console.error('Usage: node evaluate.cjs <core-checkout> <snapshot-dir> <fixture.json>');process.exitCode=1;}
 else {
 const data=JSON.parse(fs.readFileSync(fixture));
 evaluate(path.resolve(repo),path.resolve(snapshot),data,data.sha256).then(v=>console.log(JSON.stringify(v,null,2))).catch(e=>{console.error(e.message);process.exitCode=1;});}
}
