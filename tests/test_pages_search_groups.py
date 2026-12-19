"""Exercise content-group result selection using the real browser functions."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_search_groups_preserve_matching_sources_and_filters():
    result = subprocess.run(["node", "-e", r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const nodes = new Map();
function element() {
    const classes = new Set();
    return {
        textContent: '', innerHTML: '', value: '', dataset: {},
        classList: {
            add: name => classes.add(name), remove: name => classes.delete(name),
            contains: name => classes.has(name),
            toggle: (name, force) => force ? classes.add(name) : classes.delete(name)
        },
        addEventListener() {}, setAttribute() {}, removeAttribute() {},
        appendChild() {}, querySelector: () => element(),
        insertAdjacentHTML(_, html) { this.innerHTML += html; }
    };
}
const node = id => {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
};
const context = {
    document: {
        getElementById: node, querySelector: () => element(), querySelectorAll: () => [],
        addEventListener() {}, createElement: () => element(), documentElement: element()
    },
    localStorage: { getItem: () => null },
    performance: { now: () => 0 }, console: { error() {} }, setTimeout, clearTimeout,
    fetch: async () => ({ ok: true, json: async () => ({}) })
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('docs/js/skill-source.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('docs/js/app-render.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('docs/js/search-results.js', 'utf8'), context);
const app = fs.readFileSync('docs/js/app.js', 'utf8');
// Load the real functions/listeners, but control when initialization completes.
vm.runInContext(app.replace(/\ninit\(\);\s*$/, ''), context);

(async () => {
    vm.runInContext(`
        state.index = { isLite: false, t: 4, s: [
            { n: 'Review', i: 'acme/matching-copy', c: 'dev', r: 1, canonical_id: 'group-a' },
            { n: 'Review', i: 'acme/other-copy', c: 'dev', r: 99, canonical_id: 'group-a' },
            { n: 'Review', i: 'acme/different-body', c: 'dev', r: 2, canonical_id: 'group-b' },
            { n: 'Review', i: 'acme/security-copy', c: 'sec', r: 3, canonical_id: 'group-a' }
        ] };
        state.fuse = { search: () => state.index.s.map((item, score) => ({ item, score })) };
    `, context);
    context.search('review');
    assert.strictEqual(node('result-count').textContent, '2 results');
    assert.deepStrictEqual(Array.from(vm.runInContext('state.results.map(r => r.item.i)', context)),
        ['acme/matching-copy', 'acme/different-body']);
    vm.runInContext("state.currentCategory = 'sec'", context);
    context.search('review');
    assert.strictEqual(node('result-count').textContent, '1 results');
    assert.strictEqual(vm.runInContext('state.results[0].item.i', context), 'acme/security-copy');
    vm.runInContext("state.currentCategory = ''; state.currentQuery = ''; state.currentSort = 'stars'", context);
    await context.searchWithFiltersOnly();
    assert.strictEqual(node('result-count').textContent, '2 results');
    assert.strictEqual(vm.runInContext('state.results[0].item.i', context), 'acme/other-copy');
    // The category describes capability, not the publisher of the displayed copy.
    const official = { name: 'Review', install: 'Studio/skills/review', category: 'dev',
        canonical_id: 'shared', is_canonical: true, stars: 5 };
    const copy = { n: 'Review', i: 'studio-labs/skills/review', c: 'off',
        canonical_id: 'shared', is_canonical: false, r: 3 };
    const local = { n: 'Other', i: 'local/dev/review', c: 'dev', r: 0 };
    const records = [context.normalizeSkillRecord(official), copy, local];
    context.records = records;
    context.loadCommunityData = () => {};
    context.loadSkillSourceCopies = () => {};
    node('source-filter').options = [{ textContent: '' }];
    vm.runInContext("state.index.s = records; state.currentQuery = ''; state.currentSort = 'relevance'", context);
    context.configureSourceFilter({ schema_version: 1, official_source_owners: ['studio'] });
    assert.strictEqual(node('source-filter').disabled, false);
    assert(context.createSkillCard(official, true).includes('official-badge'));
    const mixed = { ...official, ...copy };
    assert(context.createSkillCard(mixed, true).includes('official-badge'));
    assert(!context.createSkillCard(mixed).includes('official-badge'));
    for (const skill of records) {
        const expected = skill === records[0];
        assert.strictEqual(context.createSkillCard(skill).includes('official-badge'), expected);
        assert.strictEqual(context.createLeaderboardCard(skill, 1).includes('official-badge'), expected);
        await context.showSkillDetail({ dataset: { install: skill.i } });
        assert.strictEqual(node('modal-body').innerHTML.includes('official-badge'), expected);
    }
    vm.runInContext("state.currentSourceFilter = 'community'", context);
    await context.searchWithFiltersOnly();
    assert.deepStrictEqual(Array.from(vm.runInContext('state.results.map(r => r.item.i)', context)), [copy.i]);
    context.search('review');
    assert.strictEqual(vm.runInContext('state.results[0].item.i', context), copy.i);

    const missing = context.normalizeSkillRecord({ name: 'Studio/skills' });
    assert(!context.createSkillCard(missing).includes('official-badge'));
    assert.strictEqual(context.applyAllFilters([{ item: missing }]).length, 0);

    // Filtering the only highlighted match must not fetch the full catalog.
    let downloads = 0;
    context.activateFullSearch = () => { downloads += 1; };
    vm.runInContext("state.index.isLite = true; state.index.s = records.slice(0, 1)", context);
    context.search('review');
    assert.strictEqual(vm.runInContext('state.results.length', context), 0);
    assert.strictEqual(downloads, 0);
    vm.runInContext("state.currentCategory = 'sec'", context);
    context.search('review');
    assert.strictEqual(downloads, 1, 'unrelated category misses still expand');
    vm.runInContext("state.index.isLite = false; state.index.s = records; state.currentCategory = ''", context);

    for (const owners of [undefined, [], 'studio', ['studio', 1], ['local']]) {
        context.configureSourceFilter({ schema_version: 1, official_source_owners: owners });
        assert.strictEqual(node('source-filter').disabled, true);
        assert(node('source-filter').options[0].textContent.includes('unavailable'));
        assert.strictEqual(vm.runInContext('state.currentSourceFilter', context), '');
        assert(!context.createSkillCard(records[0]).includes('official-badge'));
        context.search('review');
        assert.strictEqual(vm.runInContext('state.results.length', context), 2);
    }

    // Full search keeps source copies, but the four suggestions in the
    // dialog should point to other, independently matching skills.
    context.loadCommunityData = () => {};
    context.loadSkillSourceCopies = () => {};
    const selected = { n: 'Review', i: 'acme/selected', b: 'main', c: 'dev',
                       g: ['lint', 'types'], r: 10, canonical_id: 'current' };
    const copies = Array.from({ length: 4 }, (_, i) => ({ ...selected, i: 'fork/' + i }));
    const others = [
        { ...selected, i: 'acme/weaker', canonical_id: 'b', g: [], r: 1000 },
        { ...selected, i: 'acme/better', canonical_id: 'b', g: ['lint'], b: 'release/v2' },
        { ...selected, i: 'acme/other-body', canonical_id: 'c', g: ['types'], r: 0 },
        { ...selected, i: 'acme/tag-only', canonical_id: 'd', c: 'tst', g: ['lint'] },
        { ...selected, i: 'acme/category', canonical_id: 'e', g: [], r: 0 },
    ];
    async function suggestions(items) {
        context.items = items;
        vm.runInContext('state.index.s = items', context);
        await context.showSkillDetail({ dataset: { install: items[0].i, branch: items[0].b } });
        const html = node('modal-body').innerHTML;
        return Array.from(html.matchAll(/class="similar-card" data-install="([^"]+)" data-branch="([^"]+)"/g),
                          match => [match[1], match[2]]);
    }
    assert.deepStrictEqual(await suggestions([selected, ...copies, ...others]), [
        ['acme/better', 'release/v2'], ['acme/other-body', 'main'],
        ['acme/tag-only', 'main'], ['acme/category', 'main'],
    ]);
    assert.deepStrictEqual(await suggestions([selected, ...copies]), []);
    assert(!node('modal-body').innerHTML.includes('Similar skills'));

    // Popularity breaks ties, but is not evidence of a related skill.
    const unrelated = { ...selected, i: 'acme/popular', canonical_id: 'x', c: 'ops', g: ['deploy'], r: 5000 };
    assert.deepStrictEqual(await suggestions([selected, unrelated]), []);
    assert(!node('modal-body').innerHTML.includes('Similar skills'));
    // Two missing category values are not a match either.
    assert.deepStrictEqual(await suggestions([
        { ...selected, c: undefined }, { ...unrelated, c: undefined, r: 0 },
    ]), []);
    const byTag = { ...unrelated, i: 'acme/tag', canonical_id: 'y', g: ['lint'], r: 0 };
    const starred = { ...byTag, i: 'acme/starred', canonical_id: 'z', r: 1 };
    assert.deepStrictEqual(await suggestions([selected, unrelated, byTag, starred, others[4]]), [
        ['acme/starred', 'main'], ['acme/tag', 'main'], ['acme/category', 'main'],
    ]);

    // Preserve individual sources when an older artifact has no group IDs.
    const legacy = { ...selected, canonical_id: undefined };
    assert.deepStrictEqual(await suggestions([
        legacy, { ...legacy, i: 'acme/a' }, { ...legacy, i: 'acme/b' },
        { ...legacy, i: 'acme/a', b: 'next' }, { ...legacy, i: 'Acme/A' },
    ]), [['acme/a', 'main'], ['acme/b', 'main'], ['acme/a', 'next'], ['Acme/A', 'main']]);

})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
