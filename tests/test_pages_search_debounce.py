"""Exercise the Pages search event handlers without real timers or network access."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_newer_actions_supersede_pending_search_input():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const nodes = new Map();
function node(id) {
    if (!nodes.has(id)) {
        const classes = new Set();
        nodes.set(id, {
            value: '', listeners: {}, querySelector: node, setAttribute() {},
            addEventListener(event, listener) { this.listeners[event] = listener; },
            classList: {
                add: name => classes.add(name), remove: name => classes.delete(name),
                contains: name => classes.has(name),
                toggle: (name, force) => force ? classes.add(name) : classes.delete(name)
            }
        });
    }
    return nodes.get(id);
}

const timers = new Map();
let nextId = 0;
function flush() {
    for (const [id, fn] of [...timers]) {
        if (timers.delete(id)) fn();
    }
}
const context = vm.createContext({
    document: {
        documentElement: node('root'), getElementById: node, querySelector: node,
        querySelectorAll: () => [], addEventListener() {}
    },
    localStorage: { getItem: () => null },
    performance: { now: () => 0 },
    setTimeout(fn) { timers.set(++nextId, fn); return nextId; },
    clearTimeout(id) { timers.delete(id); }
});
for (const file of ['skill-source', 'app-render', 'search-results', 'app']) {
    const source = fs.readFileSync('docs/js/' + file + '.js', 'utf8');
    vm.runInContext(source.replace(/\ninit\(\);\s*$/, ''), context);
}
const state = vm.runInContext('state', context);
const queries = [];
const requests = [];
state.index = { s: [], isLite: true, t: 10 };
state.fuse = { search(query) { queries.push(query); return []; } };
context.fetch = async url => { requests.push(url); throw Error('offline'); };
const input = node('search-input');
function type(value) {
    input.value = value;
    input.listeners.input({ target: input });
}

(async () => {
    // A pending timer reads the live field. Neither that timer, a pause while
    // choosing an IME candidate nor confirmation Enter should expand the index.
    type('prefix');
    input.listeners.compositionstart?.({ target: input });
    input.value = 'shuju';
    flush();
    await context.waitForSearchCompletion();
    assert.deepEqual(queries, [], 'a queued search used preedit text');
    input.listeners.input({ target: input, isComposing: true });
    flush();
    await context.waitForSearchCompletion();
    input.listeners.keydown({ key: 'Enter', target: input, isComposing: true });
    await context.waitForSearchCompletion();
    input.value = '数据';
    input.listeners.compositionend?.({ target: input });
    input.listeners.keydown({ key: 'Enter', target: input, isComposing: false, keyCode: 229 });
    await context.waitForSearchCompletion();
    assert.deepEqual(queries, [], 'choosing a candidate should not submit a query');
    assert.deepEqual(requests, []);
    flush();
    await context.waitForSearchCompletion();
    assert.deepEqual(queries, ['数据']);
    assert.deepEqual(requests, ['search-index.json'], 'a committed miss still expands once');

    // A final input event can follow compositionend; a later click wins.
    input.listeners.compositionstart({ target: input });
    input.value = '検索';
    input.listeners.compositionend({ target: input });
    type('検索');
    node('nav-tabs').listeners.click({ target: { closest: () => ({ dataset: { view: 'favorites' } }) } });
    flush();
    assert.equal(state.currentView, 'favorites');
    assert.deepEqual(queries, ['数据']);
    assert.deepEqual(requests, ['search-index.json']);

    // A cancelled candidate should neither drop pending typing nor retry it.
    type('pending');
    for (let attempt = 0; attempt < 2; attempt++) {
        input.listeners.compositionstart({ target: input });
        type('pending-kana');
        flush();
        input.value = 'pending';
        input.listeners.compositionend({ target: input });
        flush();
        await context.waitForSearchCompletion();
        assert.deepEqual(queries, ['数据', 'pending']);
    }
    queries.length = 0;
    requests.length = 0;

    for (const view of ['featured', 'leaderboard', 'stats', 'plugins', 'favorites']) {
        type('draft');
        node('nav-tabs').listeners.click({ target: { closest: () => ({ dataset: { view } }) } });
        flush();
        assert.equal(state.currentView, view, 'a stale input must not reopen Featured');
    }
    assert.equal(node('favorites-section').classList.contains('hidden'), false);
    assert.deepEqual(queries, []);

    type('early');
    type('latest');
    assert.deepEqual(queries, [], 'typing is still debounced');
    flush();
    await context.waitForSearchCompletion();
    assert.deepEqual(queries, ['latest']);

    type('submitted');
    input.listeners.keydown({ key: 'Enter', target: input });
    await context.waitForSearchCompletion();
    assert.equal(node('search-all-btn').textContent, 'Retry Search all');
    flush();
    await context.waitForSearchCompletion();
    assert.equal(requests.length, 2, 'a fast failure must not trigger an automatic retry');
    assert.deepEqual(queries, ['latest', 'submitted']);

    type('discarded');
    node('quick-tags').listeners.click({
        target: { classList: { contains: name => name === 'tag' }, dataset: { query: 'python' } }
    });
    await context.waitForSearchCompletion();
    flush();
    await context.waitForSearchCompletion();
    assert.deepEqual(queries, ['latest', 'submitted', 'python']);
    assert.equal(requests.length, 3);

    type('catalog');
    await node('search-all-btn').listeners.click();
    assert.equal(state.currentQuery, 'catalog', 'Search all should use the newest text immediately');
    flush();
    await context.waitForSearchCompletion();
    assert.deepEqual(queries, ['latest', 'submitted', 'python', 'catalog']);
    assert.equal(requests.length, 4);

    await node('search-all-btn').listeners.click();
    assert.deepEqual(requests, Array(5).fill('search-index.json'), 'an explicit retry still works');

    // Narrowing the old query would miss in highlights. The visible input
    // already matches, so changing a filter should not start a shard load.
    queries.length = requests.length = 0;
    const rows = [
        { n: 'Draft', i: 'acme/doc', r: 2 },
        { n: 'Charts', i: 'acme/chart', r: 100 }
    ];
    state.isLoading = false;
    state.index.s = rows;
    state.fuse.search = query => {
        queries.push(query);
        return rows.filter(item => item.n.toLowerCase() === query).map(item => ({ item }));
    };
    type('Draft');
    flush();
    type('Charts');
    const stars = node('stars-filter');
    stars.value = '100+';
    stars.listeners.change({ target: stars });
    await context.waitForSearchCompletion();
    assert.equal(state.currentQuery, 'charts');
    assert.equal(state.results[0].item.i, 'acme/chart');
    flush();
    assert.deepEqual(queries, ['draft', 'charts']);
    assert.deepEqual(requests, []);

    // A queued clear still leaves the stars filter applied. A genuine
    // subsequent miss must still trigger the usual single expansion.
    type('');
    stars.value = '10+';
    stars.listeners.change({ target: stars });
    await context.waitForSearchCompletion();
    flush();
    assert.equal(state.currentQuery, '');
    assert.equal(state.results.length, 1);
    assert.deepEqual(requests, []);
    type('Unknown');
    node('clear-filters').listeners.click();
    await context.waitForSearchCompletion();
    flush();
    await context.waitForSearchCompletion();
    assert.deepEqual(queries, ['draft', 'charts', 'unknown']);
    assert.deepEqual(requests, ['search-index.json']);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
