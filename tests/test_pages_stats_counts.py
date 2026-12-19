import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STALE_DISPLAY_COUNT = "67" + ",000"
STALE_PLAIN_COUNT = "67" + "000"


def test_pages_shell_does_not_hardcode_stale_skill_count():
    pages_files = [
        ROOT / "docs" / "index.html",
        ROOT / "docs" / "js" / "app.js",
    ]

    for path in pages_files:
        text = path.read_text(encoding="utf-8")
        assert STALE_DISPLAY_COUNT not in text
        assert STALE_PLAIN_COUNT not in text


def test_homepage_uses_neutral_count_fallback_until_stats_loads():
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")

    assert "Search <span id=\"total-count\">skills</span> for Claude Code" in html
    assert "Search and discover Claude Code skills" in html


def test_pages_app_renders_visible_count_from_stats_json():
    app_js = (ROOT / "docs" / "js" / "app.js").read_text(encoding="utf-8")

    assert "independent_skill_count" in app_js
    assert "archive_skill_md_count_raw" in app_js
    assert "updateRegistryCountDisplay" in app_js
    assert "document.title" in app_js
    assert "metaDescription" in app_js


def test_independent_totals_source_percentages_and_copy_detail_behavior():
    result = subprocess.run(["node", "-e", r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const app = fs.readFileSync('docs/js/app.js', 'utf8');
const render = fs.readFileSync('docs/js/app-render.js', 'utf8');
const containers = { 'category-chart': {}, 'skill-source-copies': {} };
const context = {
    state: { stats: { independent_skill_count: 2, registry_skill_count_dedup: 30 },
             index: { t: 30, s: [], isLite: false },
             categories: [{ code: 'dev', count: 20 }, { code: 'dat', count: 10 }] },
    elements: { totalCount: {}, searchScope: {}, searchAllBtn: {} },
    document: { getElementById: id => containers[id], addEventListener: () => {} },
    CATEGORY_COLORS: {}, categoryReportingLabel: code => code, normalizeCategoryCode: code => code,
    console: { error: () => {} },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('docs/js/skill-source.js', 'utf8'), context);
vm.runInContext(render, context);
vm.runInContext(app.slice(app.indexOf('function normalizeSkillRecord('),
                          app.indexOf('async function loadSearchIndex(')), context);
vm.runInContext(app.slice(app.indexOf('function readNumericStat('),
                          app.indexOf('async function init(')), context);
assert.strictEqual(context.getDisplaySkillCount(), 2);
assert.strictEqual(context.getTotalSkillCount(), 2);
context.updateRegistryCountDisplay();
assert.strictEqual(context.elements.totalCount.textContent, '2');
assert(context.elements.totalCount.title.includes('independent skills'));
assert(context.elements.searchScope.textContent.includes('30 source entries'));
context.renderCategoryChart();
assert(containers['category-chart'].innerHTML.includes('66.7%'));
assert(containers['category-chart'].innerHTML.includes('33.3%'));
context.state.stats = {};
assert.strictEqual(context.getDisplaySkillCount(), 0);
assert.strictEqual(context.getTotalSkillCount(), null);
const normalized = context.normalizeSkillRecord({
    name: 'review', install: 'acme/repo-11/review', branch: 'feature/next',
    canonical_id: 'abc', copies: 12, is_canonical: false
});
assert.strictEqual(normalized.canonical_id, 'abc');
assert.strictEqual(normalized.copies, 12);
assert.strictEqual(normalized.is_canonical, false);

(async () => {
    let fetched = [];
    context.fetchJson = async url => {
        fetched.push(url);
        return { skills: [{ id: 'abc', copies: 12, source_copies: Array.from({ length: 12 }, (_, i) => ({
            install: `acme/repo-${i}/review`, branch: 'feature/next'
        })).concat([{ install: 'acme/repo/<img>', branch: '<script>' }]) }] };
    };
    await context.loadSkillSourceCopies(normalized);
    assert.deepStrictEqual(fetched, ['skill-detail-shards/a.json']);
    const content = containers['skill-source-copies'].innerHTML;
    assert(content.includes('Found in 12 repositories'));
    assert(content.includes('acme/repo-11/review'));
    assert(content.includes('feature%2Fnext'));
    assert(!content.includes('<img>'));
    assert(!content.includes('<script>'));

    // A representative ID hashes the install and branch, not the group membership.
    // A newer shard may retain that ID while replacing the selected copy.
    const selected = { i: 'acme/fork/review', b: 'release/v2', canonical_id: 'abc', copies: 2 };
    const primary = { install: 'acme/source/review', branch: 'main' };
    const usePeer = peer => {
        context.fetchJson = async url => {
            fetched.push(url);
            return { skills: [{ id: 'abc', copies: 2, source_copies: [primary, peer] }] };
        };
    };
    for (const peer of [
        { install: selected.i, branch: 'main' },
        { install: 'acme/fork/other', branch: selected.b },
        { install: 'acme/replacement/review', branch: selected.b }
    ]) {
        usePeer(peer);
        await context.loadSkillSourceCopies(selected);
        const mismatch = containers['skill-source-copies'].innerHTML;
        assert(!mismatch.includes('<a '), 'do not attribute another path or branch to this skill');
        assert(!mismatch.includes('Found in'));
        assert(mismatch.includes('Reload'));
    }
    usePeer({ install: selected.i });
    await context.loadSkillSourceCopies({ ...selected, b: 'main' });
    assert(containers['skill-source-copies'].innerHTML.includes('Reload'), 'missing branch cannot confirm membership');
    assert.deepStrictEqual(fetched, Array(5).fill('skill-detail-shards/a.json'), 'no fallback requests');
    usePeer({ install: selected.i, branch: selected.b });
    await context.loadSkillSourceCopies(selected);
    const refreshed = containers['skill-source-copies'].innerHTML;
    assert(refreshed.includes('Found in 2 repositories'));
    assert(refreshed.includes('https://github.com/acme/fork/blob/release%2Fv2/review/SKILL.md'));
    assert(refreshed.includes('https://github.com/acme/source/blob/main/review/SKILL.md'));

    context.fetchJson = async () => { throw Error('offline'); };
    await context.loadSkillSourceCopies(normalized);
    assert(containers['skill-source-copies'].innerHTML.includes('could not be loaded'));
    context.fetchJson = async () => ({ skills: [] });
    await context.loadSkillSourceCopies(normalized);
    assert(containers['skill-source-copies'].innerHTML.includes('could not be loaded'));
    context.fetchJson = async () => {
        containers['skill-source-copies'] = { innerHTML: 'new selection' };
        return { skills: [{ id: 'abc', copies: 1, source_copies: [] }] };
    };
    await context.loadSkillSourceCopies(normalized);
    assert.strictEqual(containers['skill-source-copies'].innerHTML, 'new selection');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_copy_modal_selects_the_clicked_source_branch():
    result = subprocess.run(["node", "-e", r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const main = { n: 'main skill', d: 'main body', c: 'dev', i: 'acme/repo/review', b: 'main', r: 10, canonical_id: 'main-group' };
const master = { ...main, n: 'master skill', d: 'different body', b: 'master', canonical_id: 'master-group' };
const context = {
    state: { index: { s: [main] }, results: [{ item: master }], favorites: [] },
    document: { addEventListener: () => {}, createElement: () => ({ dataset: {} }) },
    elements: { modalBody: {}, modal: { classList: { remove: () => {} } } },
    categoryDisplayName: code => code,
    findSimilarSkills: () => [],
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('docs/js/skill-source.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('docs/js/app-render.js', 'utf8'), context);
let opened;
context.loadSkillSourceCopies = skill => { opened = skill; };
context.loadCommunityData = () => {};
(async () => {
    assert(context.createSkillCard(master).includes('data-branch="master"'));
    assert(context.createLeaderboardCard(master, 1).includes('data-branch="master"'));
    assert(context.createSkillCard({ name: 'master', install: master.i, branch: 'master', stars: 10 }, true).includes('data-branch="master"'));
    await context.showSkillDetail({ dataset: { install: master.i, branch: 'master' } });
    assert.strictEqual(opened.canonical_id, 'master-group');
    assert(context.elements.modalBody.innerHTML.includes('master skill'));
    assert(context.elements.modalBody.innerHTML.includes('/blob/master/'));
    context.state.index.s = [main, master];
    context.state.results = [];
    await context.showSkillDetail({ dataset: { install: master.i, branch: 'master' } });
    assert.strictEqual(opened.canonical_id, 'master-group');
    context.findSimilarSkills = () => [master];
    await context.showSkillDetail({ dataset: { install: main.i, branch: 'main' } });
    assert(context.elements.modalBody.innerHTML.includes('class="similar-card" data-install="acme/repo/review" data-branch="master"'));
    assert.strictEqual(opened.canonical_id, 'main-group');
    vm.runInContext('Math.random = () => 0.99', context);
    context.showRandomSkill();
    assert.strictEqual(opened.canonical_id, 'master-group');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_stats_label_only_highlight_fallbacks_and_refresh_after_search_all():
    result = subprocess.run(["node", "-e", r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const html = fs.readFileSync('docs/index.html', 'utf8');
const nodes = new Map();
function element() {
    return {
        value: '', listeners: {}, classList: { add() {}, remove() {}, toggle() {} },
        addEventListener(key, listener) { this.listeners[key] = listener; },
        setAttribute() {}, removeAttribute() {}, querySelector: element
    };
}
function node(id) {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
}
const context = {
    document: { getElementById: node, querySelector: element, querySelectorAll: () => [],
        addEventListener() {}, documentElement: element() },
    localStorage: { getItem: () => null }, Fuse: function () {}, URLSearchParams
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('docs/js/app-render.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('docs/js/artifact-api.js', 'utf8'), context);
const app = fs.readFileSync('docs/js/app.js', 'utf8');
vm.runInContext(app.replace(/\ninit\(\);\s*$/, ''), context);
const state = vm.runInContext('state', context);
const open = view => node('nav-tabs').listeners.click({target: {closest: () => ({dataset: {view}})}});
const highlights = [{ n: 'x', i: 'team/a/x' }, { n: 'y', i: 'team/a/y' }];
const full = { isLite: false, t: 5, s: highlights.concat(['x', 'y', 'z'].map(n => ({ i: 'team/b/' + n }))) };
const ranking = [{ repo: 'team/snapshot', count: 17 }];
function check(count, countLabel, chartLabel, first) {
    assert.strictEqual(node('stat-repos').textContent, count);
    assert.strictEqual(node('stat-repos-label').textContent, countLabel);
    assert.strictEqual(node('repos-chart-title').textContent, chartLabel);
    assert.strictEqual(node('repos-chart').innerHTML.match(/title="([^"]+)"/)[1], first);
}
(async () => {
    const payloads = {
        'search-index-lite.json': { schema_version: 1, version: 'lite', updated_at: 'today',
            total_count: 5, included_count: 2, raw_count: 5, limit: 2, dedupe_key: 'install|branch', skills: highlights },
        'category-taxonomy.json': { schema_version: 1, taxonomy_schema_version: 2, updated_at: 'today',
            default_category: 'other', default_code: 'oth', category_count: 1,
            categories: [{ slug: 'other', code: 'oth', parent: '', display_name: 'Other' }] }
    };
    context.fetch = async url => {
        if (url === 'stats.json') throw Error('offline');
        return { ok: true, json: async () => payloads[url] || {} };
    };
    node('stats-tab').disabled = true;
    await context.init();
    open('stats');
    check('1', 'Repositories in highlights', 'Top repositories in highlights', 'team/a');
    assert(html.includes('id="stat-repos-label"') && html.includes('id="repos-chart-title"'));
    assert(/<button[^>]*id="stats-tab"[^>]*disabled/.test(html));
    assert.strictEqual(node('stats-tab').disabled, false);

    // Invalid scalar totals must behave like absent values, not displace
    // highlight-only fallbacks or become page metadata.
    for (const raw of [true, false, [7], [], -1, 0.5, ' ', '0x10', '1e3', Number.MAX_SAFE_INTEGER + 1]) {
        state.stats = { unique_repo_count: raw, independent_skill_count: raw, total_plugins: raw };
        context.updateRegistryCountDisplay();
        context.updateHeroStats();
        open('stats');
        check('1', 'Repositories in highlights', 'Top repositories in highlights', 'team/a');
        assert.strictEqual(node('stat-total').textContent, '—');
        assert.strictEqual(node('total-count').textContent, 'skills');
        assert.strictEqual(node('hero-stat-plugins').textContent, '—');
    }
    state.stats = { independent_skill_count: ' 13 ', unique_repo_count: '0', total_plugins: 0 };
    context.updateRegistryCountDisplay();
    context.updateHeroStats();
    open('stats');
    assert.strictEqual(node('stat-total').textContent, '13');
    assert.strictEqual(node('total-count').textContent, '13');
    assert.strictEqual(node('hero-stat-plugins').textContent, '0');
    check('0', 'Repositories', 'Top repositories in highlights', 'team/a');

    state.stats = { unique_repo_count: 0 };
    open('stats');
    check('0', 'Repositories', 'Top repositories in highlights', 'team/a');
    state.stats = { top_repositories: ranking };
    open('stats');
    check('1', 'Repositories in highlights', 'Top repositories', 'team/snapshot');
    state.stats = { unique_repo_count: 7, top_repositories: ranking };
    const count = context.countUniqueRepos;
    context.countUniqueRepos = () => assert.fail('unnecessary repository scan');
    open('stats');
    check('7', 'Repositories', 'Top repositories', 'team/snapshot');
    context.countUniqueRepos = count;

    // A partial ranking must not break the Stats tab or mask the loaded fallback.
    state.stats = { top_repositories: [null, { repo: 'bad/row', count: 0 }] };
    open('stats');
    check('1', 'Repositories in highlights', 'Top repositories in highlights', 'team/a');
    state.stats = { unique_repo_count: 7, top_repositories: [
        null, { repo: '   ', count: 12 }, { repo: 'bad/count', count: true }, ...ranking
    ] };
    open('stats');
    check('7', 'Repositories', 'Top repositories', 'team/snapshot');

    state.stats = {};
    state.index.t = highlights.length;
    open('stats');
    check('1', 'Repositories', 'Top repositories', 'team/a');
    state.index.t = full.t;
    open('stats');
    let finish;
    context.loadFullSearchIndex = () => new Promise(resolve => { finish = resolve; });
    const pending = node('search-all-btn').listeners.click();
    check('1', 'Repositories in highlights', 'Top repositories in highlights', 'team/a');
    // A missing row is not a failure to download the full search index.
    state.stats = { top_repositories: [null] };
    finish(full);
    assert.strictEqual(await pending, true);
    check('2', 'Repositories', 'Top repositories', 'team/b');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
