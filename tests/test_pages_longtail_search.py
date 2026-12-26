"""Offline execution of the real search functions with controlled network timing."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_longtail_search_loading_races_and_retry():
    result = subprocess.run(["node", "-e", r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const nodes = new Map();
const keyHandlers = [];
function element() {
    const classes = new Set();
    return {
        textContent: '', innerHTML: '', value: '', dataset: {},
        classList: {
            add: name => classes.add(name), remove: name => classes.delete(name),
            contains: name => classes.has(name),
            toggle: (name, force) => force ? classes.add(name) : classes.delete(name)
        },
        listeners: {},
        addEventListener(event, handler) { this.listeners[event] = handler; },
        setAttribute() {}, removeAttribute() {},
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
        addEventListener(name, handler) { if (name === 'keydown') keyHandlers.push(handler); },
        createElement: () => element(), documentElement: element()
    },
    window: {},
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

let loads = 0;
let finish;
const full = { s: [
    { n: 'falsify', i: 'risingfish/falsify', c: 'dev', g: [], r: 0 },
    { n: 'second', i: 'acme/second', c: 'dev', g: [], r: 1 }
], isLite: false, t: 2 };
context.Fuse = function (items) {
    this.search = query => items.filter(item => item.n.includes(query)).map(item => ({ item }));
};
function reset() {
    vm.runInContext(`
        state.index = { s: [{ n: 'highlighted', i: 'acme/highlighted', c: 'dev', r: 1 }],
            isLite: true, includedCount: 1, t: 2 };
        state.fuse = new Fuse(state.index.s);
        state.currentQuery = ''; state.currentCategory = ''; state.currentStarsFilter = '';
        state.currentSourceFilter = ''; state.currentTagFilters = []; state.results = [];
    `, context);
    loads = 0;
    context.loadFullSearchIndex = () => { loads++; return new Promise(resolve => { finish = resolve; }); };
}
function checkKeyboardShortcuts() {
    const page = element(), modal = node('skill-modal'), search = node('search-input');
    const tags = node('tag-filter'), comment = node('comment-content'), category = node('category-filter');
    tags.tagName = search.tagName = 'INPUT';
    comment.tagName = 'TEXTAREA';
    category.tagName = 'SELECT';
    search.focus = () => { context.document.activeElement = search; };
    function press(target, key, flags = {}) {
        context.document.activeElement = target;
        const event = { target, key, preventDefault() { this.defaultPrevented = true; }, ...flags };
        target.listeners.keydown?.(event);
        keyHandlers.forEach(handle => handle(event));
        return !!event.defaultPrevented;
    }

    modal.classList.add('hidden');
    press(page, 'r'); // Before the initial index is ready.
    vm.runInContext('state.index = { s: [] }', context);
    node('random-btn').listeners.click();
    assert(modal.classList.contains('hidden'));

    reset();
    for (const field of [tags, category, search, comment, { ...element(), isContentEditable: true }]) {
        press(field, 'r');
        assert(modal.classList.contains('hidden'), 'typing r must not open a random skill');
        assert(!press(field, '/'));
        assert.strictEqual(context.document.activeElement, field);
    }
    for (const flag of ['defaultPrevented', 'isComposing', 'ctrlKey', 'metaKey', 'altKey']) {
        press(page, 'r', { [flag]: true });
        assert(modal.classList.contains('hidden'), flag);
    }
    press(page, 'r');
    assert(!modal.classList.contains('hidden'));
    assert(node('modal-body').innerHTML.includes('acme/highlighted'));
    assert(!press(comment, '/'));
    assert(!press(node('modal-close'), '/'), 'shortcuts must not move focus behind the modal');
    // Check both edges and simulate a pending post without reopening the modal.
    function stop(extra = {}) {
        return {
            ...element(), tabIndex: 0, matches: s => s === ':disabled' && !!extra.disabled,
            closest: s => s === '[inert]' && !!extra.inert,
            getClientRects: () => extra.hidden ? [] : [{}],
            focus() { context.document.activeElement = this; }, ...extra
        };
    }
    const close = stop(), guide = stop(), draft = stop(), posting = {}, submit = stop(posting);
    context.window.getComputedStyle = el => ({ visibility: el.visibility || 'visible' });
    modal.querySelectorAll = () => [
        close, guide, draft, submit, stop({ tabIndex: -1 }),
        stop({ hidden: true }), stop({ inert: true }), stop({ visibility: 'hidden' })
    ];
    assert(press(close, 'Tab', { shiftKey: true }));
    assert.strictEqual(context.document.activeElement, submit);
    assert(press(submit, 'Tab'));
    assert.strictEqual(context.document.activeElement, close);
    assert(!press(guide, 'Tab'));
    assert(!press(draft, 'Tab'));
    posting.disabled = true;
    assert(press(draft, 'Tab'));
    assert.strictEqual(context.document.activeElement, close);
    assert(press(close, 'Tab', { shiftKey: true }));
    assert.strictEqual(context.document.activeElement, draft);
    assert(!press(close, 'Tab', { ctrlKey: true, shiftKey: true }));
    assert(press(page, 'Tab'));
    assert.strictEqual(context.document.activeElement, close);
    delete modal.querySelectorAll;
    delete context.window.getComputedStyle;

    press(comment, 'Escape', { isComposing: true });
    assert(!modal.classList.contains('hidden'));
    press(comment, 'Escape');
    assert(modal.classList.contains('hidden'));
    assert(press(page, '/'));
    assert.strictEqual(context.document.activeElement, search);
}
async function checkDetailTriggers() {
    reset();
    const modal = node('skill-modal'), close = node('modal-close'), search = node('search-input');
    const [item] = vm.runInContext('state.index.s', context);
    item.u = '/guide';
    item.n = 'A & "B"';
    vm.runInContext('state.index.s.push({n: "Related", i: "acme/other", c: "dev", r: 5})', context);
    const featured = { name: item.n, install: item.i, category: item.c, stars: item.r };
    const trigger = { isConnected: true, focus() { context.document.activeElement = this; } };
    close.focus = () => { context.document.activeElement = close; };
    const card = { dataset: { install: item.i }, querySelector: s => s === '.skill-details' ? trigger : null };
    const html = context.createSkillCard(item);
    assert(html.includes('href="/guide" onclick="event.stopPropagation()"'));
    for (const source of [html, context.createSkillCard(featured, true), context.createLeaderboardCard(item, 1)]) {
        assert.strictEqual((source.match(/class="skill-details"/g) || []).length, 1);
        assert(source.includes('<button type="button" class="skill-details" aria-haspopup="dialog" aria-controls="skill-modal" aria-label="Details for A &amp; &quot;B&quot;">Details</button>'));
        assert.strictEqual((source.match(/onclick="showSkillDetail\(this\)"/g) || []).length, 1);
    }

    trigger.focus();
    await context.showSkillDetail(card);
    assert.strictEqual(context.document.activeElement, close);
    assert(node('modal-body').innerHTML.includes('<button type="button" aria-controls="skill-modal" class="similar-card" data-install="acme/other"'));
    const related = element();
    related.classList.add('similar-card');
    related.dataset.install = 'acme/other';
    context.document.activeElement = related;
    await context.showSkillDetail(related);
    assert.strictEqual(context.document.activeElement, close);
    close.listeners.click();
    assert.strictEqual(context.document.activeElement, trigger);

    await context.showSkillDetail(card);
    trigger.isConnected = false;
    keyHandlers.forEach(handle => handle({ key: 'Escape', target: close }));
    assert.strictEqual(context.document.activeElement, search);
    assert(modal.classList.contains('hidden'));
}
(async () => {
    checkKeyboardShortcuts();
    await checkDetailTriggers();
    reset();
    context.search('highlighted');
    assert.strictEqual(loads, 0, 'a highlighted match should not download the full catalog');
    context.search('');
    assert.strictEqual(loads, 0, 'empty queries should not download');
    context.search('f');
    assert.strictEqual(loads, 0, 'queries below the search engine minimum should not download');
    node('search-input').listeners.keydown({ key: 'Enter', target: { value: 'f' } });
    assert.strictEqual(loads, 0, 'submitting an unsearchable query should not download');

    context.search('falsify');
    assert.strictEqual(loads, 1, 'a missing highlighted query must search the full catalog');
    assert(node('empty-state').classList.contains('hidden'), 'do not announce final emptiness while loading');
    assert(node('search-scope').textContent.includes('Loading'));
    context.search('second');
    const pending = context.activateFullSearch();
    assert.strictEqual(loads, 1, 'typing and clicking must share the pending load');
    finish(full);
    await pending;
    assert.strictEqual(vm.runInContext('state.currentQuery', context), 'second');
    assert.strictEqual(vm.runInContext('state.results[0].item.n', context), 'second');
    assert.strictEqual(node('result-count').textContent, '1 results');
    context.search('absent-everywhere');
    assert.strictEqual(loads, 1, 'a full-index miss must not reload');
    assert(!node('empty-state').classList.contains('hidden'));

    // Candidate confirmation belongs to the IME, not the tag filter.
    reset();
    vm.runInContext("state.index.s[0].g = ['数据库']", context);
    const tagInput = node('tag-filter');
    function pressTagKey(key, flags = {}) {
        let prevented = false;
        tagInput.listeners.keydown({ key, target: tagInput, ...flags, preventDefault() { prevented = true; } });
        return prevented;
    }
    for (const [value, flags] of [
        ['shuju', { isComposing: true, keyCode: 13 }],
        ['数据', { isComposing: false, keyCode: 229 }]
    ]) {
        tagInput.value = value;
        assert(!pressTagKey('Enter', flags));
        assert.strictEqual(tagInput.value, value);
        assert.strictEqual(vm.runInContext('state.currentTagFilters.length', context), 0);
    }
    tagInput.value = '数据';
    assert(pressTagKey('Enter', { isComposing: false, keyCode: 13 }));
    await new Promise(resolve => setImmediate(resolve));
    assert.strictEqual(tagInput.value, '');
    assert.strictEqual(vm.runInContext('state.results[0].item.n', context), 'highlighted');
    tagInput.value = ' 数据 ';
    assert(!pressTagKey('Backspace') && !pressTagKey('Delete'));
    assert.strictEqual(tagInput.value, ' 数据 ');
    assert(pressTagKey('Enter'));
    assert.strictEqual(tagInput.value, '');
    assert(!pressTagKey('Enter'));
    assert.strictEqual(vm.runInContext("state.currentTagFilters.join(',')", context), '数据');
    assert.strictEqual(loads, 0);

    reset();
    context.search('falsify');
    const cleared = context.activateFullSearch();
    context.search('');
    finish(full);
    await cleared;
    assert.strictEqual(vm.runInContext('state.currentQuery', context), '');
    assert(node('search-results').classList.contains('hidden'), 'clearing the query must not reopen old results');

    // Saved paths can outlive a full search. Reuse loaded records, but
    // leave the full download up to the visitor.
    reset();
    const saved = vm.runInContext('state', context);
    const favorites = node('favorites-list');
    const missing = 'acme/review&docs';
    saved.favorites = ['acme/second', missing];
    context.switchView('favorites');
    assert(favorites.innerHTML.includes('acme/second'));
    assert(favorites.innerHTML.includes('acme/review&amp;docs'));
    assert(favorites.innerHTML.includes('Search all'));
    assert(!favorites.innerHTML.includes('copyInstall'));
    assert.strictEqual(loads, 0);

    const listed = { i: 'acme/listed', n: 'Category entry', b: 'release', c: 'dev', tier: 'listed' };
    saved.categoryCache = { dev: [listed] };
    saved.featured = [{ name: 'Featured entry', install: 'acme/extra', tier: 'listed' }];
    saved.favorites.push('acme/listed', 'acme/extra');
    context.showFavorites();
    assert(favorites.innerHTML.includes('Category entry'));
    assert(favorites.innerHTML.includes('data-branch="release"'));
    assert(favorites.innerHTML.includes('Featured entry'));
    assert(!favorites.innerHTML.includes('copyInstall'));
    assert.strictEqual(loads, 0);

    const resolving = node('search-all-btn').listeners.click();
    finish({ ...full, s: [...full.s, { ...listed, n: 'Indexed entry' }], t: 3 });
    await resolving;
    assert.strictEqual(loads, 1);
    assert(favorites.innerHTML.includes('class="skill-card" data-install="acme/second"'));
    assert(favorites.innerHTML.includes('Indexed entry'), 'the index takes precedence');
    assert(favorites.innerHTML.includes('not in the current catalog'));
    assert(!favorites.innerHTML.includes('Search all'));
    // The manually seeded in-memory list represents this storage snapshot.
    let persisted = Array.from(saved.favorites);
    context.localStorage.getItem = key => key === 'skillFavorites' ? JSON.stringify(persisted) : null;
    context.localStorage.setItem = (key, value) => { persisted = JSON.parse(value); };
    const button = element();
    button.getAttribute = () => missing;
    context.toggleFavorite({ currentTarget: button, stopPropagation() {} });
    assert.deepStrictEqual(persisted, ['acme/second', 'acme/listed', 'acme/extra']);
    assert(!favorites.innerHTML.includes('acme/review&amp;docs'));
    saved.favorites = [];
    saved.featured = [];
    saved.categoryCache = {};

    reset();
    vm.runInContext("state.currentCategory = 'dev'", context);
    context.search('falsify');
    const navigated = context.activateFullSearch();
    node('nav-tabs').listeners.click({ target: { closest: () => ({ dataset: { view: 'favorites' } }) } });
    finish(full);
    await navigated;
    assert.strictEqual(await context.waitForSearchCompletion(), false);
    assert.strictEqual(vm.runInContext('state.currentView', context), 'favorites');
    assert(!node('favorites-section').classList.contains('hidden'), 'loading must preserve navigation with active filters');
    assert(node('search-results').classList.contains('hidden'));

    reset();
    context.loadFullSearchIndex = async () => { loads++; throw Error('offline'); };
    context.search('falsify');
    await context.activateFullSearch();
    assert.strictEqual(loads, 1);
    assert.strictEqual(node('search-scope').textContent, 'Full search failed: offline');
    assert.strictEqual(node('search-all-btn').disabled, false);
    assert(!node('empty-state').classList.contains('hidden'));
    assert.strictEqual(await context.waitForSearchCompletion(), false, 'a fast failed load must not count as completed search');
    context.loadFullSearchIndex = async () => { loads++; return full; };
    await context.activateFullSearch();
    assert.strictEqual(loads, 2);
    assert.strictEqual(vm.runInContext('state.results[0].item.n', context), 'falsify');
    assert.strictEqual(node('result-count').textContent, '1 results');
    assert.strictEqual(await context.waitForSearchCompletion(), true);

    reset();
    // A fuzzy startup match must not prevent an explicitly submitted search
    // from finding an exact long-tail match in the full catalog.
    vm.runInContext('state.fuse.search = () => [{ item: state.index.s[0] }]', context);
    node('search-input').listeners.keydown({ key: 'Enter', target: { value: 'falsify' } });
    assert.strictEqual(loads, 1, 'Enter must expand even when highlighted fuzzy matches exist');
    const submitted = context.activateFullSearch();
    finish(full);
    await submitted;
    assert.strictEqual(vm.runInContext('state.results[0].item.n', context), 'falsify');

    // Blank text with active filters is a search. Removing the last filter
    // must restore Featured, without fetching shards or reviving stale cards.
    reset();
    const guides = element();
    context.document.querySelectorAll = selector => selector === '.featured-static' ? [guides] : [];
    const change = (id, value) => {
        const target = node(id);
        target.value = value;
        target.listeners.change({ target });
    };
    const settle = () => new Promise(resolve => setImmediate(resolve));
    const clear = () => node('clear-filters').listeners.click();
    const assertFeatured = () => {
        assert.strictEqual(vm.runInContext('state.currentView', context), 'featured');
        assert.strictEqual(vm.runInContext('state.results.length', context), 0);
        assert.strictEqual(node('result-count').textContent, '');
        assert.strictEqual(node('search-time').textContent, '');
        assert(node('search-results').classList.contains('hidden'));
        assert(node('empty-state').classList.contains('hidden'));
        assert(node('load-more').classList.contains('hidden'));
        assert(!guides.hidden);
    };
    change('category-filter', 'dev');
    await settle();
    assert.strictEqual(node('result-count').textContent, '1 results in highlighted index');
    clear();
    await settle();
    assertFeatured();
    change('stars-filter', '1000+');
    await settle();
    assert(!node('empty-state').classList.contains('hidden'));
    change('stars-filter', '');
    await settle();
    assertFeatured();
    change('category-filter', 'dev');
    context.search('highlighted');
    context.search('  ');
    await settle();
    assert.strictEqual(vm.runInContext('state.currentView', context), 'search');
    assert.strictEqual(vm.runInContext('state.currentCategory', context), 'dev');
    assert.strictEqual(node('result-count').textContent, '1 results in highlighted index');
    assert(!node('search-results').classList.contains('hidden'));
    assert(guides.hidden);
    change('category-filter', 'dev');
    clear();
    await settle();
    assertFeatured();
    change('category-filter', 'dev');
    node('nav-tabs').listeners.click({ target: { closest: () => ({ dataset: { view: 'favorites' } }) } });
    await settle();
    clear();
    assert.strictEqual(vm.runInContext('state.currentView', context), 'favorites');
    assert(!node('favorites-section').classList.contains('hidden'));
    assert(node('search-results').classList.contains('hidden'));
    assert.strictEqual(loads, 0, 'filter transitions should stay on the highlighted index');

    // A full-catalog scan must yield before doing fuzzy work. Drive those
    // yields explicitly so a stale scan can finish after its replacement.
    const resumes = [];
    context.scheduler = { postTask: () => new Promise(resolve => resumes.push(resolve)) };
    const scanned = [];
    context.Fuse = function (items) {
        this.getIndex = () => ({ size: () => items.length });
        this.search = query => {
            scanned.push(query);
            return items.filter(item => item.n.includes(query) || item.d === query)
                .map(item => ({ item, score: item.score }));
        };
    };
    reset();
    const skill = (n, score, extra = {}) => ({ n, i: 'owner/' + n, c: 'dev', g: [], score, ...extra });
    const catalog = [skill('second', 0.2), ...Array.from({length: 511}, (_, i) => skill('unused' + i, 1)),
        skill('best', 0.1, { d: 'second' }), skill('second-copy', 0.2), skill('long-query-match', 0.3)];
    const loading = context.activateFullSearch();
    finish({ s: catalog, isLite: false, t: catalog.length });
    await loading;
    const names = () => vm.runInContext('state.results.map(r => r.item.n).join(",")', context);
    context.search('first');
    const old = context.waitForSearchCompletion();
    await settle();
    context.search('second');
    assert.strictEqual(names(), 'second,second-copy');
    assert.match(node('result-count').textContent, /Searching/);
    assert.deepStrictEqual(scanned, []);
    assert.strictEqual(resumes.length, 2);
    const area = node('search-results');
    const body = context.document.body = element();
    let markup = area.innerHTML, card, heart;
    function paint(html) {
        markup = html;
        if (context.document.activeElement === heart) context.document.activeElement = body;
        assert(html.includes('data-install="owner/second"'));
        card = {...element(), dataset: { install: 'owner/second', branch: 'main' }};
        heart = {...element(), closest: selector => selector === '.skill-card' ? card : null,
            getAttribute: () => null, focus: () => { context.document.activeElement = heart; }};
        card.querySelector = selector => selector === 'button.favorite-btn' ? heart : null;
    }
    paint(markup);
    Object.defineProperty(area, 'innerHTML', { configurable: true, get: () => markup, set: paint });
    area.contains = target => target === card || target === heart;
    area.querySelectorAll = selector => selector === '.skill-card' ? [card] : [];
    const focusedPreview = heart;
    focusedPreview.focus();
    const resumeOld = resumes.shift();
    const latest = context.waitForSearchCompletion();
    while (resumes.length) { resumes.shift()(); await settle(); }
    assert.strictEqual(await latest, true);
    assert.notStrictEqual(heart, focusedPreview);
    assert.strictEqual(context.document.activeElement, heart, 'focus follows the reranked skill');
    delete area.innerHTML;
    area.innerHTML = markup;
    delete area.contains;
    delete area.querySelectorAll;
    assert.strictEqual(names(), 'best,second,second-copy');
    assert.strictEqual(node('result-count').textContent, '3 results');
    resumeOld();
    assert.strictEqual(await old, false);
    assert(!scanned.includes('first'));
    assert.strictEqual(names(), 'best,second,second-copy');
    context.search('missing');
    assert(node('empty-state').classList.contains('hidden'));
    context.search('');
    resumes.shift()();
    await settle();
    assertFeatured();
    assert.strictEqual(names(), '');

    // Browsers without the scheduling API still yield via a timer.
    delete context.scheduler;
    context.search('second');
    change('sort-filter', 'name');
    assert.strictEqual(await context.waitForSearchCompletion(), true);
    assert.strictEqual(names(), 'best,second,second-copy');
    context.search('missing');
    assert.strictEqual(await context.waitForSearchCompletion(), true);
    assert.strictEqual(node('result-count').textContent, '0 results');
    assert(!node('empty-state').classList.contains('hidden'));

    // Only the last batch has a viable field. Empty batches skip Fuse.
    scanned.length = 0;
    context.search('long-query-match');
    assert.strictEqual(await context.waitForSearchCompletion(), true);
    assert.deepStrictEqual(scanned, ['long-query-match']);
    assert.strictEqual(names(), 'long-query-match');
    const candidate = context.longQueryCandidate('abcdefghij');
    assert(candidate({ d: 'prefix ABCDEF suffix' })); // four deletions at the threshold
    assert(candidate({ g: ['unrelated', 'abc-de-fghij'] }));
    assert(candidate({ c: 'abxxefghij' }));
    assert(!candidate({ n: 'abcde' }));
    const unicode = context.longQueryCandidate('数据分析📊结果测试');
    assert(unicode({ n: '更多数据分析📊结果测试' }));
    // Fuse accepts either 32-unit window, including an overlapping tail.
    for (const length of [32, 33, 47, 63, 64]) {
        const q = 'a'.repeat(length - 32) + 'b'.repeat(32);
        const accepts = context.longQueryCandidate(q);
        assert(accepts({ n: q.slice(0, 32) }));
        assert(accepts({ d: q.slice(-32) }));
        assert(!accepts({ n: 'unrelated' }));
    }

    // Expanding the literal-name preview should survive its final ranking.
    reset();
    change('sort-filter', 'relevance');
    context.scheduler = { postTask: () => new Promise(resolve => resumes.push(resolve)) };
    const hits = Array.from({ length: 65 }, (_, i) => skill('page' + i, 0.2));
    const paged = [...hits, ...Array.from({ length: 447 }, (_, i) => skill('unused' + i, 1)),
        skill('bonus', 0.1, { d: 'page' })];
    const expanding = context.activateFullSearch();
    finish({ s: paged, isLite: false, t: paged.length });
    await expanding;
    const cards = () => Array.from(node('search-results').innerHTML.matchAll(
        /class="skill-card" data-install="([^"]+)"/g), match => match[1]);
    const more = () => node('load-more-btn').listeners.click({ type: 'click' });
    const submit = () => node('search-input').listeners.keydown({ key: 'Enter', target: { value: 'page' } });
    submit();
    assert.strictEqual(cards().length, 20);
    more();
    resumes.shift()();
    await settle();
    more();
    assert.deepStrictEqual(cards(), hits.slice(0, 60).map(item => item.i));
    resumes.shift()();
    assert.strictEqual(await context.waitForSearchCompletion(), true);
    const ranked = ['owner/bonus', ...hits.map(item => item.i)];
    assert.deepStrictEqual(cards(), ranked.slice(0, 60));
    assert(!node('load-more').classList.contains('hidden'));
    more();
    assert.deepStrictEqual(cards(), ranked);
    assert(node('load-more').classList.contains('hidden'));

    // A fresh scan does not inherit the previous expansion.
    submit();
    assert.strictEqual(cards().length, 20);
    while (resumes.length) { resumes.shift()(); await settle(); }
    assert.strictEqual(await context.waitForSearchCompletion(), true);
    assert.deepStrictEqual(cards(), ranked.slice(0, 20));
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
