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

async function start(raw, fault = '', featuredResponse = null, shared = null) {
    const nodes = new Map();
    function node(name) {
        if (!nodes.has(name)) {
            const classes = new Set();
            const attrs = new Map([['data-install', id]]);
            nodes.set(name, {
                listeners: {}, value: '', innerHTML: '',
                setAttribute(key, value) { attrs.set(key, String(value)); },
                removeAttribute(key) { attrs.delete(key); },
                querySelector: node, getAttribute: key => attrs.get(key) ?? null,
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
            if (shared?.denyRead) throw Error('SecurityError');
            return key === 'skillFavorites' ? (shared ? shared.raw : raw) : null;
        },
        setItem(key, value) {
            writes.push([key, value]);
            if (fault === 'write' || shared?.denyWrite) throw Error('QuotaExceededError');
            if (key === 'skillFavorites') {
                raw = value;
                if (shared) shared.raw = value;
            }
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
            if (url === 'featured.json' && featuredResponse) return featuredResponse;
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
    assert.equal(errors.length, 0, 'optional data should never abort a working search');
    assert.equal(state.isLoading, false);
    assert.equal(state.currentView, 'search');
    assert.equal(node('search-all-btn').disabled, false);
    if (!featuredResponse) assert.match(node('featured-list').innerHTML, /Review Kit/);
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

    // Storage is optional: two clicks must switch the page and accessible label
    // in both directions even when getting storage or writing to it throws.
    for (const fault of ['', 'access', 'write']) {
        const { node, writes } = await start(null, fault);
        const root = node('root'), toggle = node('theme-toggle');
        const initial = root.getAttribute('data-theme');
        const opposite = theme => theme === 'dark' ? 'light' : 'dark';
        for (const expected of [opposite(initial), initial]) {
            toggle.listeners.click();
            assert.equal(root.getAttribute('data-theme'), expected);
            assert.equal(toggle.getAttribute('aria-label'), 'Switch to ' + opposite(expected) + ' theme');
        }
        assert.deepEqual(writes, fault === 'access' ? [] : [
            ['theme', opposite(initial)], ['theme', initial]
        ]);
    }

    // Removing a focused favorite should move to the next heart, the last
    // remaining heart, or the Favorites tab. A modal must keep its focus.
    for (const [paths, index, expected, inDialog] of [
        [[id, 'local/b', 'local/c'], 1, 'local/c', false],
        [[id, 'local/b'], 1, id, false],
        [[id], 0, 'tab', false],
        [[id, 'local/b'], 0, 'dialog', true]
    ]) {
        const page = await start(JSON.stringify(paths));
        const list = page.node('favorites-list');
        const doc = page.context.document;
        const button = path => ({
            getAttribute: key => key === 'data-install' ? path : null,
            classList: { toggle() {} }, path,
            focus() { doc.activeElement = this; }
        });
        const tab = button('tab');
        page.node('nav-tabs').querySelector = selector => {
            assert.equal(selector, '[data-view="favorites"]');
            return tab;
        };
        let hearts = [];
        list.querySelectorAll = selector => {
            assert.equal(selector, '.favorite-btn[data-install]');
            return hearts;
        };
        Object.defineProperty(list, 'innerHTML', { set(html) {
            if (hearts.includes(doc.activeElement)) doc.activeElement = null;
            hearts = Array.from(html.matchAll(/<button[^>]*class="favorite-btn[^"]*" data-install="([^"]+)"/g),
                match => button(match[1]));
        } });
        page.state.currentView = 'favorites';
        page.context.showFavorites();
        assert.equal(hearts.length, paths.length);
        const pressed = inDialog ? button(paths[index]) : hearts[index];
        if (inDialog) pressed.path = 'dialog';
        pressed.focus();
        page.context.toggleFavorite({ currentTarget: pressed, stopPropagation() {} });
        assert.equal(doc.activeElement?.path, expected);
        assert.deepEqual(Array.from(page.state.favorites), paths.filter((_, i) => i !== index));
    }

    // A bad optional feed must not replace a good search index with a load error.
    // Favorites and the global ranking also consume those rows after startup.
    const bonus = { ...skill, name: 'Extra', install: 'team/extra', stars: 5 };
    const response = data => ({ ok: true, json: async () => data });
    for (const [reply, keepBonus] of [
        [response(null), false], [response({ skills: {} }), false],
        [{ ...response({ skills: [bonus] }), ok: false, status: 503 }, false],
        [response({ skills: [null, bonus, { ...bonus, tags: 'wrong' }] }), true],
        [response({ skills: [{ ...bonus, install: 42 }, bonus] }), true],
        [response({ skills: [bonus], count: 2 }), true]
    ]) {
        const page = await start(JSON.stringify([id, bonus.install]), '', reply);
        const open = view => page.node('nav-tabs').listeners.click({
            target: { closest: () => ({ dataset: { view } }) }
        });
        assert.match(page.node('featured-list').innerHTML, /featured skills are unavailable/);
        assert.deepEqual(Array.from(page.state.featured, item => item.install), keepBonus ? [bonus.install] : []);
        open('favorites');
        assert.match(page.node('favorites-list').innerHTML, /Review Kit/);
        assert.equal(page.node('favorites-list').innerHTML.includes('Extra'), keepBonus);
        open('leaderboard');
        assert.match(page.node('leaderboard-status').textContent, /ranking is incomplete/);
        assert.equal(page.node('leaderboard-list').innerHTML.includes('Extra'), keepBonus);
        assert.deepEqual(page.writes, []);
    }

    // Both pages start from the same snapshot. A click changes only its own
    // path, even before a background tab has observed the other page's edits.
    const shared = { raw: JSON.stringify(['acme/old']) };
    const one = await start(null, '', null, shared);
    const two = await start(null, '', null, shared);
    const togglePath = (page, path) => {
        const heart = page.node('heart:' + path);
        heart.setAttribute('data-install', path);
        page.context.toggleFavorite({ currentTarget: heart, stopPropagation() {} });
    };
    togglePath(one, 'acme/new');
    togglePath(two, 'acme/old');
    assert.deepEqual(JSON.parse(shared.raw), ['acme/new'], 'stale removal erased a different saved skill');
    togglePath(one, 'acme/third');
    assert.deepEqual(JSON.parse(shared.raw), ['acme/new', 'acme/third'], 'stale add resurrected a removal');
    // Two stale hearts both asking to add (or remove) the same skill must
    // express the same intent, not toggle the latest persisted value twice.
    togglePath(one, 'acme/same');
    togglePath(two, 'acme/same');
    assert.deepEqual(JSON.parse(shared.raw), ['acme/new', 'acme/third', 'acme/same']);
    togglePath(one, 'acme/same');
    togglePath(two, 'acme/same');
    assert.deepEqual(JSON.parse(shared.raw), ['acme/new', 'acme/third']);
    // A transient write failure keeps the session usable. Recovery preserves
    // both its pending change and an unrelated later edit from the other tab.
    shared.denyWrite = true;
    togglePath(one, 'acme/unsaved');
    assert(one.state.favorites.includes('acme/unsaved'));
    shared.denyWrite = false;
    togglePath(two, 'acme/persisted');
    shared.denyRead = true;
    const writesBefore = one.writes.length;
    togglePath(one, 'acme/offline');
    assert.equal(one.writes.length, writesBefore, 'do not replace a collection that cannot be read');
    shared.denyRead = false;
    togglePath(one, 'acme/third');
    assert.deepEqual(JSON.parse(shared.raw), ['acme/new', 'acme/persisted', 'acme/unsaved', 'acme/offline']);
    assert.deepEqual(Array.from(one.state.favorites), JSON.parse(shared.raw));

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
    const markup = [...node('modal-body').innerHTML.matchAll(/<button[^>]*class="favorite-btn[^"]*"[^>]*>/g)][0][0];
    const label = 'Favorite Review (acme/demo/Review Kit)';
    assert(markup.includes('aria-label="' + label + '"'));
    assert(markup.includes('aria-pressed="false"'));
    assert(node('search-results').innerHTML.includes('aria-label="' + label + '" aria-pressed="false"'));
    assert(saved.node('search-results').innerHTML.includes('aria-label="' + label + '" aria-pressed="true"'));
    for (const heart of [modal, card, other]) {
        heart.setAttribute('aria-label', label);
        heart.setAttribute('aria-pressed', 'false');
    }
    other.setAttribute('data-install', id + ' Plus');
    context.document.querySelectorAll = selector =>
        selector === '.favorite-btn[data-install]' ? [card, modal, other] : [];
    context.toggleFavorite({ currentTarget: modal, stopPropagation() {} });
    node('modal-close').listeners.click();
    assert(card.classList.contains('active'), 'the covered card must reflect the modal action');
    assert.equal(card.title, 'Remove from favorites');
    assert(!other.classList.contains('active'));
    assert.equal(modal.getAttribute('aria-pressed'), 'true');
    assert.equal(card.getAttribute('aria-pressed'), 'true');
    assert.equal(other.getAttribute('aria-pressed'), 'false');
    context.toggleFavorite({ currentTarget: card, stopPropagation() {} });
    assert(!modal.classList.contains('active'));
    assert.equal(modal.title, 'Add to favorites');
    for (const heart of [modal, card]) {
        assert.equal(heart.getAttribute('aria-pressed'), 'false');
        assert.equal(heart.getAttribute('aria-label'), label);
    }
    assert.deepEqual(modalCase.writes, [
        ['skillFavorites', JSON.stringify([id])], ['skillFavorites', '[]']
    ]);

    // A pending category can supply a favorite which is absent from the lite index.
    const delayed = await start(JSON.stringify(['acme/ranked', 'acme/other']));
    const list = delayed.node('favorites-list');
    let finishRanking;
    delayed.context.loadCategoryLeaderboardSkills = () => new Promise(resolve => { finishRanking = resolve; });
    const loading = delayed.context.showLeaderboard('dev');
    delayed.context.switchView('favorites');
    assert.match(list.innerHTML, /Not in the highlights/);
    let replacement = '', removed = 0, focused = 0;
    const heart = {};
    delayed.context.document.activeElement = heart;
    list.querySelectorAll = selector => {
        assert.equal(selector, '[data-unresolved-favorite]');
        return Array.from(list.innerHTML.matchAll(/data-unresolved-favorite="([^"]+)"/g), match => ({
            dataset: { unresolvedFavorite: match[1] },
            contains: element => element === heart && match[1] === 'acme/ranked',
            insertAdjacentHTML(where, html) {
                assert.equal(where, 'afterend');
                replacement = html;
            },
            nextElementSibling: { querySelector: () => ({ focus() { focused++; } }) },
            remove() { removed++; }
        }));
    };
    const records = [{ i: 'acme/ranked', n: 'Ranked entry', b: 'stable', r: 9, tier: 'listed' }];
    delayed.state.categoryCache.dev = records;
    finishRanking(records);
    await loading;
    assert.match(replacement, /Ranked entry/);
    assert.match(replacement, /data-branch="stable"/);
    assert.equal(removed, 1);
    assert.equal(focused, 1);
    assert.equal(delayed.state.currentView, 'favorites');
    assert.deepEqual(delayed.writes, []);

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
