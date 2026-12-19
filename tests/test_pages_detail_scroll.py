"""Offline skill detail navigation checks, with no browser or network."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_related_skill_starts_at_the_top_without_scrolling_on_source_refresh():
    result = subprocess.run(
        ["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

async function exercise(owner, offset, branch, listed) {
    const modal = { scrollTop: 0, classList: { remove() {} } };
    const panel = { scrollTop: 0 };
    const body = { parentElement: panel };
    const pending = [];
    let markup, sources;
    Object.defineProperty(body, 'innerHTML', { set(html) {
        markup = html;
        sources = { innerHTML: '' };
    } });
    const skills = ['a', 'b'].map(n => ({
        n: 'Skill-' + n, i: 'demo/' + n, b: branch, g: ['shared'], c: 'dev',
        r: 2, d: ('detail ' + n + ' ').repeat(90), canonical_id: n,
        tier: listed ? 'listed' : 'archived'
    }));
    const ctx = {
        elements: { modal, modalBody: body }, window: {},
        document: {
            addEventListener() {},
            getElementById: id => id === 'skill-source-copies' ? sources : null
        },
        state: { index: { s: skills }, favorites: [], results: [], featured: [], categoryCache: {} },
        categoryDisplayName: () => 'Development', normalizeSkillRecord: skill => skill,
        fetchJson: () => new Promise(resolve => pending.push(resolve))
    };
    vm.createContext(ctx);
    for (const file of ['skill-source', 'app-render']) {
        vm.runInContext(fs.readFileSync('docs/js/' + file + '.js', 'utf8'), ctx);
    }
    const scroller = owner === 'panel' ? panel : modal;
    await ctx.showSkillDetail({ dataset: { install: 'demo/a', branch } });
    for (const name of ['b', 'a']) {
        scroller.scrollTop = offset;
        const original = markup;
        await ctx.showSkillDetail({ dataset: { install: 'demo/missing', branch } });
        assert.equal(markup, original);
        assert.equal(scroller.scrollTop, offset);

        const match = markup.match(/class="similar-card" data-install="([^"]+)" data-branch="([^"]+)" onclick="showSkillDetail\(this\)"/);
        assert.ok(match);
        assert.equal(match[1], 'demo/' + name);
        assert.equal(match[2], branch);
        await ctx.showSkillDetail({
            dataset: { install: match[1], branch: match[2] },
            classList: { contains: value => value === 'similar-card' }
        });
        assert.ok(markup.split('</h2>')[0].includes('Skill-' + name));
        assert.equal(modal.scrollTop + panel.scrollTop, 0, 'new detail scroll');

        // Scrolling to read the new skill must survive both old and current responses.
        scroller.scrollTop = 123;
        const record = { id: name, copies: 1, source_copies: [{ install: match[1], branch }] };
        for (const resolve of pending.splice(0)) resolve({ skills: [record] });
        await Promise.resolve();
        await Promise.resolve();
        if (!listed) assert.ok(sources.innerHTML.includes('Found in 1'));
        assert.equal(scroller.scrollTop, 123);
    }
}

(async () => {
    for (const owner of ['modal', 'panel'])
        for (const offset of [0, 130, 270, 410])
            for (const branch of ['main', 'Release/v2'])
                for (const listed of [false, true])
                    await exercise(owner, offset, branch, listed);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
