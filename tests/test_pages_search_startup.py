"""Check startup query precedence with delayed index data and a controlled timer."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_search_url_does_not_replace_input_while_loading():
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
    schema_version: 1, version: '1', updated_at: 'today', total_count: 42,
    raw_count: 42, included_count: 1, limit: 1, dedupe_key: 'install|branch',
    skills: [{ n: 'Sample', i: 'acme/sample', c: 'oth', r: 1, g: [] }]
};

async function check({ url, earlyDetail = '', openBeforeFeatured = false, delayedFeed = '', lateView = '', failFeed = false, categoryIndex = ok({ categories: [] }), unavailable = false,
    categoryCount = 0, delayCategory = false, viewBeforeCategory = '', tab = '', navigateAfter = '', edits = [], restored = '', enter = false, ime, slow = false, expected, expand = false }) {
    const nodes = new Map(), requests = [], queries = [];
    const hidden = new Set();
    function node(id) {
        if (!nodes.has(id)) nodes.set(id, {
            value: '', listeners: {}, querySelector: node, options: [{ textContent: 'All Categories' }],
            appendChild(option) { this.options.push(option); },
            addEventListener(name, handler) { this.listeners[name] = handler; },
            classList: {
                add(c) { if (c === 'hidden') hidden.add(id); },
                remove(c) { if (c === 'hidden') hidden.delete(id); },
                toggle() {},
            },
            setAttribute() {}, removeAttribute() {}
        });
        return nodes.get(id);
    }
    let finish, finishCategory, finishFeed, timer;
    function flush() { const fn = timer; timer = undefined; fn?.(); }
    const input = node('search-input');
    input.value = restored;
    const context = vm.createContext({
        document: { documentElement: node('root'), getElementById: node, querySelector: node,
            createElement: () => ({}),
            querySelectorAll(selector) {
                if (selector !== 'template[data-pending-source]') return [];
                const markers = [];
                for (const parent of nodes.values()) {
                    for (const [markup, install] of (parent.innerHTML || '').matchAll(
                        /<template data-pending-source="([^"]+)"><\/template>/g)) {
                        markers.push({ dataset: { pendingSource: install },
                            set outerHTML(value) { parent.innerHTML = parent.innerHTML.replace(markup, value); } });
                    }
                }
                return markers;
            }, addEventListener() {} },
        localStorage: { getItem: key => key === 'skillFavorites' && lateView === 'favorites'
            ? JSON.stringify(['acme/late']) : null }, location: { search: url }, URLSearchParams,
        performance: { now: () => 0 },
        setTimeout(callback, delay) { assert.equal(delay, 300); timer = callback; return 1; },
        clearTimeout() { timer = undefined; },
        fetch: async url => {
            requests.push(url);
            if (url === delayedFeed) return new Promise(resolve => { finishFeed = resolve; });
            if (url === 'search-index-lite.json') return new Promise(resolve => { finish = resolve; });
            if (url === 'categories/index.json') {
                return delayCategory ? new Promise(resolve => { finishCategory = resolve; }) : categoryIndex;
            }
            if ((tab === 'leaderboard' || earlyDetail) && url === 'featured.json') {
                return ok({ count: 1, skills: [{ name: 'Starter', install: 'acme/starter', branch: 'release/v2', category: 'other', stars: 7 }] });
            }
            return ok(url === 'category-taxonomy.json' ? taxonomy : {});
        },
        Fuse: function(items) {
            this.search = query => {
                queries.push(query);
                return query === 'stale' ? [] : items.map(item => ({ item }));
            };
        }
    });
    const loaded = vm.runInContext(app, context);
    const open = view => node('nav-tabs').listeners.click({
        target: { closest: () => ({ dataset: { view } }) }
    });
    if (earlyDetail) {
        // Test both arrival orders while the highlighted index is held.
        if (openBeforeFeatured) {
            open(earlyDetail);
            const pending = earlyDetail === 'featured'
                ? node('featured-list').innerHTML : node('leaderboard-status').textContent;
            assert.match(pending, /Loading featured|Waiting for the featured/);
        }
        await new Promise(setImmediate);
        if (!openBeforeFeatured) open(earlyDetail);
        const list = node(earlyDetail + '-list').innerHTML;
        const card = list.match(/data-install="([^"]+)" data-branch="([^"]+)" onclick="showSkillDetail\(this\)"/);
        assert(card, 'the tab already offers a detail action');
        assert.equal(vm.runInContext('state.index', context), null);
        await context.showSkillDetail({ dataset: { install: card[1], branch: card[2] } });
        assert.match(node('modal-body').innerHTML, /Starter/);
        assert.match(node('modal-body').innerHTML, /acme\/starter\/blob\/release%2Fv2\/SKILL\.md/);
        assert.doesNotMatch(node('modal-body').innerHTML, /class="similar-skills"/);
    }
    if (tab) open(tab);
    for (const value of edits) {
        input.value = value;
        input.listeners.input({ target: input });
    }
    if (enter) input.listeners.keydown({ key: 'Enter', target: input });
    function endComposition() {
        input.value = ime.final;
        input.listeners.compositionend({ target: input });
        input.listeners.keydown({ key: 'Enter', keyCode: 229, target: input });
        if (ime.trailing) input.listeners.input({ target: input });
        for (const value of ime.edits || []) {
            input.value = value;
            input.listeners.input({ target: input });
        }
    }
    if (ime) {
        input.listeners.compositionstart({ target: input });
        input.value = 'shuju';
        input.listeners.input({ target: input, isComposing: true });
        input.listeners.keydown({ key: 'Enter', isComposing: true, target: input });
        flush();
        if (!ime.duringLoad) endComposition();
    }
    if (slow) flush();
    if (navigateAfter) open(navigateAfter);
    assert.deepEqual(queries, []);
    finish(ok(lite));
    if (delayedFeed) {
        await new Promise(setImmediate);
        assert(hidden.has('loading'), delayedFeed + ' must not block first search');
        assert.deepEqual(queries, ['sample']);
        assert.match(node('search-results').innerHTML, /acme\/sample/);
        const isStats = delayedFeed === 'stats.json';
        if (isStats) {
            assert.equal(node('source-filter').disabled, true);
            assert.doesNotMatch(node('search-results').innerHTML, /class="official-badge"/);
            if (!lateView) {
                await context.showSkillDetail({ dataset: { install: 'acme/sample' } });
                assert.doesNotMatch(node('modal-body').innerHTML, /class="official-badge"/);
            }
        }
        const retrying = lateView === 'retry';
        if (retrying) {
            // The offline pointer is invalid. A late count must not dismiss the retry action.
            await node('search-all-btn').listeners.click();
            assert.equal(node('search-all-btn').textContent, 'Retry Search all');
        } else if (lateView) open(lateView);
        let replacement = '';
        if (lateView === 'favorites') {
            const list = node('favorites-list');
            assert.match(list.innerHTML, /data-unresolved-favorite="acme\/late"/);
            list.querySelectorAll = selector => {
                assert.equal(selector, '[data-unresolved-favorite]');
                return [{ dataset: { unresolvedFavorite: 'acme/late' }, contains: () => false,
                    insertAdjacentHTML: (_where, html) => { replacement = html; }, remove() {} }];
            };
        }
        if (lateView === 'featured') assert.match(node('featured-list').innerHTML, /Loading featured/);
        if (lateView === 'leaderboard') assert.match(node('leaderboard-status').textContent, /Waiting/);
        if (lateView === 'stats') assert.equal(node('stat-total').textContent, '—');
        finishFeed(failFeed ? { ok: false, status: 503 } : ok(isStats ? {
            schema_version: 1, independent_skill_count: 12, official_source_owners: ['ACME']
        } : { count: 1, skills: [{ name: 'Late arrival', install: 'acme/late', stars: 3 }] }));
        await new Promise(setImmediate);
        if (isStats) {
            assert.equal(node('source-filter').disabled, failFeed);
            if (!lateView) {
                assert.equal(node('search-results').innerHTML.includes('class="official-badge"'), !failFeed,
                    'the already-visible result should reflect the confirmed publisher');
                assert.equal(node('modal-body').innerHTML.includes('class="official-badge"'), !failFeed,
                    'the open dialog should also reflect the confirmed publisher');
                assert.doesNotMatch(node('search-results').innerHTML + node('modal-body').innerHTML, /data-pending-source/);
                assert.deepEqual(queries, ['sample'], 'do not replay search to refresh a badge');
            }
            if (!failFeed) assert.equal(node('hero-stat-skills').textContent, '12');
            if (lateView === 'stats') assert.equal(node('stat-total').textContent, failFeed ? '—' : '12');
        } else if (lateView === 'favorites') {
            if (failFeed) assert.equal(replacement, '');
            else assert.match(replacement, /Late arrival/);
        } else if (lateView === 'featured') {
            assert.match(node('featured-list').innerHTML, failFeed ? /unavailable/ : /Late arrival/);
        } else if (lateView === 'leaderboard') {
            if (failFeed) assert.match(node('leaderboard-status').textContent, /incomplete/);
            else assert.match(node('leaderboard-list').innerHTML, /Late arrival/);
        }
        if (retrying) {
            assert.equal(node('search-all-btn').textContent, 'Retry Search all');
            assert.match(node('search-scope').textContent, /Full search failed/);
        }
        assert.equal(hidden.has('search-results'), Boolean(lateView && !retrying));
        if (lateView && !retrying) assert(!hidden.has(lateView + '-section'));
        assert.equal(requests.length, retrying ? 7 : 6);
        return;
    }
    if (delayCategory) {
        // Complete every other fetch, leaving only category navigation pending.
        await new Promise(setImmediate);
        assert(hidden.has('loading'), 'a stalled category index must not block first search');
        assert.deepEqual(queries, ['sample']);
        assert.match(node('search-results').innerHTML, /acme\/sample/);
        for (const id of ['category-filter', 'leaderboard-category']) {
            assert.equal(node(id).disabled, true);
        }
        if (viewBeforeCategory) {
            open(viewBeforeCategory);
            if (viewBeforeCategory === 'stats') assert.equal(node('stat-categories').textContent, '—');
        }
        finishCategory(categoryIndex);
        await new Promise(setImmediate);
    }
    await loaded;
    if (earlyDetail) {
        assert(!hidden.has('skill-modal'));
        assert.match(node('modal-body').innerHTML, /Starter/);
    }
    if (viewBeforeCategory) {
        assert(!hidden.has(viewBeforeCategory + '-section'));
        assert(hidden.has('search-results'));
        if (viewBeforeCategory === 'stats') {
            assert.equal(String(node('stat-categories').textContent), String(categoryCount));
            assert.match(node('category-chart').innerHTML, /Other/);
        }
    }
    if (tab === 'leaderboard' && !edits.length) {
        assert.equal(hidden.has('featured-section'), true);
        assert.equal(hidden.has('leaderboard-section'), false);
        assert.match(node('leaderboard-list').innerHTML, /Starter/);
    }
    for (const id of ['category-filter', 'leaderboard-category']) {
        const picker = node(id);
        assert.equal(Boolean(picker.disabled), unavailable);
        assert.equal(picker.options[0].textContent, unavailable ? 'All Categories (filter unavailable)' : 'All Categories');
        assert.equal(picker.options.length, categoryCount + 1);
    }
    if (ime?.duringLoad) {
        assert.deepEqual(queries, []);
        endComposition();
    }
    if (ime && !slow) assert.deepEqual(queries, [], 'wait after compositionend');
    assert.equal(input.value, expected);
    if (edits.length && !slow && !enter) assert.deepEqual(queries, [], 'respect the typing delay');
    flush();
    const shouldSearch = edits.length > 0 || new URLSearchParams(url).get('q');
    assert.deepEqual(queries, viewBeforeCategory ? ['sample'] : shouldSearch && expected.trim() ? [expected.trim().toLowerCase()] : []);
    if (tab || navigateAfter) {
        const view = navigateAfter || tab;
        assert.equal(hidden.has(view + '-section'), Boolean(expected.trim()),
            'the latest tab click or query should control the visible section');
        if (expected.trim()) assert.equal(hidden.has('search-results'), false);
    }
    assert.equal(requests.length, expand ? 7 : 6);
    if (expand) assert.equal(requests[6], 'search-index.json');
}

(async () => {
    const url = '?q=stale';
    for (const earlyDetail of ['featured', 'leaderboard']) {
        for (const openBeforeFeatured of [false, true]) {
            await check({ url: '', earlyDetail, openBeforeFeatured, expected: '' });
        }
    }
    await check({ url: '', tab: 'leaderboard', expected: '' });
    await check({ url, tab: 'leaderboard', expected: '' });
    await check({ url, tab: 'leaderboard', edits: ['Review'], slow: true, expected: 'Review' });
    for (const tab of ['plugins', 'favorites', 'featured']) {
        // The selected tab wins over a deep-link default and older submissions.
        await check({ url, tab, edits: ['Sample'], slow: true, expected: 'Sample' });
        await check({ url, tab, edits: ['Sample'], enter: true, expected: 'Sample', expand: true });
        await check({ url, tab, expected: '' });
        await check({ url, edits: ['Sample'], enter: true, navigateAfter: tab, expected: '' });
    }
    const row = { code: 'oth', count: 1 };
    const link = { url: '?q=Sample', expected: 'Sample' };
    for (const failFeed of [false, true]) {
        for (const lateView of ['', 'featured', 'leaderboard', 'favorites', 'plugins']) {
            await check({ ...link, delayedFeed: 'featured.json', lateView, failFeed });
        }
        for (const lateView of ['', 'stats', 'plugins', 'retry']) {
            await check({ ...link, delayedFeed: 'stats.json', lateView, failFeed });
        }
    }
    await check({ ...link, categoryIndex: ok({ categories: [row] }), categoryCount: 1 });
    await check({ ...link, delayCategory: true, categoryIndex: ok({ categories: [row] }), categoryCount: 1 });
    await check({ ...link, delayCategory: true, viewBeforeCategory: 'stats', expected: '',
        categoryIndex: ok({ categories: [row] }), categoryCount: 1 });
    await check({ ...link, delayCategory: true, categoryIndex: { ok: false, status: 503 }, unavailable: true });
    for (const categoryIndex of [
        ok(null), ok({ categories: {} }), ok({ categories: [row, null] }),
        ok({ categories: [row, { code: 'dev' }] }), ok({ categories: [row, row] }),
        ok({ categories: [{ code: 'oth', count: -1 }] }),
        ok({ categories: [{ code: '  ', count: 1 }] }), ok({ categories: [{ code: 'oth', count: '1' }] }),
        { ...ok({ categories: [row] }), ok: false, status: 503 }
    ]) {
        await check({ ...link, categoryIndex, unavailable: true });
    }
    for (const slow of [false, true]) {
        await check({ url, edits: ['data', '数据库'], slow, expected: '数据库' });
        await check({ url, edits: ['data', ''], slow, expected: '' });
        await check({ url: '', edits: ['Review'], slow, expected: 'Review' });
    }
    await check({ url, edits: ['AutoCAD'], enter: true, expected: 'AutoCAD', expand: true });
    await check({ url, edits: [''], enter: true, expected: '' });
    // Cancelling the candidate must replay the outstanding full search,
    // even if the index arrived during composition. An edit supersedes it.
    for (const timing of [{}, { slow: true }, { duringLoad: true }]) {
        const base = { url, edits: ['AutoCAD'], enter: true, slow: timing.slow };
        const ime = { final: 'AutoCAD', duringLoad: timing.duringLoad };
        await check({ ...base, ime, expected: 'AutoCAD', expand: true });
        await check({ ...base, ime: { ...ime, trailing: true }, expected: 'AutoCAD', expand: true });
        await check({ ...base, ime: { ...ime, final: '数据' }, expected: '数据' });
        await check({ ...base, ime: { ...ime, edits: ['', 'AutoCAD'] }, expected: 'AutoCAD' });
    }
    await check({ url, restored: 'Restored', expected: 'Restored' });
    await check({ url: '', restored: 'Restored', expected: 'Restored' });
    await check({ url: '?q=Code+Review', expected: 'Code Review' });
    await check({ url, expected: 'stale', expand: true });
    await check({ url: '', expected: '' });
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
