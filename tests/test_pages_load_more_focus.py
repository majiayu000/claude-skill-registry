"""Keyboard pagination in the registry search results."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_load_more_starts_at_first_new_card_only_for_keyboard():
    result = subprocess.run(["node", "-e", r"""
const fs = require('fs');
const assert = require('assert');
const app = fs.readFileSync('docs/js/app.js', 'utf8');
const render = fs.readFileSync('docs/js/app-render.js', 'utf8');
function part(source, from, to) {
    const begin = source.indexOf(from);
    const end = source.indexOf(to, begin);
    assert(begin >= 0 && end > begin);
    return source.slice(begin, end);
}
const make = new Function('state', 'document', 'elements', 'CONFIG', 'createSkillCard',
    part(render, 'function displayResults(', '// A fresh view') +
    part(app, "elements.loadMoreBtn.addEventListener('click'", "elements.searchAllBtn.addEventListener('click'") +
    '\nreturn displayResults;');
const page = Number(app.match(/PAGE_SIZE: (\d+)/)[1]);
for (const total of [page + 1, 2 * page, 3 * page + 1]) {
    for (const mode of ['keyboard', 'pointer', 'unfocused', 'passive']) {
        let click, hidden = false;
        const document = { activeElement: null };
        const rows = [];
        const trigger = { addEventListener(_, listener) { click = listener; } };
        function append(html) {
            for (const match of html.matchAll(/data-install="row-(\d+)"/g)) {
                rows.push({ id: Number(match[1]), focus() {
                    assert.strictEqual(this.tabIndex, -1);
                    document.activeElement = this;
                } });
            }
        }
        const elements = {
            loadMoreBtn: trigger,
            loadMore: { classList: {
                add() { hidden = true; if (document.activeElement === trigger) document.activeElement = null; },
                remove() { hidden = false; }
            } },
            searchResults: {
                children: rows,
                set innerHTML(html) { rows.length = 0; append(html); },
                insertAdjacentHTML(where, html) { assert.strictEqual(where, 'beforeend'); append(html); }
            }
        };
        const results = Array.from({length: total}, (_, id) => ({item: {id}}));
        const state = { displayedCount: 0, results };
        const display = make(state, document, elements, { PAGE_SIZE: page },
            item => '<div data-install="row-' + item.id + '"></div>');
        display();
        assert.strictEqual(document.activeElement, null);
        for (let start = page; start < total; start += page) {
            document.activeElement = mode === 'unfocused' ? null : trigger;
            if (mode === 'passive') display();
            else click({detail: mode === 'pointer' ? 1 : 0});
            assert.strictEqual(rows.length, Math.min(total, start + page));
            assert.strictEqual(rows[start].id, start);
            assert.strictEqual(hidden, start + page >= total);
            assert.strictEqual(document.activeElement, mode === 'keyboard' ? rows[start]
                : hidden || mode === 'unfocused' ? null : trigger);
        }
    }
}
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
