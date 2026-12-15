"""Exercise Registry startup and Favorites with simulated browser storage only."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_optional_favorites_storage_does_not_block_search_or_toggles():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const scripts = ['skill-source', 'app-render', 'artifact-api', 'search-results', 'app'].map(file =>
    fs.readFileSync('docs/js/' + file + '.js', 'utf8'));
const id = 'acme/demo/Review Kit';
const skill = { name: 'Review', install: id, category: 'development', tier: 'listed' };
const fixtures = {
    'search-index-lite.json': {
        schema_version: 1, version: 'test', updated_at: 'test', total_count: 2,
        included_count: 1, limit: 1, raw_count: 2, dedupe_key: 'install|branch', skills: [skill]
    },
    'category-taxonomy.json': {
        schema_version: 1, taxonomy_schema_version: 2, updated_at: 'test',
        default_category: 'development', default_code: 'dev', category_count: 1,
        categories: [{ slug: 'development', code: 'dev', display_name: 'Development', parent: '' }]
    },
    'featured.json': { skills: [skill] },
    'categories/index.json': { categories: [] },
    'stats.json': {},
    'plugins.json': { plugins: [] }
};

async function start(raw, fault = '') {
    const nodes = new Map();
    function node(name) {
        if (!nodes.has(name)) {
            const classes = new Set();
            nodes.set(name, {
                listeners: {}, value: '', innerHTML: '', setAttribute() {}, removeAttribute() {},
                querySelector: node, getAttribute: key => key === 'data-install' ? id : null,
                addEventListener(event, fn) { this.listeners[event] = fn; },
                classList: {
                    add: key => classes.add(key), remove: key => classes.delete(key),
                    contains: key => classes.has(key),
                    toggle: (key, force) => force ? classes.add(key) : classes.delete(key)
                }
            });
        }
        return nodes.get(name);
    }
    const requests = [], writes = [], errors = [];
    const storage = {
        getItem(key) {
            if (fault === 'read') throw Error('SecurityError');
            return key === 'skillFavorites' ? raw : null;
        },
        setItem(key, value) {
            writes.push([key, value]);
            if (fault === 'write') throw Error('QuotaExceededError');
        }
    };
    const context = vm.createContext({
        document: {
            documentElement: node('root'), getElementById: node, querySelector: node,
            querySelectorAll: () => [], addEventListener() {}
        },
        location: { search: '?q=review' },
        get localStorage() {
            if (fault === 'access') throw Error('SecurityError');
            return storage;
        },
        console: { error: (...args) => errors.push(args) }, performance: { now: () => 0 },
        fetch: async url => {
            requests.push(url);
            return { ok: true, json: async () => fixtures[url] };
        },
        Fuse: function (items) {
            this.search = query => items.filter(item => item.n.toLowerCase() === query).map(item => ({ item }));
        },
        URLSearchParams, setTimeout, clearTimeout
    });
    // The final expression in app.js starts init(); wait for the real startup.
    for (const script of scripts) await vm.runInContext(script, context);
    const state = vm.runInContext('state', context);
    assert.equal(errors.length, 0);
    assert.equal(state.isLoading, false);
    assert.equal(state.currentView, 'search');
    assert.equal(node('search-all-btn').disabled, false);
    assert.match(node('featured-list').innerHTML, /Review Kit/);
    assert.match(node('search-results').innerHTML, /Review Kit/);
    assert.deepEqual(requests.sort(), Object.keys(fixtures).sort());
    assert.deepEqual(writes, [], 'startup must not repair or replace stored data');
    return { context, node, state, writes };
}

(async () => {
    for (const raw of [null, '', '{', 'null', '{}', 'true', '42', '"not an array"']) {
        const { state } = await start(raw);
        assert.deepEqual(Array.from(state.favorites), []);
    }

    const valid = await start(JSON.stringify([id, 'local/other']));
    assert.deepEqual(Array.from(valid.state.favorites), [id, 'local/other']);
    assert.match(valid.node('featured-list').innerHTML, /favorite-btn active/);
    valid.context.toggleFavorite({ currentTarget: valid.node('button'), stopPropagation() {} });
    assert.deepEqual(valid.writes, [['skillFavorites', '["local/other"]']]);

    const saved = await start(JSON.stringify([null, '', 3, id, '  ', {}, id, 'local/other']));
    assert.deepEqual(Array.from(saved.state.favorites), [id, 'local/other']);
    assert.match(saved.node('search-results').innerHTML, /favorite-btn active/);

    // A modal covers existing cards; closing it does not render those cards again.
    const modalCase = await start(null);
    const { context, node } = modalCase;
    context.window = {};
    await context.showSkillDetail({ dataset: { install: id } });
    assert.match(node('modal-body').innerHTML, /class="favorite-btn large [^"]*" data-install="acme\/demo\/Review Kit"/);
    const modal = node('modal-heart'), card = node('result-heart'), other = node('other-heart');
    other.getAttribute = () => id + ' Plus';
    context.document.querySelectorAll = selector =>
        selector === '.favorite-btn[data-install]' ? [card, modal, other] : [];
    context.toggleFavorite({ currentTarget: modal, stopPropagation() {} });
    node('modal-close').listeners.click();
    assert(card.classList.contains('active'), 'the covered card must reflect the modal action');
    assert.equal(card.title, 'Remove from favorites');
    assert(!other.classList.contains('active'));
    context.toggleFavorite({ currentTarget: card, stopPropagation() {} });
    assert(!modal.classList.contains('active'));
    assert.equal(modal.title, 'Add to favorites');
    assert.deepEqual(modalCase.writes, [
        ['skillFavorites', JSON.stringify([id])], ['skillFavorites', '[]']
    ]);

    for (const fault of ['', 'access', 'read', 'write']) {
        const { context, node, state, writes } = await start(null, fault);
        const button = node('button');
        const click = () => context.toggleFavorite({ currentTarget: button, stopPropagation() {} });
        click();
        assert.deepEqual(Array.from(state.favorites), [id]);
        assert(button.classList.contains('active'));
        assert.equal(button.title, 'Remove from favorites');
        node('nav-tabs').listeners.click({ target: { closest: () => ({ dataset: { view: 'favorites' } }) } });
        assert.match(node('favorites-list').innerHTML, /Review Kit/);
        assert(node('favorites-empty').classList.contains('hidden'));
        click();
        assert.deepEqual(Array.from(state.favorites), []);
        assert(!button.classList.contains('active'));
        assert.equal(button.title, 'Add to favorites');
        assert(!node('favorites-empty').classList.contains('hidden'));
        assert(node('favorites-list').classList.contains('hidden'));
        if (fault === 'access' || fault === 'read') {
            assert.deepEqual(writes, [], 'do not clobber an unreadable collection');
        } else {
            assert.deepEqual(writes, [
                ['skillFavorites', JSON.stringify([id])], ['skillFavorites', '[]']
            ]);
        }
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
