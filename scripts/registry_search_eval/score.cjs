'use strict';
function sourceKey(key) {
  if(typeof key!=='string'||!key.includes('|')) throw Error('Invalid source key');
  const separator=key.indexOf('|');
  if (!key.slice(separator + 1).trim()) throw Error('Missing source branch');
  const [owner,name,...rest]=key.slice(0,separator).split('/');
  if(!owner||!name) throw Error('Invalid repository and path');
  return [owner.toLowerCase(),name.toLowerCase(),...rest].join('/')+key.slice(separator);
}
function scoreCase(requirements, lite, full, topLite, topFull) {
  const fullKeys = new Set(full);
  const liteKeys = new Set(lite);
  for (const key of liteKeys) {
    // An empty key means no usable source identity, not an identifiable source.
    if (key && !fullKeys.has(key)) throw Error('Highlighted source missing from full snapshot: ' + key);
  }
  const ranks = ranked => {
    const firstRanks = new Map();
    for (const [index, key] of ranked.slice(0, 10).entries()) {
      if (!firstRanks.has(key)) firstRanks.set(key, index + 1);
    }
    return firstRanks;
  };
  const lr = ranks(topLite), fr = ranks(topFull);
  const ids=new Set(), sources=new Set();
  const rows=requirements.map(({id,original,verifiedEquivalent=[]})=>{
    if (!id || !original || ids.has(id)) throw Error('Invalid requirement identity');
    ids.add(id);
    const keys=[original,...verifiedEquivalent].map(sourceKey);
    for (const k of keys) {
      if (sources.has(k)) throw Error('Source assigned to multiple requirements');
      sources.add(k);
    }
    const rank=map=>Math.min(...keys.map(k=>map.get(k)??11));
    const aligned=keys.some(k=>fullKeys.has(k));
    return {id,availability:keys.some(k=>liteKeys.has(k))?'highlighted':aligned?'full_only':'unaligned',
      originalInFull:fullKeys.has(keys[0]),verifiedCopyInFull:keys.slice(1).some(k=>fullKeys.has(k)),
      liteRank:rank(lr)<11?rank(lr):null,fullRank:rank(fr)<11?rank(fr):null};
  });
  if (!rows.length) throw Error('No requirements');
  const metrics=k=>({hitAt1:rows.some(r=>r[k]===1),recallAt10:rows.filter(r=>r[k]!==null).length/rows.length,
    fullCoverageAt10:rows.every(r=>r[k]!==null)});
  return {required:rows.length,lite:metrics('liteRank'),full:metrics('fullRank'),requirements:rows};
}
module.exports={scoreCase};
