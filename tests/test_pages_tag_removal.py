"""Removing active tag filters should keep a keyboard user in the control group."""
import subprocess
from pathlib import Path


def test_remove_tag_labels_and_focus():
    result = subprocess.run(["node", "-e", r"""
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const nodes = new Map();
function node(id) {
    if (!nodes.has(id)) nodes.set(id, {
        listeners: {}, value: '', setAttribute() {},
        addEventListener(name, fn) { this.listeners[name] = fn; },
        querySelector: node, focus() { document.activeElement = this; }
    });
    return nodes.get(id);
}
const document = {
    documentElement: node('root'), getElementById: node,
    querySelector: node, addEventListener() {}
};
const tags = node('active-tags'), input = node('tag-filter');
let buttons = [], renders = 0, calls = 0, html = '';
Object.defineProperty(tags, 'innerHTML', {
    set(value) {
        // A full re-render removes the previously focused element.
        if (buttons.includes(document.activeElement)) document.activeElement = null;
        html = value;
        buttons = [...html.matchAll(/<button [^>]*data-tag="([^"]*)"[^>]*>/g)].map(m => ({
            dataset: { tag: m[1].replace(/&amp;/g, '&') },
            closest(selector) { return selector === '.remove-tag-btn' ? this : null; },
            focus() { document.activeElement = this; }
        }));
        renders++;
    }
});
tags.querySelectorAll = selector => selector === '.remove-tag-btn' ? buttons : [];
const code = ['app-render', 'search-results', 'app']
    .map(name => fs.readFileSync('docs/js/' + name + '.js', 'utf8')).join('\n');
vm.runInNewContext(code.replace(/\ninit\(\);\s*$/, '\nrunFilterSearch = notify;'), {
    document, localStorage: {getItem: () => null},
    notify() { calls++; }
});
function add(value) {
    input.value = value;
    input.listeners.keydown({key: 'Enter', target: input, preventDefault() {}});
}
function remove(i) { tags.listeners.click({target: buttons[i]}); }
add('alpha'); add('A&B'); add('数据库');
assert.equal(renders, 3);
assert(html.includes('aria-label="Remove tag a&amp;b"'));
assert(html.includes('aria-label="Remove tag 数据库"'));
buttons[1].focus();
remove(1);
assert.equal(document.activeElement, buttons[1]);
assert.equal(document.activeElement.dataset.tag, '数据库');
remove(1);
assert.equal(document.activeElement, buttons[0]);
remove(0);
assert.equal(document.activeElement, input);
add('first'); add('second'); add('third'); add('fourth');
const outside = node('clear-filters');
outside.focus();
remove(0);
assert.equal(document.activeElement, outside);
buttons[1].focus();
remove(0);
assert.equal(document.activeElement, buttons[0]);
assert.equal(document.activeElement.dataset.tag, 'third');
assert.equal(calls, 12);
"""], cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
