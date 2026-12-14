"""Exercise rendered registry copy controls without accessing a real clipboard."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_copy_controls_offer_the_exact_command_when_clipboard_writes_fail():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const skill = { n: 'Example', i: 'acme/kit/测试 工具/SKILL.md', b: 'feature/demo' };
const command = "npx skills add 'acme/kit/测试 工具#feature%2Fdemo'";
const plugin = 'plugin add "Example & <test>"';
const timers = [];
function element(tag) {
    return {
        tag, style: {}, attrs: {}, handlers: {},
        setAttribute(name, value) { this.attrs[name] = value; },
        addEventListener(name, fn) { this.handlers[name] = fn; },
        append(...children) { this.children = children; },
        select() { this.selected = true; },
        remove() { this.removed = true; }
    };
}
const ctx = vm.createContext({
    window: {}, navigator: {}, categoryDisplayName: name => name,
    elements: { modal: { classList: { remove() {} } }, modalBody: {} },
    state: { favorites: [], index: { s: [skill] } },
    document: { addEventListener() {}, getElementById: () => null, createElement: element },
    setTimeout(fn, ms) { assert.equal(ms, 1500); timers.push(fn); }
});
for (const file of ['skill-source', 'app-render']) {
    vm.runInContext(fs.readFileSync('docs/js/' + file + '.js', 'utf8'), ctx);
}

function control(html) {
    const tag = html.match(/<button class="copy-btn"[^>]+>/)[0];
    const handler = tag.match(/onclick="(\w+)\(event\)"/)[1];
    const classes = new Set();
    const rows = [];
    const button = {
        isConnected: true, classList: { add: k => classes.add(k), remove: k => classes.delete(k) },
        getAttribute(key) {
            const value = tag.match(new RegExp(key + '="([^"]*)"'))?.[1];
            return value?.replaceAll('&lt;', '<').replaceAll('&gt;', '>')
                .replaceAll('&quot;', '"').replaceAll('&amp;', '&');
        },
        closest(selector) {
            assert.equal(selector, '.install-cmd');
            return { after: row => rows.push(row) };
        }
    };
    return {
        button, copied: () => classes.has('copied'), visible: () => rows.filter(row => !row.removed),
        click() {
            let stopped = false;
            const result = ctx[handler]({ currentTarget: button, stopPropagation() { stopped = true; } });
            assert(stopped);
            return result;
        }
    };
}

(async () => {
    await ctx.showSkillDetail({ dataset: { install: skill.i, branch: skill.b } });
    const card = control(ctx.createSkillCard(skill));
    const detail = control(ctx.elements.modalBody.innerHTML);
    const pluginCard = control(ctx.createPluginCard({ name: 'Plugin', install: plugin }));
    assert.doesNotMatch(ctx.createSkillCard({ ...skill, tier: 'listed' }), /copy-btn/);
    assert.doesNotMatch(ctx.createSkillCard({ ...skill, i: 'local/dev/example' }), /copy-btn/);
    assert.doesNotMatch(ctx.createPluginCard({ name: 'Plugin' }), /copy-btn/);

    for (const [button, expected] of [[card, command], [detail, command], [pluginCard, plugin]]) {
        for (const clipboard of [undefined, { writeText() { throw Error('blocked'); } },
             { writeText: () => Promise.reject(Error('denied')) }]) {
            ctx.navigator.clipboard = clipboard;
            await button.click();
            assert(!button.copied());
            assert.equal(button.visible().length, 1);
            const row = button.visible()[0];
            const [notice, field] = row.children;
            assert.equal(notice.attrs.role, 'alert');
            assert.match(notice.textContent, /copy failed/i);
            assert.equal(field.tag, 'textarea');
            assert(field.readOnly && field.attrs['aria-label']);
            assert.equal(field.value, expected);
            assert(!field.selected);
            field.handlers.focus();
            assert(field.selected);
            let stopped = false;
            row.handlers.click({ stopPropagation() { stopped = true; } });
            assert(stopped, 'manual copy must not open the detail modal');
        }
        const writes = [];
        ctx.navigator.clipboard = { writeText: async value => writes.push(value) };
        await button.click();
        assert.deepEqual(writes, [expected]);
        assert(button.copied());
        assert.equal(button.visible().length, 0);
        await button.click();
        timers.shift()();
        assert(button.copied(), 'old timer must not clear the newer checkmark');
        timers.shift()();
        assert(!button.copied());
    }

    function deferred() {
        let resolve, reject;
        const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; });
        return { promise, resolve, reject };
    }
    const older = [deferred(), deferred(), deferred()];
    let index = 0;
    ctx.navigator.clipboard = { writeText: () => older[index++].promise };
    const pending = [card.click(), detail.click(), pluginCard.click()];
    pluginCard.button.isConnected = false;
    ctx.navigator.clipboard = undefined;
    await card.click();
    ctx.navigator.clipboard = { writeText: async () => {} };
    await detail.click();
    older[0].resolve();
    older[1].reject(Error('late failure'));
    older[2].reject(Error('card replaced'));
    await Promise.all(pending);
    assert(!pluginCard.copied() && !pluginCard.visible().length);
    assert(detail.copied() && !detail.visible().length);
    assert(!card.copied() && card.visible().length === 1);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
