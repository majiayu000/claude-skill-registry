"""A Stars or Tags filter can be selected before the search index arrives."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_early_filter_uses_the_loaded_index_unless_superseded():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = ['skill-source', 'artifact-api', 'app-render', 'search-results', 'app']
    .map(name => fs.readFileSync('docs/js/' + name + '.js', 'utf8')).join('\n');
const ok = data => ({ ok: true, json: async () => data });
const taxonomy = {
    schema_version: 1, taxonomy_schema_version: 2, updated_at: 'today',
    default_category: 'other', default_code: 'oth', category_count: 1,
    categories: [{ slug: 'other', code: 'oth', parent: '', display_name: 'Other' }]
};
const lite = {
    schema_version: 1, version: '1', updated_at: 'today', total_count: 7,
    raw_count: 7, included_count: 2, limit: 2, dedupe_key: 'install|branch',
    skills: [
        { n: 'Charts', i: 'acme/plot', c: 'oth', r: 2, g: ['数据'] },
        { n: 'Draft', i: 'acme/doc', c: 'oth', r: 10, g: ['write', 'C#', '#literal'] }
    ]
};

async function check(action, target, resultCount) {
    const nodes = new Map(), requests = [];
    function node(id) {
        if (nodes.has(id)) return nodes.get(id);
        const classes = new Set();
        const el = {
            value: '', textContent: '', innerHTML: '', listeners: {}, querySelector: node,
            addEventListener(name, handler) { this.listeners[name] = handler; },
            classList: { add: c => classes.add(c), remove: c => classes.delete(c),
                contains: c => classes.has(c), toggle: (c, v) => v ? classes.add(c) : classes.delete(c) },
            setAttribute() {}, removeAttribute() {}
        };
        nodes.set(id, el);
        return el;
    }
    let finish;
    const loaded = vm.runInNewContext(app, {
        document: { documentElement: node('root'), getElementById: node, querySelector: node,
            querySelectorAll: () => [], addEventListener() {} },
        localStorage: { getItem: () => null }, location: { search: '' }, URLSearchParams,
        performance: { now: () => 0 },
        fetch: async url => {
            requests.push(url);
            if (url === 'search-index-lite.json') return new Promise(resolve => { finish = resolve; });
            return ok(url === 'category-taxonomy.json' ? taxonomy : {});
        },
        Fuse: function() { this.search = () => { throw Error('No keyword'); }; }
    });
    const stars = node('stars-filter'), tags = node('tag-filter');
    if (Array.isArray(action)) {
        for (const value of action) {
            tags.value = value;
            tags.listeners.keydown({ key: 'Enter', target: tags, preventDefault() {} });
            assert.equal(tags.value, '');
        }
        const chips = node('active-tags').innerHTML;
        assert.equal((chips.match(/class="active-tag"/g) || []).length, 1);
        if (action[0] === '#数据') assert(chips.includes('data-tag="数据"'));
        if (action[0] === '#') assert(chips.includes('data-tag="#"'));
        if (action[0] === '##literal') assert(chips.includes('data-tag="#literal"'));
    } else {
        stars.value = action === 'empty' ? '500+' : '10+';
        stars.listeners.change({ target: stars });
        if (action === 'clear') node('clear-filters').listeners.click();
        if (action === 'tab') node('nav-tabs').listeners.click({
            target: { closest: () => ({ dataset: { view: 'featured' } }) }
        });
    }
    // Let any rejected, unawaited filter search reach the visible status.
    for (let i = 0; i < 6; i++) await Promise.resolve();
    assert.equal(node('result-count').textContent, '');
    finish(ok(lite));
    await loaded;
    assert.equal(requests.length, 6);
    assert.equal(node('result-count').textContent, resultCount);
    assert.equal(node('featured-section').classList.contains('hidden'), Boolean(resultCount));
    if (target) assert.equal(node('search-results').innerHTML.includes(target), true);
    if (action === 'empty') assert.equal(node('empty-state').classList.contains('hidden'), false);
}

(async () => {
    await check('stars', 'Draft', '1 results in highlighted index');
    await check(['数据'], 'Charts', '1 results in highlighted index');
    await check(['#数据'], 'Charts', '1 results in highlighted index');
    await check(['#数据', '数据'], 'Charts', '1 results in highlighted index');
    await check(['  #WrItE  ', 'write'], 'Draft', '1 results in highlighted index');
    await check(['C#', '#C#'], 'Draft', '1 results in highlighted index');
    await check(['#'], 'Draft', '1 results in highlighted index');
    await check(['##literal'], 'Draft', '1 results in highlighted index');
    await check('empty', '', '0 results in highlighted index');
    await check('clear', '', '');
    await check('tab', '', '');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_filter_disclosure_exposes_the_panel_state():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('docs/index.html', 'utf8');
const app = fs.readFileSync('docs/js/app.js', 'utf8');
const button = html.match(/<button [^>]*id="filter-toggle"[^>]*>/)[0];
const panel = html.match(/<div [^>]*id="advanced-filters"[^>]*>/)[0];
assert.match(button, /aria-controls="advanced-filters"/);
assert.match(button, /aria-expanded="false"/);
assert.match(panel, /class="[^"]*\bhidden\b/);

function classes(...names) {
    const set = new Set(names);
    return {
        contains: name => set.has(name),
        toggle(name, on = !set.has(name)) {
            if (on) set.add(name);
            else set.delete(name);
            return on;
        }
    };
}
let click;
const attrs = {};
const elements = {
    filterToggle: {
        classList: classes(),
        addEventListener(name, handler) { if (name === 'click') click = handler; },
        setAttribute(name, value) { attrs[name] = value; }
    },
    advancedFilters: { classList: classes('hidden') }
};
const start = app.indexOf("elements.filterToggle.addEventListener(");
assert.notEqual(start, -1);
vm.runInNewContext(app.slice(start, app.indexOf('\n});', start) + 4), { elements });
for (const open of [true, false, true, false]) {
    click();
    assert.equal(elements.advancedFilters.classList.contains('hidden'), !open);
    assert.equal(elements.filterToggle.classList.contains('active'), open);
    assert.equal(attrs['aria-expanded'], String(open));
}
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
