"""Offline detail-dialog checks with a synthetic community service."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_community_responses_and_ratings_belong_to_the_open_detail():
    result = subprocess.run(
        ["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function deferred() {
    let resolve, reject;
    const promise = new Promise((done, fail) => { resolve = done; reject = fail; });
    return { promise, resolve, reject };
}
const turn = () => new Promise(resolve => setImmediate(resolve));
const nodes = new Map();
const alerts = [];
const button = '.submit-comment-btn';
let click, stars;

function element(install = '') {
    const classes = new Set();
    return {
        textContent: '', value: '', innerHTML: '',
        getAttribute: key => key === 'data-install' ? install : null,
        classList: {
            contains: name => classes.has(name), add: name => classes.add(name),
            remove: name => classes.delete(name),
            toggle: (name, flag = !classes.has(name)) => flag ? classes.add(name) : classes.delete(name)
        }
    };
}
// Replacing modal-body replaces its child controls, including on a same-skill reopen.
const body = {
    set innerHTML(markup) {
        const [, install] = markup.match(/class="submit-comment-btn" data-install="([^"]+)"/);
        for (const id of ['like-btn', 'like-count', 'comment-count-display', 'comments-list',
                          'comment-nickname', 'comment-content', button]) {
            nodes.set(id, element(install));
        }
        stars = Array.from({ length: 5 }, () => element());
    }
};
const node = id => nodes.get(id);
const db = {
    getSkillStats: async () => ({ likes_count: 2, comments_count: 1 }),
    getComments: async install => [{ content: install, nickname: 'Test', created_at: '2026-12-01' }],
    addComment: async () => ({ success: true })
};
const context = {
    document: {
        getElementById: node, querySelector: node,
        querySelectorAll: selector => selector === '.rating-star' ? stars : [],
        addEventListener: (name, handler) => { if (name === 'click') click = handler; }
    },
    elements: { modal: element(), modalBody: body }, window: { SkillsDB: db },
    alert: message => alerts.push(message), console,
    state: { index: { s: ['a', 'b'].map(n => ({ n, i: 'acme/' + n, g: [], r: 0 })) },
             favorites: [], featured: [], results: [], categoryCache: {} },
    categoryDisplayName: () => 'Test'
};
vm.createContext(context);
for (const file of ['skill-source', 'app-render']) {
    vm.runInContext(fs.readFileSync('docs/js/' + file + '.js', 'utf8'), context);
}
const open = name => context.showSkillDetail({ dataset: { install: 'acme/' + name } });
function rate(n) {
    const target = stars[n - 1];
    target.dataset = { rating: String(n) };
    target.classList.add('rating-star');
    click({ target });
}
function post(text) {
    node('comment-content').value = text;
    return context.handleSubmitComment({ currentTarget: node(button) });
}

(async () => {
    const {getSkillStats, getComments, addComment} = db;
    const stats = deferred();
    db.getSkillStats = () => stats.promise;
    await open('a');
    rate(5);
    db.getSkillStats = getSkillStats;
    await open('b');
    await turn();
    stats.resolve({ likes_count: 13, comments_count: 9, liked: true });
    await turn();
    assert.equal(node('like-count').textContent, 2);
    assert(!node('like-btn').classList.contains('liked'));
    assert.match(node('comment-count-display').textContent, /^1\b/);
    assert.match(node('comments-list').innerHTML, /acme\/b/);

    // No hidden rating should be sent with the new skill's comment.
    const sent = [];
    db.addComment = async (...args) => { sent.push(args); return { success: true }; };
    await post('new');
    assert.deepEqual(sent[0], ['acme/b', 'new', 'Anonymous', null]);
    assert.equal(node('comment-content').value, '');
    assert.equal(node(button).disabled, false);

    // The install path can be identical on a second visit. A path check alone
    // would still let the earlier response replace newer comments.
    const stale = deferred();
    db.getComments = () => stale.promise;
    await open('a');
    await turn();
    db.getComments = getComments;
    await open('a');
    await turn();
    stale.resolve(await getComments('old visit'));
    await turn();
    assert.match(node('comments-list').innerHTML, /acme\/a/);

    for (const phase of ['posting', 'refreshing', 'failed', 'rejected']) {
        await open('a');
        await turn();
        const late = deferred();
        db.addComment = phase === 'refreshing' ? addComment : () => late.promise;
        if (phase === 'refreshing') db.getComments = () => late.promise;
        const pending = post('old');
        await turn();
        db.getComments = getComments;
        db.addComment = async (...args) => { sent.push(args); return { success: true }; };
        await open('b');
        await turn();
        rate(4);
        node('comment-content').value = 'draft';
        if (phase === 'rejected') late.reject(Error('offline'));
        else late.resolve(phase === 'refreshing' ? await getComments('old') : { success: phase !== 'failed' });
        await pending;
        assert.equal(node('comment-content').value, 'draft');
        assert.match(node('comment-count-display').textContent, /^1\b/);
        assert.match(node('comments-list').innerHTML, /acme\/b/);
        assert.equal(stars.filter(s => s.classList.contains('active')).length, 4);
        assert.deepEqual(alerts, []);
        await post('current');
        assert.deepEqual(sent.at(-1), ['acme/b', 'current', 'Anonymous', 4]);
        assert.equal(stars.filter(s => s.classList.contains('active')).length, 0);
    }

    // The opening read may finish after a write to the same detail.
    const opening = deferred();
    const writing = deferred();
    db.getComments = () => opening.promise;
    db.addComment = () => writing.promise;
    await open('a');
    await turn();
    db.getComments = () => getComments('accepted');
    rate(3);
    node('comment-nickname').value = 'First';
    const pending = post('first');
    node('comment-content').value = 'new draft';
    node('comment-nickname').value = 'Second';
    rate(4);
    writing.resolve({ success: true });
    await pending;
    assert.equal(node('comment-content').value, 'new draft');
    assert.equal(node('comment-nickname').value, 'Second');
    assert.equal(stars.filter(s => s.classList.contains('active')).length, 4);
    opening.resolve(await getComments('obsolete'));
    await turn();
    assert.match(node('comments-list').innerHTML, /accepted/);
    assert.match(node('comment-count-display').textContent, /^2\b/);

    // If even the initial stats are late, the post-write total must win.
    const lateStats = deferred();
    db.getSkillStats = () => lateStats.promise;
    db.toggleLike = async () => ({ count: 17, liked: true });
    db.addComment = addComment;
    await open('b');
    db.getSkillStats = async () => ({ comments_count: 41 });
    await context.handleLike({ currentTarget: node('like-btn') });
    await post('accepted');
    lateStats.resolve({ likes_count: 16, liked: false, comments_count: 40 });
    await turn();
    assert.equal(node('like-count').textContent, 17);
    assert(node('like-btn').classList.contains('liked'));
    assert.match(node('comment-count-display').textContent, /^41\b/);
    await post('next');
    assert.match(node('comment-count-display').textContent, /^42\b/);

    db.getComments = async () => { throw Error('refresh offline'); };
    await post('already accepted');
    assert.deepEqual(alerts, []);
    assert.equal(node(button).disabled, false);
    assert.match(node('comment-count-display').textContent, /^43\b/);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
