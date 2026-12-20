"""Offline regression checks for the optional Pages plugin catalog."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_plugin_catalog_states_and_explicit_retry():
    result = subprocess.run(["node", "-e", r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const source = ['skill-source', 'artifact-api', 'app-render', 'search-results', 'app']
    .map(name => fs.readFileSync('docs/js/' + name + '.js', 'utf8')).join('\n')
    .replace(/\ninit\(\);\s*$/, '\n({ init, search })');
const settle = () => new Promise(resolve => setImmediate(resolve));
const ok = payload => ({ ok: true, json: async () => payload });
const sample = { name: 'Example pack', repo: 'team/demo', skills: ['Example'] };
const pack = { count: 1, plugins: [sample] };
const empty = { count: 0, plugins: [] };

function page(pluginResponse, stats = {}) {
    const requests = [];
    const nodes = new Map();
    function element() {
        const classes = new Set();
        return {
            innerHTML: '', value: '', listeners: {},
            classList: {
                add: key => classes.add(key), remove: key => classes.delete(key),
                contains: key => classes.has(key),
                toggle: (key, active) => active ? classes.add(key) : classes.delete(key)
            },
            addEventListener(name, callback) { this.listeners[name] = callback; },
            setAttribute() {}, removeAttribute() {}, querySelector: element,
            appendChild() {}, insertAdjacentHTML(_, html) { this.innerHTML += html; }
        };
    }
    const node = id => {
        if (!nodes.has(id)) nodes.set(id, element());
        return nodes.get(id);
    };
    const payloads = {
        'category-taxonomy.json': { schema_version: 1, taxonomy_schema_version: 2,
            updated_at: 'today', default_category: 'other', default_code: 'oth', category_count: 1,
            categories: [{ slug: 'other', code: 'oth', parent: '', display_name: 'Other' }] },
        'search-index-lite.json': { v: 'today', t: 1,
            s: [{ n: 'Example', i: 'team/repo/example', c: 'oth', r: 1, d: 'Demo', g: [] }] },
        'stats.json': stats
    };
    const api = vm.runInNewContext(source, {
        document: { getElementById: node, querySelector: element, querySelectorAll: () => [],
            addEventListener() {}, createElement: element, documentElement: element() },
        localStorage: { getItem: () => null }, URLSearchParams, performance: { now: () => 0 },
        Fuse: function(items) { this.search = () => items.map(item => ({ item })); },
        fetch: async url => {
            requests.push(url);
            return url === 'plugins.json' ? pluginResponse() : ok(payloads[url] || {});
        }
    });
    const open = view => node('nav-tabs').listeners.click({ target: { closest: () => ({ dataset: { view } }) } });
    const retry = () => node('plugins-list').listeners.click({
        target: { closest: selector => selector === '[data-retry-plugins]' }
    });
    const hidden = id => node(id).classList.contains('hidden');
    return { ...api, requests, node, open, retry, hidden, html: () => node('plugins-list').innerHTML };
}

(async () => {
    for (const response of [
        () => { throw Error('offline'); },
        () => ({ ok: false, status: 503, json: async () => empty }),
        () => ({ ok: true, json: async () => { throw SyntaxError('bad JSON'); } }),
        ...[null, {}, { plugins: {} }, { plugins: [null] }, { plugins: [{ name: 'x' }] },
            { plugins: [{ ...sample, skills: 'oops' }] }, { count: 1, plugins: [] }].map(data => () => ok(data))
    ]) {
        const p = page(response);
        await p.init();
        await settle();
        p.open('plugins');
        assert(p.hidden('plugins-empty') && !p.hidden('plugins-list'));
        assert(p.html().includes('Could not load') && p.html().includes('data-retry-plugins'));
        p.open('stats');
        assert.strictEqual(p.node('stat-plugins').textContent, '—');
        p.search('Example');
        assert(!p.hidden('search-results') && p.node('search-results').innerHTML.includes('Example'));
        p.open('plugins');
        assert.strictEqual(p.requests.length, 6);
    }
    for (const catalog of [pack, empty]) {
        const p = page(() => ok(catalog), { total_plugins: 8 });
        await p.init();
        await settle();
        p.open('plugins');
        assert.strictEqual(p.hidden('plugins-empty'), catalog === pack);
        assert.strictEqual(p.hidden('plugins-list'), catalog === empty);
        assert.strictEqual(p.html().includes('Example pack'), catalog === pack);
        assert(!p.html().includes('data-retry-plugins'));
        assert.strictEqual(p.node('hero-stat-plugins').textContent, String(catalog.count));
        const previous = p.html();
        p.retry(); // A stale event must not replace a successfully loaded catalog.
        p.open('featured');
        p.open('plugins');
        assert.strictEqual(p.html(), previous);
        assert.strictEqual(p.requests.length, 6);
    }


    for (const [homepage, label] of [
        ['https://docs.example.org/start', 'Project website'],
        ['https://www.npmjs.com/package/@team/demo', 'npm'],
        ['https://npmjs.com.example.org/package/demo', 'Project website'],
        [null, null]
    ]) {
        const plugin = { ...sample, ...(homepage ? { homepage } : {}) };
        const p = page(() => ok({ count: 1, plugins: [plugin] }));
        await p.init();
        await settle();
        p.open('plugins');
        const html = p.html();
        if (homepage) {
            assert(html.includes('href="' + homepage + '"'));
            assert(html.includes('>' + label + ' →</a>'));
        } else {
            assert(!html.includes('>npm →</a>') && !html.includes('>Project website →</a>'));
        }
    }

    let finish;
    const p = page(() => new Promise(resolve => { finish = resolve; }), { total_plugins: 8 });
    const startup = p.init();
    p.open('plugins');
    await settle();
    assert(p.hidden('loading') && p.hidden('featured-section') && !p.hidden('plugins-section'));
    assert(p.hidden('plugins-empty') && p.html().includes('Loading plugins'));
    assert.strictEqual(p.node('hero-stat-plugins').textContent, '8');
    p.search('Example');
    assert(!p.hidden('search-results') && p.node('search-results').innerHTML.includes('Example'));
    finish({ ok: false, status: 404, json: async () => pack });
    await startup;
    await settle();
    assert(p.hidden('plugins-section') && !p.hidden('search-results'));
    p.open('plugins');
    assert(p.html().includes('data-retry-plugins'));
    const retry = p.retry();
    p.retry();
    assert(p.html().includes('Loading plugins') && p.hidden('plugins-empty'));
    p.open('stats');
    assert.strictEqual(p.node('stat-plugins').textContent, '8');
    finish(ok(pack));
    await retry;
    assert(p.hidden('plugins-section') && !p.hidden('stats-section'));
    assert.strictEqual(p.node('stat-plugins').textContent, '1');
    p.open('plugins');
    assert(p.html().includes('Example pack') && !p.html().includes('data-retry-plugins'));
    p.retry();
    assert.strictEqual(p.requests.length, 7);
    assert.strictEqual(p.requests.filter(url => url === 'plugins.json').length, 2);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
