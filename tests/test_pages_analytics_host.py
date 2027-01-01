"""Offline analytics host-scope checks with an inert document and collector."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_analytics_is_initialized_only_on_public_host():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('docs/js/analytics.js', 'utf8');

function load(hostname) {
    const created = [];
    const inserted = [];
    const listeners = new Map();
    const tracked = [];
    const context = {
        location: { hostname, pathname: '/skills/fixture/' },
        document: {
            createElement(tag) {
                const element = { tag, dataset: {} };
                created.push(element);
                return element;
            },
            head: { appendChild: element => inserted.push(element) },
            addEventListener: (event, handler) => listeners.set(event, handler),
        },
        umami: { track: (name, payload) => tracked.push([name, payload]) },
        getSelection: () => ({
            anchorNode: { nodeType: 1, closest: selector => selector === 'pre, code' },
        }),
    };
    vm.runInNewContext(source, context);
    return { created, inserted, listeners, tracked };
}

for (const host of ['localhost', '127.0.0.1', 'preview.example.invalid',
                    'majiayu000.github.io.example.invalid', '']) {
    const result = load(host);
    assert.equal(result.created.length, 0, host + ': do not create third-party script');
    assert.equal(result.inserted.length, 0, host + ': do not load analytics script');
    assert.equal(result.listeners.size, 0, host + ': do not attach analytics handlers');
}

const publicPage = load('majiayu000.github.io');
assert.equal(publicPage.inserted.length, 1);
assert.equal(publicPage.inserted[0].dataset.domains, 'majiayu000.github.io');
assert.equal(publicPage.listeners.size, 2);

const click = publicPage.listeners.get('click');
click({ target: { closest: selector => selector === '.copy-btn, #copy-install'
    ? { getAttribute: name => name === 'data-install' ? 'fixture/skill' : null }
    : null } });
click({ target: { closest: selector => selector === 'a[href]'
    ? { href: 'https://github.com/fixture/skill' } : null } });
publicPage.listeners.get('copy')();
assert.deepEqual(JSON.parse(JSON.stringify(publicPage.tracked)), [
    ['install-copy', { skill: 'fixture/skill' }],
    ['outbound-source', { href: 'https://github.com/fixture/skill' }],
    ['install-copy', { skill: 'skills/fixture/' }],
]);
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
