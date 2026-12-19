"""Exercise the real document shortcut listener with inert catalog and comment fixtures."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_detail_escape_leaves_ime_cancellation_to_the_editor():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const app = ['skill-source', 'app-render', 'artifact-api', 'search-results', 'app']
    .map(name => fs.readFileSync('docs/js/' + name + '.js', 'utf8')).join('\n');
const record = { n: 'Demo', i: 'sample/demo', c: 'oth', g: [], r: 1, tier: 'listed' };
const fixtures = {
    'category-taxonomy.json': {
        schema_version: 1, taxonomy_schema_version: 2, updated_at: 'test',
        default_category: 'other', default_code: 'oth', category_count: 1,
        categories: [{ slug: 'other', code: 'oth', display_name: 'Other', parent: '' }]
    },
    'search-index-lite.json': {
        schema_version: 1, version: 'test', updated_at: 'test', total_count: 2, raw_count: 2,
        included_count: 1, limit: 1, dedupe_key: 'install|branch', skills: [record]
    },
    'featured.json': { skills: [] }, 'categories/index.json': { categories: [] },
    'plugins.json': { plugins: [] }, 'stats.json': {}
};
const nodes = new Map(), handlers = {}, requests = [];
function node(id) {
    if (!nodes.has(id)) {
        const classes = new Set();
        nodes.set(id, {
            id, value: '', isConnected: true, listeners: {}, querySelector: node,
            addEventListener(key, handler) { this.listeners[key] = handler; },
            focus() { document.activeElement = this; },
            setAttribute() {}, removeAttribute() {},
            classList: {
                add: c => classes.add(c), remove: c => classes.delete(c), contains: c => classes.has(c),
                toggle: (c, on) => on ? classes.add(c) : classes.delete(c)
            }
        });
    }
    return nodes.get(id);
}
const document = {
    documentElement: node('root'), getElementById: node, querySelector: node, querySelectorAll: () => [],
    addEventListener(key, fn) { (handlers[key] ||= []).push(fn); }
};
const context = {
    document, URLSearchParams, localStorage: { getItem: () => null }, Fuse: function() {},
    window: { SkillsDB: { getSkillStats: async () => ({}), getComments: async () => [] } },
    fetch: async url => { requests.push(url); return { ok: true, json: async () => fixtures[url] }; }
};
const fire = event => handlers.keydown.forEach(fn => fn(event));
const hidden = () => node('skill-modal').classList.contains('hidden');
(async () => {
    await vm.runInNewContext(app, context);
    for (const id of ['comment-content', 'comment-nickname']) {
        await context.showSkillDetail({ dataset: { install: record.i } });
        assert(node('modal-body').innerHTML.includes('id="' + id + '"'));
        const target = node(id);
        target.focus();
        target.value = '草稿';
        fire({ target, key: 'Escape', isComposing: true, keyCode: 27 });
        assert(!hidden());
        fire({ target, key: 'Escape', isComposing: false, keyCode: 229 });
        assert(!hidden(), 'IME cancellation must not close the comment editor');
        assert.equal(document.activeElement, target);
        assert.equal(target.value, '草稿');
        fire({ target, key: 'Escape', isComposing: false, keyCode: 27 });
        assert(hidden(), 'an ordinary Escape still closes the dialog');
    }
    assert.deepEqual(requests.sort(), Object.keys(fixtures).sort());
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
