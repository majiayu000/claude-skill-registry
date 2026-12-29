"""The listed dialog resolves full metadata while keeping search previews bounded."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_search_index as search  # noqa: E402


def test_listed_detail_uses_selected_winning_description(tmp_path):
    full = "Synthetic project steps. " * 23 + (
        "Requires a hosted account. Confirm before sending data to <provider> & paying fees."
    )

    def row(label, branch, description, tier, stars):
        return dict(name=label, repo="fixture/repo", path="skills/" + label,
                    install="fixture/repo/skills/" + label, description=description,
                    category="development", stars=stars, branch=branch, tier=tier)

    rows = [
        row("listed", "Release/V2", full, "listed", 5),
        row("listed", "main", "Short listed requirement.", "listed", 3),
        row("listed", "Release/V2", "Losing shorter record.", "listed", 1),
        row("archive", "main", full, "archived", 4),
    ]
    stats = search.build_search_index(rows, tmp_path)

    def read(path):
        return json.loads((tmp_path / path).read_text(encoding="utf-8"))

    def target(items):
        return next(r for r in items if r.get("install", r.get("i")) == rows[0]["install"]
                    and r.get("branch", r.get("b")) == rows[0]["branch"])

    views = {
        "mini": read("search-shards/part-000.json")["s"],
        "lite": read("search-index-lite.json")["skills"],
        "featured": read("featured.json")["skills"],
        "category": read("categories/development/part-000.json")["skills"],
    }
    assert stats["indexed_skill_count_scan_shape"] == 3
    # Highlighted records retain their lite search description in Search all.
    assert target(views["mini"])["d"] == full[:177] + "..."
    assert target(views["lite"])["description"] == full[:177] + "..."
    assert target(views["featured"])["description"] == target(views["category"])["description"] == full[:497] + "..."
    assert all("listed_description" not in r and "_listed_description" not in r
               for records in views.values() for r in records)
    details = [r for p in (tmp_path / "skill-detail-shards").glob("*.json")
               for r in json.loads(p.read_text(encoding="utf-8"))["skills"]]
    winner = target(details)
    assert winner["listed_description"] == full
    assert winner["security_status"] == winner["install_status"] == "unknown"
    assert all("listed_description" not in r for r in details if r.get("tier") != "listed")
    assert read("page-catalog.json")["count"] == 0
    subprocess.run(["node", "-e", DIALOG], cwd=ROOT, text=True, check=True, timeout=20,
                   input=json.dumps(dict(**views, detail=details, full=full)))


DIALOG = r"""
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const data = JSON.parse(fs.readFileSync(0, 'utf8'));
const nodes = new Map();
let notice = null, paragraph = {}, markup = '';
let pending = [];
const get = id => {
    if (id === 'listed-skill-requirements') return notice;
    if (!nodes.has(id)) nodes.set(id, {innerHTML: '', dataset: {},
        classList: {add() {}, remove() {}, toggle() {}}, addEventListener() {},
        querySelector: () => get('child'), setAttribute() {}, removeAttribute() {}});
    return nodes.get(id);
};
Object.defineProperty(get('modal-body'), 'innerHTML', {get: () => markup, set(html) {
    markup = html;
    paragraph = {textContent: html.match(/<p style="margin-bottom: 1rem; color: var\(--text-secondary\);">([^<]*)<\/p>/)?.[1]};
    notice = html.includes('id="listed-skill-requirements"') ? {previousElementSibling: paragraph, remove() {notice = null;}} : null;
}});
const ctx = {document: {getElementById: get, querySelector: () => get('query'), documentElement: get('root'),
    querySelectorAll: () => [], addEventListener() {}}, localStorage: {getItem: () => null},
    window: {}, console, setTimeout, clearTimeout};
vm.createContext(ctx);
for (const file of ['skill-source', 'app-render', 'app']) {
    vm.runInContext(fs.readFileSync('docs/js/' + file + '.js', 'utf8').replace(/\ninit\(\);\s*$/, ''), ctx);
}
ctx.fetchJson = path => new Promise((resolve, reject) => pending.push({path, resolve, reject}));
ctx.findSimilarSkills = () => [];
const input = 'fixture/repo/skills/listed', branch = 'Release/V2';
const match = r => (r.install || r.i) === input && (r.branch || r.b) === branch;
const winner = data.detail.find(match);
const click = b => ctx.showSkillDetail({dataset: {install: input, branch: b || branch}});
function set(route) {
    ctx.rows = data[route];
    vm.runInContext('state.index={s:[]};state.results=[];state.featured=[];state.categoryCache={};', ctx);
    vm.runInContext({
        mini: 'state.results=rows.map(item=>({item}));',
        lite: 'state.index.s=rows.map(normalizeSkillRecord);',
        featured: 'state.featured=rows;',
        category: 'state.categoryCache={dev:rows.map(normalizeSkillRecord)};'
    }[route],ctx);
}
const tick = () => new Promise(resolve => setImmediate(resolve));
(async () => {
    for (const route of ['mini','lite','featured','category']) {
        set(route); await click();
        assert(markup.includes('not archived or verified')); assert(!markup.includes('npx skills add'));
        assert(!paragraph.textContent.includes('paying fees.'),route);
        assert(notice, route);
        assert.equal(pending.length,1);
        const req = pending.shift(); assert.equal(req.path,'skill-detail-shards/'+winner.id[0]+'.json');
        req.resolve({skills:data.detail}); await tick();
        assert.equal(paragraph.textContent,data.full,route); assert.equal(notice,null);
    }
    set('lite');
    for (const bad of ['old artifact','other branch','other path','wrong ID','archived','fetch error']) {
        await click(); const req = pending.shift();
        if (bad === 'fetch error') req.reject(new Error('offline'));
        else {
            const row = {...winner};
            if (bad === 'old artifact') delete row.listed_description;
            if (bad === 'other branch') row.branch = 'main';
            if (bad === 'other path') row.install += '/different';
            if (bad === 'wrong ID') row.id += 'x';
            if (bad === 'archived') delete row.tier;
            req.resolve({skills:[row]});
        }
        await tick(); assert(notice, bad); assert(!paragraph.textContent.includes('paying fees.'),bad);
    }
    // Mixed-generation loads can provide a full category/featured description already.
    const natural = 'A'.repeat(181) + ' Requires approval.';
    ctx.rows = [{...data.featured.find(match), description: natural}];
    vm.runInContext('state.index = {s: []}; state.results = []; state.categoryCache = {}; state.featured = rows;', ctx);
    await click(); assert.equal(pending.length,0); assert.equal(paragraph.textContent,natural); assert.equal(notice,null);
    set('lite');
    await click(); const stale = pending.shift();
    await click('main'); assert.equal(pending.length,0); assert.equal(notice,null);
    assert.equal(paragraph.textContent,'Short listed requirement.');
    stale.resolve({skills:[winner]}); await tick();
    assert.equal(paragraph.textContent,'Short listed requirement.');
})().catch(e => {console.error(e); process.exitCode = 1;});
"""
