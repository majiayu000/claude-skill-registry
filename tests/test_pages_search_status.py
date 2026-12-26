"""Offline markup/state checks; these do not test screen-reader announcements."""

import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SearchStatusTests(unittest.TestCase):
    def test_initial_status_and_quick_search_markup(self):
        class Elements(HTMLParser):
            def __init__(self):
                super().__init__()
                self.elements = []

            def handle_starttag(self, tag, attrs):
                self.elements.append((tag, dict(attrs)))

        parsed = Elements()
        parsed.feed((ROOT / "docs/index.html").read_text(encoding="utf-8"))
        count = next(attrs for _, attrs in parsed.elements if attrs.get("id") == "result-count")
        self.assertEqual(count.get("role"), "status")
        self.assertEqual(count.get("aria-atomic"), "true")
        views = [a for tag, a in parsed.elements if tag == "button" and "nav-tab" in a.get("class", "").split()]
        self.assertEqual([a["data-view"] for a in views if a.get("aria-current") == "true"], ["featured"])
        scope = next(
            attrs for _, attrs in parsed.elements if attrs.get("class") == "search-scope-row"
        )
        self.assertEqual(scope.get("aria-live"), "polite")
        search = next(a for _, a in parsed.elements if a.get("id") == "search-input")
        self.assertIn("search-scope", search.get("aria-describedby", "").split())
        self.assertTrue(any(a.get("id") == "search-scope" for _, a in parsed.elements))
        for tag, element_id in (("h3", "empty-search-heading"), ("p", "empty-search-advice")):
            self.assertEqual(sum(t == tag and a.get("id") == element_id for t, a in parsed.elements), 1)
        shortcuts = [(tag, attrs) for tag, attrs in parsed.elements if "data-query" in attrs]
        self.assertTrue(shortcuts)
        for tag, attrs in shortcuts:
            self.assertEqual(tag, "button")
            self.assertEqual(attrs.get("type"), "button")
            self.assertIn("tag", attrs.get("class", "").split())
            self.assertIn("disabled", attrs)
            self.assertNotIn("tabindex", attrs)
        # Announce the summary, not every result card or the elapsed milliseconds.
        for element_id in ("search-results", "search-time", "empty-state", "loading"):
            attrs = next(a for _, a in parsed.elements if a.get("id") == element_id)
            self.assertNotIn("aria-live", attrs)
            self.assertNotIn("role", attrs)

    def test_search_and_loading_status_transitions(self):
        result = subprocess.run(
            ["node", "-e", r"""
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
        listeners: {}, addEventListener(type, handler) { this.listeners[type] = handler; },
        setAttribute() {}, removeAttribute() {},
        appendChild() {}, querySelector: () => element(),
        insertAdjacentHTML(_, html) { this.innerHTML += html; }
    };
}
const node = id => {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
};
const views = ['featured', 'leaderboard', 'stats', 'plugins', 'favorites'].map(view => {
    const button = element();
    button.dataset.view = view;
    const attrs = new Map();
    button.setAttribute = (key, value) => attrs.set(key, value);
    button.removeAttribute = key => attrs.delete(key);
    button.getAttribute = key => attrs.get(key);
    return button;
});
function assertCurrent(view) {
    for (const button of views) {
        const current = button.dataset.view === view;
        assert.strictEqual(button.classList.contains('active'), current);
        assert.strictEqual(button.getAttribute('aria-current'), current ? 'true' : undefined);
    }
}
const shortcut = element();
shortcut.classList.add('tag');
shortcut.dataset.query = 'python';
shortcut.disabled = true;
const context = {
    URLSearchParams,
    document: {
        getElementById: node, querySelector: () => element(),
        querySelectorAll: selector => selector === '.nav-tab' ? views :
            selector === '#quick-tags button[data-query]' ? [shortcut] : [],
        addEventListener() {}, createElement: () => element(), documentElement: element()
    },
    localStorage: { getItem: () => null },
    performance: { now: () => 0 }, console: { error() {} }, setTimeout, clearTimeout,
    fetch: async () => ({ ok: true, json: async () => ({}) })
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('docs/js/skill-source.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('docs/js/app-render.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('docs/js/artifact-api.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('docs/js/search-results.js', 'utf8'), context);
const app = fs.readFileSync('docs/js/app.js', 'utf8');
// Load the real functions/listeners, but control when initialization completes.
vm.runInContext(app.replace(/\ninit\(\);\s*$/, ''), context);
vm.runInContext(`
    state.index = { s: [], isLite: true, includedCount: 2, t: 10 };
    state.stats = {};
    state.fuse = { search: () => [{ item: {
        n: 'Review', d: 'Review code', i: 'acme/review', c: 'dev', g: [], r: 1,
        u: 'skills/review-example/'
    }}] };
`, context);
context.updateRegistryCountDisplay();
const heading = node('empty-search-heading');
const advice = node('empty-search-advice');
assert.strictEqual(heading.textContent, 'No matches in highlights');
assert(advice.textContent.includes('Search all'));
assert.strictEqual(node('search-scope').textContent,
    'Searching 2 highlighted of 10 source entries');
context.search('review');
assert.strictEqual(node('result-count').textContent, '1 results in highlighted index');
assert.strictEqual(context.getSearchResultCount(), 1);
assert(node('search-results').innerHTML.includes('href="skills/review-example/"'));
assert(node('empty-state').classList.contains('hidden'));
// A tab click bypasses the empty-query path. Never label Featured with
// the previous search's result count and elapsed time.
function openTab(view) {
    node('nav-tabs').listeners.click({ target: { closest: () => ({ dataset: { view } }) } });
}
function assertFeaturedStatus() {
    assert(!node('featured-section').classList.contains('hidden'));
    assert(!node('stats-bar').classList.contains('hidden'));
    assert.strictEqual(node('result-count').textContent, '');
    assert.strictEqual(node('search-time').textContent, '');
}
assert(node('search-time').textContent);
openTab('featured');
assertFeaturedStatus();
vm.runInContext('state.fuse.search = () => []', context);
context.loadFullSearchIndex = async () => { throw Error('offline'); };
context.search('missing');
assert.strictEqual(node('result-count').textContent, '0 results in highlighted index');
assert(node('empty-state').classList.contains('hidden'));

(async () => {
    await context.activateFullSearch();
    assert(!node('empty-state').classList.contains('hidden'));
    context.fetchJson = async () => { throw Error('offline'); };
    await context.init();
    assert.strictEqual(shortcut.disabled, true);
    assert.strictEqual(node('search-scope').textContent,
        'Failed to load skills index. Reload the page to try again.');

    context.loadFullSearchIndex = async () => { throw Error('offline'); };
    const failed = context.activateFullSearch();
    assert.strictEqual(heading.textContent, 'Checking the full catalog…');
    assert(!advice.textContent.includes('Search all'));
    assert.strictEqual(node('search-scope').textContent,
        'Loading the complete offline search index…');
    await failed;
    assert.strictEqual(node('search-scope').textContent, 'Full search failed: offline');
    assert.strictEqual(node('search-all-btn').disabled, false);
    assert.strictEqual(heading.textContent, 'Full search unavailable');
    assert(advice.textContent.includes('Retry Search all'));

    context.loadFullSearchIndex = async () => ({ s: [], isLite: false, t: 10 });
    context.Fuse = function () { this.search = () => []; };
    await context.activateFullSearch();
    assert.strictEqual(node('search-scope').textContent, 'Searching all 10 source entries');
    assert.strictEqual(node('result-count').textContent, '0 results');
    assert.strictEqual(context.getSearchResultCount(), 0);
    assert.strictEqual(node('search-all-btn').disabled, true);
    assert(!node('empty-state').classList.contains('hidden'));
    assert.strictEqual(heading.textContent, 'No skills found');
    assert(!advice.textContent.includes('Search all'));

    // A native button supplies a single click for pointer or keyboard activation.
    const queries = [];
    context.Fuse = function () { this.search = query => { queries.push(query); return []; }; };
    context.fetchJson = async url => url === 'category-taxonomy.json' ? {
        schema_version: 1, taxonomy_schema_version: 2, updated_at: '2026-01-01',
        default_category: 'other', default_code: 'oth', category_count: 1,
        categories: [{ slug: 'other', code: 'oth', display_name: 'Other', parent: '' }]
    } : { v: '1', t: 0, s: [] };
    const loading = context.init();
    assert.strictEqual(shortcut.disabled, true);
    await loading;
    assert.strictEqual(shortcut.disabled, false);
    node('quick-tags').listeners.click({ target: shortcut });
    assert.strictEqual(node('search-input').value, 'python');
    assert.deepStrictEqual(queries, ['python']);
    assert.strictEqual(node('result-count').textContent, '0 results');
    openTab('favorites');
    assertCurrent('favorites');
    assert(node('stats-bar').classList.contains('hidden'));
    openTab('featured');
    assertCurrent('featured');
    assertFeaturedStatus();
    context.search('python');
    assertCurrent(null);
    openTab('favorites');
    assertCurrent('favorites');
    await context.searchWithFiltersOnly();
    assertCurrent(null);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
