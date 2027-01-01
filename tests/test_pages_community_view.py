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
let click, stars, rendered;

function element(install = '') {
    const classes = new Set();
    const attrs = new Map();
    return {
        textContent: '', value: '', innerHTML: '',
        getAttribute: key => key === 'data-install' ? install : attrs.get(key) ?? null,
        setAttribute: (key, value) => attrs.set(key, String(value)),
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
        rendered = markup;
        nodes.clear();
        if (!markup.includes('class="submit-comment-btn"')) return;
        const [, install] = markup.match(/class="submit-comment-btn" data-install="([^"]+)"/);
        nodes.delete('like-status');
        if (markup.includes('id="like-status" role="status"')) nodes.set('like-status', element());
        for (const id of ['like-btn', 'like-count', 'comment-count-display', 'comments-list',
                          'comment-nickname', 'comment-content', button]) {
            nodes.set(id, element(install));
        }
        nodes.delete('comment-post-status');
        if (markup.includes('id="comment-post-status" role="status"')) {
            nodes.set('comment-post-status', element());
        }
        nodes.get('like-count').textContent = markup.match(/id="like-count">([^<]*)<\/span>/)[1];
        stars = Array.from({ length: 5 }, () => element());
        this.ratingMarkup = markup;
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
    // The optional community script may fail while catalog search still works.
    delete context.window.SkillsDB;
    await open('a');
    await turn();
    assert.match(rendered, /Likes and comments are unavailable/);
    assert.doesNotMatch(rendered, /Loading comments|id="like-btn"|id="comment-content"|submit-comment-btn/);
    assert.match(rendered, /View on GitHub/);
    assert.match(rendered, /favorite-btn large/);

    context.window.SkillsDB = db;
    await open('a');
    await turn();
    assert.doesNotMatch(rendered, /Likes and comments are unavailable/);
    assert.match(node('comments-list').innerHTML, /acme\/a/);

    const {getSkillStats, getComments, addComment} = db;

    // An empty page says nothing about whether this is the first comment
    // unless the independent stats request also confirms an exact zero.
    const emptyMismatches = [];
    for (const [label, stats, expectFirst] of [
        ['failed', null, false], ['missing', {}, false],
        ['malformed', { comments_count: '0' }, false],
        ['positive', { comments_count: 2 }, false], ['zero', { comments_count: 0 }, true]
    ]) {
        for (const statsFirst of [true, false]) {
            const counts = deferred(), rows = deferred();
            db.getSkillStats = () => counts.promise;
            db.getComments = () => rows.promise;
            await open('a');
            const finishCounts = () => label === 'failed' ? counts.reject(Error('offline')) : counts.resolve(stats);
            if (statsFirst) { finishCounts(); await turn(); rows.resolve([]); }
            else { rows.resolve([]); await turn(); finishCounts(); }
            await turn();
            const html = node('comments-list').innerHTML;
            if (!html.includes(expectFirst ? 'No comments yet' : 'No comments returned')) {
                emptyMismatches.push(label + (statsFirst ? ':counts-first' : ':rows-first'));
            }
        }
    }
    assert.deepEqual(emptyMismatches, []);
    db.getSkillStats = getSkillStats;
    db.getComments = getComments;

    // Public comments do not need the authentication-backed stats RPC to settle.
    const slowCounts = deferred();
    db.getSkillStats = () => slowCounts.promise;
    db.getComments = async () => [{ content: 'available now', nickname: 'Test', created_at: '2026-12-01' }];
    await open('a');
    await turn();
    assert.match(node('comments-list').innerHTML, /available now/);
    assert.equal(node('like-count').textContent, '—');
    slowCounts.resolve({ likes_count: 4, comments_count: 0 });
    await turn();
    assert.equal(node('like-count').textContent, 4);
    assert.equal(node('comment-count-display').textContent, '1 comment shown');
    assert.match(node('comments-list').innerHTML, /available now/);
    Object.assign(db, { getSkillStats, getComments });

    // Preserve steps and indentation on refresh without interpreting user markup.
    const steps = 'First & second\n\n  check <file>';
    const rows = [];
    db.getComments = async () => rows;
    db.addComment = async (install, content, nickname) => {
        rows.push({ content, nickname, created_at: '2026-12-01' });
        return { success: true };
    };
    await open('a');
    await turn();
    await post(steps);
    assert.equal(rows[0].content, steps);
    assert.match(node('comments-list').innerHTML,
        /<p class="comment-text">First &amp; second\n\n  check &lt;file&gt;<\/p>/);
    const css = fs.readFileSync('docs/css/style.css', 'utf8');
    const rule = css.match(/\.comment-text\s*\{([^}]*)\}/)[1];
    assert.match(rule, /white-space:\s*(?:pre-wrap|break-spaces)\s*;/);
    assert.match(rule, /overflow-wrap:\s*anywhere\s*;/);
    Object.assign(db, { getComments, addComment });

    const stats = deferred();
    db.getSkillStats = () => stats.promise;
    await open('a');
    // Star choices must be native buttons with distinct accessible names.
    assert.match(body.ratingMarkup, /role="group" aria-label="Rating \(optional\)"/);
    const choices = [...body.ratingMarkup.matchAll(/<button\b([^>]*)>/g)]
        .map(match => match[1]).filter(attrs => attrs.includes('class="rating-star"'));
    assert.equal(choices.length, 5);
    choices.forEach((attrs, index) => {
        assert.match(attrs, /type="button"/);
        assert.doesNotMatch(attrs, /\bdisabled\b|tabindex="-1"/);
        assert(attrs.includes('data-rating="' + (index + 1) + '"'));
        assert(attrs.includes('aria-label="' + (index + 1) + ' out of 5 stars"'));
        assert.match(attrs, /aria-pressed="false"/);
    });
    const pressed = () => stars.map(s => s.getAttribute('aria-pressed'));
    rate(5);
    assert.deepEqual(pressed(), ['false', 'false', 'false', 'false', 'true']);
    rate(2);
    assert.deepEqual(pressed(), ['false', 'true', 'false', 'false', 'false']);
    assert.equal(stars.filter(s => s.classList.contains('active')).length, 2);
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

    // An optional rating can be removed without abandoning the draft.
    assert.match(rendered, /<button type="button" class="btn clear-rating">Clear rating<\/button>/);
    node('comment-nickname').value = 'Jane';
    node('comment-content').value = 'keep this';
    rate(3);
    const clear = element();
    clear.classList.add('clear-rating');
    click({ target: clear });
    assert.equal(stars.filter(s => s.classList.contains('active')).length, 0);
    assert.equal(node('comment-nickname').value, 'Jane');
    assert.equal(node('comment-content').value, 'keep this');
    assert.equal(sent.length, 1);
    await post(node('comment-content').value);
    assert.deepEqual(sent.at(-1), ['acme/b', 'keep this', 'Jane', null]);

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
        assert.deepEqual(pressed(), Array(5).fill('false'));
    }

    // A failed stats read falls back to zero even when the page succeeds.
    // The page is capped at 20, so it does not prove the exact total.
    db.getSkillStats = async () => ({ comments_count: 0 });
    db.getComments = async () => Array.from({ length: 20 }, (_, i) =>
        ({ content: 'note ' + i, nickname: 'Test', created_at: '2026-12-01' }));
    db.addComment = addComment;
    await open('a');
    await turn();
    assert.equal(node('comment-count-display').textContent, '20 comments shown');
    assert.match(node('comments-list').innerHTML, /note 19/);
    await post('accepted');
    assert.equal(node('comment-count-display').textContent, '20 comments shown');
    db.getSkillStats = async () => ({ comments_count: 41 });
    await open('b');
    await turn();
    assert.equal(node('comment-count-display').textContent, '41 comments');
    db.getSkillStats = getSkillStats;
    db.getComments = getComments;

    // A successful post need not be on the newest page. Matching text alone
    // is not proof of delivery, and a stale page must not encourage a retry.
    const receipt = () => node('comment-post-status')?.textContent || '';
    const recent = Array.from({ length: 20 }, (_, i) =>
        ({ id: 'r-' + i, content: 'same text', nickname: 'Anonymous', created_at: '2026-12-01' }));
    db.getSkillStats = async () => ({ comments_count: 48 });
    db.getComments = async () => recent;
    db.addComment = async () => ({ success: true, id: 'just-posted' });
    await open('a');
    await turn();
    await post('same text');
    assert.match(receipt(), /Comment posted.*among the comments shown/);
    assert.equal(node('comments-list').innerHTML.split('class="comment-item"').length - 1, 20);
    assert.equal(node('comment-content').value, '');
    assert.deepEqual(alerts, []);
    db.getComments = async () => [{ ...recent[0], id: 'just-posted' }, ...recent.slice(1)];
    await post('same text');
    assert.equal(receipt(), '');
    db.getComments = async () => [{ ...recent[0], id: null }];
    await post('same text');
    assert.equal(receipt(), ''); // No ID to compare, so do not claim it is missing.
    db.getComments = async () => [];
    await post('same text');
    assert.equal(receipt(), '');
    assert.match(node('comments-list').innerHTML, /Comment posted.*refresh/);
    Object.assign(db, { getSkillStats, getComments, addComment });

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
    assert.deepEqual(pressed(), ['false', 'false', 'false', 'true', 'false']);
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

    // A local fallback has no server count, even when it returns a zero placeholder.
    const clientText = fs.readFileSync('docs/js/supabase-client.js', 'utf8');
    const toggleStart = clientText.indexOf('async function toggleLike(');
    const localStart = clientText.indexOf('function toggleLikeLocal(', toggleStart);
    const toggleSource = clientText.slice(toggleStart, clientText.indexOf('\n}', localStart) + 2);
    let stored = '{}';
    db.toggleLike = vm.runInNewContext('(() => {\n' + toggleSource + '\nreturn toggleLike; })()', {
        initAuth: async () => {},
        supabaseClient: { rpc: async () => ({ error: Error('offline') }) },
        localStorage: { getItem: () => stored, setItem: (_, value) => { stored = value; } },
        console: { error() {} }
    });
    const clickLike = () => context.handleLike({ currentTarget: node('like-btn') });
    await clickLike();
    assert.equal(node('like-count').textContent, '—');
    assert.match(node('like-status').textContent, /Liked on this device/);
    assert.equal(JSON.parse(stored)['acme/b'], true);
    await clickLike();
    assert.equal(node('like-count').textContent, '—');
    assert.match(node('like-status').textContent, /Local like removed/);
    stored = '{';
    await clickLike();
    assert.match(node('like-status').textContent, /Could not confirm/);
    assert.equal(node('like-count').textContent, '—');
    db.toggleLike = async () => ({ count: 0, liked: false });
    await clickLike();
    assert.equal(node('like-count').textContent, 0);
    assert.equal(node('like-status').textContent, '');
    assert(!node('like-btn').classList.contains('liked'));
    assert.match(node('comment-count-display').textContent, /^41\b/);
    await post('next');
    assert.match(node('comment-count-display').textContent, /^42\b/);

    db.getComments = async () => { throw Error('refresh offline'); };
    await post('already accepted');
    assert.deepEqual(alerts, []);
    assert.equal(node(button).disabled, false);
    assert.match(node('comment-count-display').textContent, /^43\b/);
    assert.match(node('comments-list').innerHTML, /Comment posted.*refresh/);

    // Exercise only the two read functions; do not initialize SDK, auth or storage.
    const source = fs.readFileSync('docs/js/supabase-client.js', 'utf8');
    let response, statsResponse;
    const query = {
        rpc() { return statsResponse; },
        from() { return this; }, select() { return this; }, eq() { return this; },
        order() { return this; },
        range(start, stop) {
            assert.equal(start, 0);
            assert.equal(stop, 19);
            return response;
        }
    };
    function reader(name) {
        const begin = source.indexOf('async function ' + name + '(');
        const end = source.indexOf('\n}', begin) + 2;
        assert(begin >= 0 && end > begin);
        return vm.runInNewContext('(' + source.slice(begin, end) + ')',
            {supabaseClient: query, initAuth: async () => {}, console: {error() {}}});
    }
    db.getComments = reader('getComments');
    db.getSkillStats = getSkillStats;
    for (response of [{error: Error('offline')}, {data: null}, {data: {}}]) {
        assert.equal((await db.getComments('acme/a')).length, 0);
        await open('a');
        await turn();
        assert.match(node('comments-list').innerHTML, /role="status".*Could not load comments/);
        assert.match(node('comment-count-display').textContent, /^1\b/);
        await post('accepted');
        assert.match(node('comments-list').innerHTML, /Comment posted.*refresh/);
        assert.doesNotMatch(node('comments-list').innerHTML, /No comments yet/);
        assert.match(node('comment-count-display').textContent, /^2\b/);
        assert.deepEqual(alerts, []);
        assert.equal(node(button).disabled, false);
    }
    response = {data: []};
    await open('a');
    await turn();
    assert.match(node('comments-list').innerHTML, /No comments returned/);
    db.getSkillStats = async () => ({ comments_count: 0 });
    await open('b');
    await turn();
    assert.match(node('comments-list').innerHTML, /No comments yet/);
    await post('accepted');
    assert.match(node('comments-list').innerHTML, /Comment posted.*refresh/);
    response = {data: await getComments('recovered')};
    db.getSkillStats = getSkillStats;
    await open('b');
    await turn();
    assert.match(node('comments-list').innerHTML, /recovered/);

    // If both reads fail, the fallback zero is not evidence for a count.
    db.getSkillStats = reader('getSkillStats');
    // Do not show a public zero while the details RPC is pending or unavailable.
    const pendingStats = deferred();
    statsResponse = pendingStats.promise;
    await open('b');
    assert.equal(node('like-count').textContent, '—');
    pendingStats.resolve({data: {likes_count: 0, comments_count: 0}});
    await turn();
    assert.equal(node('like-count').textContent, 0);
    for (const count of [null, false, '5', -1, 1.3, {}, []]) {
        statsResponse = {data: {likes_count: count, comments_count: 0}};
        await open('b');
        await turn();
        assert.equal(node('like-count').textContent, '—');
    }
    statsResponse = response = { error: Error('unauthorized') };
    assert.equal((await db.getSkillStats('acme/b')).comments_count, 0);
    await open('b');
    await turn();
    assert.equal(node('like-count').textContent, '—');
    assert.equal(node('comment-count-display').textContent, 'Comments');
    assert.match(node('comments-list').innerHTML, /Could not load comments/);
    await post('accepted');
    assert.equal(node('comment-count-display').textContent, 'Comment posted');
    assert.match(node('comments-list').innerHTML, /Comment posted.*refresh/);
    assert.equal(node('comment-content').value, '');
    response = { data: await getComments('visible') };
    await post('again');
    assert.equal(node('comment-count-display').textContent, '1 comment shown');
    assert.match(node('comments-list').innerHTML, /visible/);
    response = { data: [null] };
    await post('accepted');
    assert.match(node('comments-list').innerHTML, /Comment posted.*refresh/);
    assert.deepEqual(alerts, []);

    // A real empty result is different, and a rejected write keeps the draft.
    statsResponse = { data: { comments_count: 0 } };
    response = { data: [] };
    await open('b');
    await turn();
    assert.equal(node('comment-count-display').textContent, '0 comments');
    assert.match(node('comments-list').innerHTML, /No comments yet/);
    db.addComment = async () => ({ success: false });
    await post('keep this draft');
    assert.equal(node('comment-content').value, 'keep this draft');
    assert.equal(node('comment-count-display').textContent, '0 comments');
    assert.doesNotMatch(node('comments-list').innerHTML, /Comment posted/);
    assert.deepEqual(alerts, ['Failed to post comment. Please try again.']);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
