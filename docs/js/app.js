/**
 * Claude Skills Registry - Search Application
 * Fast client-side search for Claude Code skills
 * v2.0 - Added Leaderboard, Stats, Favorites, Random Discovery
 */

const CONFIG = {
    INDEX_URL: 'search-index-lite.json',
    LEGACY_INDEX_URL: 'search-index.json',
    TAXONOMY_URL: 'category-taxonomy.json',
    FEATURED_URL: 'featured.json',
    CATEGORIES_URL: 'categories/index.json',
    STATS_URL: 'stats.json',
    PLUGINS_URL: 'plugins.json',
    PAGE_SIZE: 20,
    LEADERBOARD_SIZE: 50,
    DEBOUNCE_MS: 300,
    FUSE_OPTIONS: {
        keys: [
            { name: 'n', weight: 0.4 },  // name
            { name: 'd', weight: 0.3 },  // description
            { name: 'g', weight: 0.2 },  // tags
            { name: 'c', weight: 0.1 }   // category
        ],
        threshold: 0.4,
        includeScore: true,
        ignoreLocation: true,
        minMatchCharLength: 2
    }
};

const CATEGORY_NAMES = {};
const CATEGORY_CODES_REVERSE = {};
const CATEGORY_META_BY_CODE = {};
const CATEGORY_META_BY_SLUG = {};
let DEFAULT_CATEGORY_CODE = 'oth';

const CATEGORY_COLORS = {
    'dev': '#00fff2',
    'ops': '#ff6b6b',
    'sec': '#ffd93d',
    'doc': '#6bcb77',
    'des': '#c56cf0',
    'tst': '#ff9ff3',
    'prd': '#54a0ff',
    'mkt': '#ff9f43',
    'pro': '#5f27cd',
    'dat': '#00d2d3',
    'off': '#f368e0',
    'oth': '#576574'
};

function readFavorites() {
    let raw;
    try {
        raw = localStorage.getItem('skillFavorites');
    } catch {
        // A denied read is different from an empty list. Never replace an
        // inaccessible collection with just this session's changes.
        return null;
    }

    try {
        const saved = JSON.parse(raw || '[]');
        if (Array.isArray(saved)) {
            return [...new Set(saved.filter(id => typeof id === 'string' && id.trim()))];
        }
    } catch {
        // Ignore malformed JSON without writing anything back at startup.
    }
    return [];
}

const initialFavorites = readFavorites();
let state = {
    index: null,
    fullIndex: null,
    fullSearchPromise: null,
    fullSearchError: null,
    fuse: null,
    featured: [],
    plugins: [],
    pluginStatus: 'loading',
    categories: [],
    stats: {},
    results: [],
    displayedCount: 0,
    currentQuery: '',
    startupInput: 'untouched',
    currentCategory: '',
    currentSort: 'relevance',
    currentView: 'featured',
    leaderboardRequestToken: 0,
    currentStarsFilter: '',
    currentSourceFilter: '',
    officialOwners: null,
    currentTagFilters: [],
    categoryCache: {},
    taxonomy: null,
    favorites: initialFavorites ?? [],
    favoritesSessionOnly: initialFavorites === null,
    theme: globalThis.document?.documentElement?.getAttribute?.('data-theme') === 'dark' ? 'dark' : 'light',
    isLoading: true
};

const elements = {
    searchInput: document.getElementById('search-input'),
    metaDescription: document.querySelector('meta[name="description"]'),
    categoryFilter: document.getElementById('category-filter'),
    sortFilter: document.getElementById('sort-filter'),
    totalCount: document.getElementById('total-count'),
    resultCount: document.getElementById('result-count'),
    searchTime: document.getElementById('search-time'),
    searchScope: document.getElementById('search-scope'),
    searchAllBtn: document.getElementById('search-all-btn'),
    statsBar: document.getElementById('stats-bar'),
    loading: document.getElementById('loading'),
    featuredSection: document.getElementById('featured-section'),
    featuredList: document.getElementById('featured-list'),
    leaderboardSection: document.getElementById('leaderboard-section'),
    leaderboardList: document.getElementById('leaderboard-list'),
    leaderboardCategory: document.getElementById('leaderboard-category'),
    leaderboardStatus: document.getElementById('leaderboard-status'),
    statsSection: document.getElementById('stats-section'),
    pluginsSection: document.getElementById('plugins-section'),
    pluginsList: document.getElementById('plugins-list'),
    pluginsEmpty: document.getElementById('plugins-empty'),
    favoritesSection: document.getElementById('favorites-section'),
    favoritesList: document.getElementById('favorites-list'),
    favoritesEmpty: document.getElementById('favorites-empty'),
    searchResults: document.getElementById('search-results'),
    emptyState: document.getElementById('empty-state'),
    loadMore: document.getElementById('load-more'),
    loadMoreBtn: document.getElementById('load-more-btn'),
    lastUpdated: document.getElementById('last-updated'),
    quickTags: document.getElementById('quick-tags'),
    navTabs: document.getElementById('nav-tabs'),
    randomBtn: document.getElementById('random-btn'),
    modal: document.getElementById('skill-modal'),
    modalClose: document.getElementById('modal-close'),
    modalBody: document.getElementById('modal-body'),
    filterToggle: document.getElementById('filter-toggle'),
    advancedFilters: document.getElementById('advanced-filters'),
    starsFilter: document.getElementById('stars-filter'),
    sourceFilter: document.getElementById('source-filter'),
    tagFilter: document.getElementById('tag-filter'),
    activeTags: document.getElementById('active-tags'),
    clearFilters: document.getElementById('clear-filters'),
    themeToggle: document.getElementById('theme-toggle'),
    themeIcon: document.getElementById('theme-icon')
};

async function fetchJson(url) {
    const response = await fetch(url);
    if (!response.ok) {
        throw new Error(`${url} returned ${response.status}`);
    }
    return response.json();
}

function normalizeCategoryCode(category) {
    if (!category) {
        return DEFAULT_CATEGORY_CODE;
    }

    const normalized = String(category).trim().toLowerCase();
    if (!normalized) {
        return DEFAULT_CATEGORY_CODE;
    }
    if (CATEGORY_NAMES[normalized]) {
        return normalized;
    }
    return CATEGORY_CODES_REVERSE[normalized] || normalized;
}

function configureCategoryTaxonomy(payload) {
    Object.keys(CATEGORY_NAMES).forEach(key => delete CATEGORY_NAMES[key]);
    Object.keys(CATEGORY_CODES_REVERSE).forEach(key => delete CATEGORY_CODES_REVERSE[key]);
    Object.keys(CATEGORY_META_BY_CODE).forEach(key => delete CATEGORY_META_BY_CODE[key]);
    Object.keys(CATEGORY_META_BY_SLUG).forEach(key => delete CATEGORY_META_BY_SLUG[key]);

    payload.categories.forEach(category => {
        CATEGORY_NAMES[category.code] = category.display_name;
        CATEGORY_CODES_REVERSE[category.slug] = category.code;
        CATEGORY_META_BY_CODE[category.code] = category;
        CATEGORY_META_BY_SLUG[category.slug] = category;
    });
    DEFAULT_CATEGORY_CODE = payload.default_code;
}

function categoryDisplayName(category) {
    const code = normalizeCategoryCode(category);
    return CATEGORY_NAMES[code] || String(category || CATEGORY_NAMES[DEFAULT_CATEGORY_CODE] || 'Other');
}

function categoryReportingLabel(category) {
    const code = normalizeCategoryCode(category);
    const metadata = CATEGORY_META_BY_CODE[code];
    if (!metadata?.parent) {
        return categoryDisplayName(category);
    }
    const parent = CATEGORY_META_BY_SLUG[metadata.parent];
    return parent
        ? `${parent.display_name} › ${metadata.display_name}`
        : metadata.display_name;
}

function normalizeSkillRecord(skill) {
    if (skill.n) {
        return skill;
    }

    return {
        n: skill.name || 'Unknown skill',
        d: skill.description || '',
        c: normalizeCategoryCode(skill.category),
        g: Array.isArray(skill.tags) ? skill.tags.slice(0, 5) : [],
        r: Number(skill.stars || 0),
        i: skill.install || skill.id || skill.name || '',
        // Legacy display keys can look like a repo but do not establish its owner.
        ...(!skill.install ? { missingInstall: true } : {}),
        b: skill.branch || 'main',
        u: skill.u || '',
        tier: skill.tier,
        canonical_id: skill.canonical_id,
        copies: skill.copies,
        is_canonical: skill.is_canonical
    };
}

async function loadSearchIndex() {
    return normalizeSearchIndex(await fetchJson(CONFIG.INDEX_URL));
}

function formatResultCount(count) {
    const base = `${count.toLocaleString()} results`;
    if (state.index?.isLite) {
        return `${base} in highlighted index`;
    }
    return base;
}

function readNumericStat(key, fallback = 0) {
    const rawValue = state.stats?.[key];
    if (rawValue === null || rawValue === undefined || rawValue === '') {
        return fallback;
    }

    const value = Number(rawValue);
    return Number.isFinite(value) ? value : fallback;
}

function getDisplaySkillCount() {
    return readNumericStat('independent_skill_count', 0);
}

function updatePluginCounts() {
    const count = state.pluginStatus === 'ready'
        ? state.plugins.length
        : readNumericStat('total_plugins', null);
    for (const id of ['hero-stat-plugins', 'stat-plugins']) {
        const node = document.getElementById(id);
        if (node) node.textContent = count === null ? '—' : count.toLocaleString();
    }
}

async function loadPluginCatalog() {
    state.pluginStatus = 'loading';
    if (state.currentView === 'plugins') showPlugins();
    try {
        const { plugins, count } = await fetchJson(CONFIG.PLUGINS_URL);
        // The generator writes an explicit empty array for a healthy empty catalog.
        if (!Array.isArray(plugins) || (count !== undefined && count !== plugins.length) ||
            !plugins.every(plugin =>
                typeof plugin?.name === 'string' && plugin.name.trim() &&
                typeof plugin.repo === 'string' && plugin.repo.trim() &&
                ['skills', 'commands', 'hooks', 'tags'].every(key =>
                    plugin[key] == null || Array.isArray(plugin[key])))) {
            throw new Error('Invalid plugin catalog');
        }
        state.plugins = plugins;
        state.pluginStatus = 'ready';
    } catch {
        state.pluginStatus = 'error';
    }
    updatePluginCounts();
    if (state.currentView === 'plugins') showPlugins();
}

function updateHeroStats() {
    updatePluginCounts();
    const values = {
        'hero-stat-skills': getDisplaySkillCount(),
        'hero-stat-repos': readNumericStat('unique_repo_count', 0),
        'hero-stat-categories': state.categories.length || readNumericStat('categories', 0)
    };
    Object.entries(values).forEach(([id, value]) => {
        const node = document.getElementById(id);
        if (!node) return;
        node.textContent = Number.isFinite(value) && value > 0 ? value.toLocaleString() : '—';
    });
}

function updateRegistryCountDisplay() {
    updateSearchScopeDisplay();
    const dedupedCount = getDisplaySkillCount();
    if (!Number.isFinite(dedupedCount) || dedupedCount <= 0) {
        elements.totalCount.textContent = 'skills';
        elements.totalCount.removeAttribute('title');
        return;
    }

    const formattedDeduped = dedupedCount.toLocaleString();
    const rawArchiveCount = readNumericStat('archive_skill_md_count_raw', 0);
    const includedCount = Number(state.index?.includedCount || 0);

    elements.totalCount.textContent = formattedDeduped;

    const titleParts = [`${formattedDeduped} independent skills; copies count once`];
    if (rawArchiveCount > 0) {
        titleParts.push(`${rawArchiveCount.toLocaleString()} archived SKILL.md files`);
    }
    if (state.index?.isLite && includedCount > 0 && includedCount < dedupedCount) {
        titleParts.push(`${includedCount.toLocaleString()} highlighted skills loaded for first paint`);
    }
    elements.totalCount.title = titleParts.join(' · ');

    document.title = `Claude Skills Registry — Search ${formattedDeduped} Claude Code Skills`;
    if (elements.metaDescription) {
        elements.metaDescription.setAttribute(
            'content',
            `Search and discover ${formattedDeduped} Claude Code skills with source-linked install guides and scan signals.`
        );
    }
}

function updateSearchScopeDisplay() {
    const included = Number(state.index?.includedCount || state.index?.s?.length || 0);
    const total = Number(state.index?.t || included);
    const full = !state.index?.isLite;
    elements.searchScope.textContent = full
        ? `Searching all ${total.toLocaleString()} source entries`
        : `Searching ${included.toLocaleString()} highlighted of ${total.toLocaleString()} source entries`;
    elements.searchAllBtn.textContent = full ? 'All source entries loaded' : `Search all ${total.toLocaleString()}`;
    elements.searchAllBtn.disabled = full;
}

function configureSourceFilter(stats) {
    const owners = stats?.official_source_owners;
    const valid = stats?.schema_version === 1 && Array.isArray(owners) && owners.length > 0 &&
        owners.every(owner => typeof owner === 'string' && !/^local$/i.test(owner) &&
            /^[a-z0-9]+(?:-[a-z0-9]+)*$/i.test(owner));
    state.officialOwners = valid ? new Set(owners.map(owner => owner.toLowerCase())) : null;
    const filter = elements.sourceFilter;
    filter.disabled = !valid;
    const all = filter.options?.[0];
    if (all) all.textContent = valid ? 'All Sources' : 'All Sources (filter unavailable)';
    if (!valid) {
        state.currentSourceFilter = '';
        filter.value = '';
    }
}

async function init() {
    elements.sourceFilter.disabled = true;
    try {
        // The optional catalog must not hold up search when its response stalls.
        void loadPluginCatalog();
        const [rawIndex, taxonomyData, featuredData, categoriesData, statsData] = await Promise.all([
            fetchJson(CONFIG.INDEX_URL),
            fetchJson(CONFIG.TAXONOMY_URL),
            fetch(CONFIG.FEATURED_URL).then(r => r.json()).catch(() => ({ skills: [] })),
            fetch(CONFIG.CATEGORIES_URL).then(r => r.json()).catch(() => ({ categories: [] })),
            fetchJson(CONFIG.STATS_URL).catch(() => ({}))
        ]);

        validateCategoryTaxonomy(taxonomyData);
        configureCategoryTaxonomy(taxonomyData);
        state.index = normalizeSearchIndex(rawIndex);
        state.taxonomy = taxonomyData;
        state.featured = featuredData.skills || [];
        state.categories = categoriesData.categories || [];
        state.stats = statsData || {};
        configureSourceFilter(state.stats);

        state.fuse = new Fuse(state.index.s, CONFIG.FUSE_OPTIONS);

        updateRegistryCountDisplay();
        updateHeroStats();
        elements.lastUpdated.textContent = `Updated: ${state.index.v}`;

        populateCategoryFilter();
        populateLeaderboardCategoryFilter();

        if (state.currentView === 'favorites') {
            showFavorites();
        } else if (state.currentView === 'plugins') {
            showPlugins();
        } else {
            showFeatured();
            // Treat ?q= as a default, not permission to replace a restored value
            // or text the visitor has edited (including an intentional clear).
            const initialQuery = new URLSearchParams(globalThis.location?.search || '').get('q');
            const input = elements.searchInput;
            if (state.startupInput === 'untouched' && initialQuery) {
                if (!input.value) input.value = initialQuery;
                search(input.value);
            } else if (['elapsed', 'submitted'].includes(state.startupInput) && input.value) {
                runInputSearch(input.value, state.startupInput === 'submitted');
            }
        }

        const statsTab = document.getElementById('stats-tab');
        if (statsTab) statsTab.disabled = false;
        elements.loading.classList.add('hidden');
        state.isLoading = false;
        document.querySelectorAll('#quick-tags button[data-query]').forEach(tag => {
            tag.disabled = false;
        });

    } catch (error) {
        console.error('Failed to load index:', error);
        elements.searchScope.textContent = 'Failed to load skills index. Reload the page to try again.';
        elements.loading.innerHTML = `
            <span class="empty-icon" aria-hidden="true"><svg class="ic"><use href="#i-empty"/></svg></span>
            <p>Failed to load skills index</p>
            <p style="font-size: 0.9rem; color: var(--text-muted);">${error.message}</p>
        `;
    }
}

function populateCategoryFilter() {
    state.categories.forEach(cat => {
        const option = document.createElement('option');
        option.value = cat.code;
        option.textContent = `${categoryReportingLabel(cat.code)} (${cat.count.toLocaleString()})`;
        elements.categoryFilter.appendChild(option);
    });
}

function populateLeaderboardCategoryFilter() {
    state.categories.forEach(cat => {
        const option = document.createElement('option');
        option.value = cat.code;
        option.textContent = categoryReportingLabel(cat.code);
        elements.leaderboardCategory.appendChild(option);
    });
}

function findCategoryByCode(code) {
    return state.categories.find(cat => cat.code === code);
}

async function loadCategoryLeaderboardSkills(categoryCode) {
    if (state.categoryCache[categoryCode]) {
        return state.categoryCache[categoryCode];
    }

    const category = findCategoryByCode(categoryCode);
    if (!category) throw new Error(`Unknown leaderboard category: ${categoryCode}`);
    validateCategoryIndexEntry(category, categoryCode);

    const manifest = await fetchJson(category.manifest);
    validateCategoryManifest(manifest, category, categoryCode);
    const parts = manifest.parts;
    const paths = new Set();
    let entryTotal = 0;
    parts.forEach(part => {
        validateCategoryPartEntry(part, paths);
        entryTotal += part.count;
    });
    if (entryTotal !== manifest.count) throw new Error('Category part counts do not match total');
    const firstPart = parts[0];
    if (!firstPart && manifest.count > 0) throw new Error('Category manifest has no first part');
    if (!firstPart) return [];
    const required = Math.min(CONFIG.LEADERBOARD_SIZE, manifest.count);
    if (!firstPart.path.endsWith('/part-000.json') || firstPart.count < required) throw new Error('First ranked part cannot satisfy leaderboard');
    const payload = await fetchJson(firstPart.path);
    validateCategoryPartPayload(payload, firstPart, manifest, categoryCode);
    const skills = payload.skills.map(normalizeSkillRecord);
    state.categoryCache[categoryCode] = skills;
    return skills;
}

async function loadFullSearchIndex() {
    if (!state.index?.isLite) {
        return state.index;
    }
    if (state.fullIndex) {
        return state.fullIndex;
    }
    const pointer = await fetchJson(CONFIG.LEGACY_INDEX_URL);
    validateSearchPointer(pointer);
    const manifest = await fetchJson(pointer.manifest);
    validateSearchManifest(manifest, pointer);
    const shards = manifest.shards;
    const paths = new Set();
    let entryTotal = 0;
    shards.forEach(shard => {
        validateSearchShardEntry(shard, paths);
        entryTotal += shard.count;
    });
    if (entryTotal !== manifest.total_count) throw new Error('Search shard counts do not match total');
    const payloads = await Promise.all(shards.map(shard => fetchJson(shard.path)));
    payloads.forEach((payload, index) => {
        validateSearchShardPayload(payload, shards[index], index, manifest);
    });
    const skills = payloads.flatMap(payload => payload.s);
    if (skills.some(skill => typeof skill.i !== 'string' || !skill.i ||
        typeof skill.b !== 'string' || !skill.b)) throw new Error('Search record stable key is missing');
    const stableKeys = skills.map(skill => `${skill.i}|${skill.b}`);
    if (new Set(stableKeys).size !== skills.length) {
        throw new Error('Search shards contain missing or duplicate stable records');
    }
    state.fullIndex = normalizeSearchIndex({ v: manifest.v, t: manifest.total_count, s: skills });
    return state.fullIndex;
}

async function getFilterBaseSkills() {
    return state.index.s;
}

async function activateFullSearch() {
    if (state.fullSearchPromise) return state.fullSearchPromise;
    state.fullSearchError = null;
    elements.searchAllBtn.disabled = true;
    elements.searchAllBtn.textContent = 'Loading all shards…';
    elements.searchScope.textContent = 'Loading the complete offline search index…';
    state.fullSearchPromise = (async () => {
        try {
            state.index = await loadFullSearchIndex();
            state.fuse = new Fuse(state.index.s, CONFIG.FUSE_OPTIONS);
            updateSearchScopeDisplay();
            // Refresh index-derived repository counts and labels if Stats is still open.
            if (state.currentView === 'stats') showStats();
            // Use the current query: it may have changed or been cleared while loading.
            if (state.currentView === 'search') {
                if (state.currentQuery) search(state.currentQuery);
                else if (hasActiveFilters()) await searchWithFiltersOnly();
            } else if (state.currentView === 'favorites') {
                showFavorites();
            }
            return true;
        } catch (error) {
            state.fullSearchError = error;
            elements.searchScope.textContent = `Full search failed: ${error.message}`;
            elements.searchAllBtn.textContent = 'Retry Search all';
            elements.searchAllBtn.disabled = false;
            if (state.currentQuery && state.results.length === 0) {
                elements.emptyState.classList.remove('hidden');
            }
            return false;
        } finally {
            state.fullSearchPromise = null;
        }
    })();
    return state.fullSearchPromise;
}

async function waitForSearchCompletion() {
    const completed = await state.fullSearchPromise;
    return completed !== false && !state.fullSearchError && state.currentView === 'search';
}

function setCurrentView(view) {
    state.currentView = view;
    document.querySelectorAll('.featured-static').forEach(node => {
        node.hidden = view === 'search';
    });
}

function switchView(view) {
    setCurrentView(view);

    document.querySelectorAll('.nav-tab').forEach(tab => {
        tab.classList.toggle('active', tab.dataset.view === view);
    });

    elements.featuredSection.classList.add('hidden');
    elements.leaderboardSection.classList.add('hidden');
    elements.statsSection.classList.add('hidden');
    elements.pluginsSection.classList.add('hidden');
    elements.favoritesSection.classList.add('hidden');
    elements.searchResults.classList.add('hidden');
    elements.emptyState.classList.add('hidden');
    elements.loadMore.classList.add('hidden');
    // Featured shares the search status bar, including on direct tab clicks.
    if (view === 'featured') {
        elements.resultCount.textContent = '';
        elements.searchTime.textContent = '';
    }
    elements.statsBar.classList.toggle('hidden', view !== 'featured');

    switch (view) {
        case 'featured':
            showFeatured();
            break;
        case 'leaderboard':
            showLeaderboard();
            break;
        case 'stats':
            showStats();
            break;
        case 'plugins':
            showPlugins();
            break;
        case 'favorites':
            showFavorites();
            break;
    }
}

function uniqueSkillResults(results) {
    const seen = new Set();
    return results.filter(({ item }) => {
        const key = item.canonical_id || `${item.i}|${item.b || 'main'}`;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

function search(query) {
    const startTime = performance.now();
    if (state.fullSearchError) {
        state.fullSearchError = null;
        updateSearchScopeDisplay();
    }

    state.currentQuery = query.trim().toLowerCase();
    state.displayedCount = 0;

    if (!state.currentQuery) {
        if (hasActiveFilters()) {
            runFilterSearch();
            return;
        }
        state.results = [];
        switchView('featured');
        return;
    }

    setCurrentView('search');
    elements.featuredSection.classList.add('hidden');
    elements.leaderboardSection.classList.add('hidden');
    elements.statsSection.classList.add('hidden');
    elements.pluginsSection.classList.add('hidden');
    elements.favoritesSection.classList.add('hidden');
    elements.searchResults.classList.remove('hidden');
    elements.statsBar.classList.remove('hidden');

    document.querySelectorAll('.nav-tab').forEach(tab => tab.classList.remove('active'));

    const matches = state.fuse.search(state.currentQuery);
    let results = applyAllFilters(matches);

    if (state.currentSort === 'stars') {
        results.sort((a, b) => (b.item.r || 0) - (a.item.r || 0));
    } else if (state.currentSort === 'name') {
        results.sort((a, b) => a.item.n.localeCompare(b.item.n));
    }

    // Keep the first matching source after relevance/explicit sorting. A
    // group's representative may not match the user's query or filters.
    results = uniqueSkillResults(results);
    state.results = results;

    const endTime = performance.now();
    const searchTimeMs = (endTime - startTime).toFixed(1);

    elements.resultCount.textContent = formatResultCount(results.length);
    elements.searchTime.textContent = `${searchTimeMs}ms`;

    if (results.length === 0) {
        elements.searchResults.classList.add('hidden');
        elements.loadMore.classList.add('hidden');
        // A source filter hiding highlighted hits is not a reason to download every
        // shard. Enter and Search all still explicitly expand to all matching copies.
        const sourceFilteredHits = state.index.isLite && state.currentSourceFilter === 'community' &&
            matches.length > 0 && applyAllFilters(matches, false).length > 0;
        if (!sourceFilteredHits && state.index.isLite &&
            state.currentQuery.length >= CONFIG.FUSE_OPTIONS.minMatchCharLength) {
            elements.emptyState.classList.add('hidden');
            void activateFullSearch();
        } else {
            elements.emptyState.classList.remove('hidden');
        }
    } else {
        elements.emptyState.classList.add('hidden');
        displayResults();
    }
}

// Replay the latest input after startup, preserving Enter's full-search intent.
function runInputSearch(value, submitted = false) {
    if (!state.fuse) {
        state.startupInput = submitted ? 'submitted' : 'elapsed';
        return;
    }
    search(value);
    if (submitted && state.index.isLite && state.currentQuery.length >= CONFIG.FUSE_OPTIONS.minMatchCharLength) {
        void activateFullSearch();
    }
}

let searchComposition = null;
const searchAfterTyping = debounce(e => {
    if (!searchComposition) runInputSearch(e.target.value);
}, CONFIG.DEBOUNCE_MS);

// The timer reads the live field, so suspend even a previously queued
// search until the IME has committed (or cancelled) its candidate.
elements.searchInput.addEventListener('compositionstart', (e) => {
    const pending = searchAfterTyping.cancel?.();
    searchComposition = {
        initial: e.target.value,
        pending: pending || (!state.fuse && ['elapsed', 'submitted'].includes(state.startupInput))
    };
    if (!state.fuse) state.startupInput = 'debouncing';
});

elements.searchInput.addEventListener('compositionend', (e) => {
    const held = searchComposition;
    searchComposition = null;
    if (held && (held.pending || e.target.value !== held.initial)) searchAfterTyping(e);
});

elements.searchInput.addEventListener('input', (e) => {
    if (!state.fuse) state.startupInput = 'debouncing';
    if (searchComposition || e.isComposing) {
        searchAfterTyping.cancel?.();
        return;
    }
    searchAfterTyping(e);
});

elements.searchInput.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || searchComposition || e.isComposing || e.keyCode === 229) return;
    searchAfterTyping.cancel?.();
    runInputSearch(e.target.value, true);
});

elements.categoryFilter.addEventListener('change', (e) => {
    state.currentCategory = e.target.value;
    runFilterSearch();
});

elements.sortFilter.addEventListener('change', (e) => {
    state.currentSort = e.target.value;
    runFilterSearch();
});

elements.loadMoreBtn.addEventListener('click', displayResults);
elements.searchAllBtn.addEventListener('click', () => {
    // Use any text still waiting on the debounce timer. A miss and this
    // explicit action share the same in-flight full-index request.
    if (searchAfterTyping.cancel?.()) search(elements.searchInput.value);
    return activateFullSearch();
});

elements.navTabs.addEventListener('click', (e) => {
    const tab = e.target.closest('.nav-tab');
    if (tab) {
        searchAfterTyping.cancel?.();
        searchComposition = null;
        const view = tab.dataset.view;
        switchView(view);
        elements.searchInput.value = '';
        state.currentQuery = '';
    }
});

elements.pluginsList.addEventListener('click', event => {
    if (state.pluginStatus === 'error' && event.target.closest('[data-retry-plugins]')) {
        return loadPluginCatalog();
    }
});

elements.leaderboardCategory.addEventListener('change', (e) => {
    showLeaderboard(e.target.value);
});

elements.randomBtn.addEventListener('click', showRandomSkill);

elements.quickTags.addEventListener('click', (e) => {
    if (e.target.classList.contains('tag')) {
        searchAfterTyping.cancel?.();
        searchComposition = null;
        const query = e.target.dataset.query;
        elements.searchInput.value = query;
        search(query);
    }
});

elements.modalClose.addEventListener('click', () => {
    elements.modal.classList.add('hidden');
});

elements.modal.querySelector('.modal-backdrop').addEventListener('click', () => {
    elements.modal.classList.add('hidden');
});

document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'Escape') {
        elements.modal.classList.add('hidden');
        return;
    }

    if (e.key !== '/' && e.key !== 'r') return;
    if (!elements.modal.classList.contains('hidden')) return;
    const target = e.target || document.activeElement;
    if (target?.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target?.tagName)) return;

    if (e.key === '/') {
        e.preventDefault();
        elements.searchInput.focus();
    } else {
        showRandomSkill();
    }
});

elements.filterToggle.addEventListener('click', () => {
    elements.advancedFilters.classList.toggle('hidden');
    elements.filterToggle.classList.toggle('active');
});

elements.starsFilter.addEventListener('change', (e) => {
    state.currentStarsFilter = e.target.value;
    runFilterSearch();
});

elements.sourceFilter.addEventListener('change', (e) => {
    state.currentSourceFilter = e.target.value;
    runFilterSearch();
});

elements.tagFilter.addEventListener('keydown', (e) => {
    // Enter may confirm an IME candidate. Some keydowns report only 229
    // after compositionend, when isComposing is already false.
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Enter' && e.target.value.trim()) {
        e.preventDefault();
        const tag = e.target.value.trim().toLowerCase();
        if (!state.currentTagFilters.includes(tag)) {
            state.currentTagFilters.push(tag);
            renderActiveTags();
            runFilterSearch();
        }
        e.target.value = '';
    }
});

function renderActiveTags() {
    elements.activeTags.innerHTML = state.currentTagFilters.map(tag => {
        const safe = escapeHtml(tag);
        return `<span class="active-tag">#${safe}<button class="remove-tag-btn" data-tag="${safe}">&times;</button></span>`;
    }).join('');
}

elements.activeTags.addEventListener('click', (e) => {
    const btn = e.target.closest('.remove-tag-btn');
    if (btn) {
        const tag = btn.dataset.tag;
        state.currentTagFilters = state.currentTagFilters.filter(t => t !== tag);
        renderActiveTags();
        runFilterSearch();
    }
});

elements.clearFilters.addEventListener('click', () => {
    state.currentStarsFilter = '';
    state.currentSourceFilter = '';
    state.currentTagFilters = [];
    state.currentCategory = '';
    elements.starsFilter.value = '';
    elements.sourceFilter.value = '';
    elements.categoryFilter.value = '';
    elements.tagFilter.value = '';
    renderActiveTags();
    runFilterSearch();
});

function runFilterSearch() {
    applyFiltersAndSearch().catch(() => {
        elements.resultCount.textContent = 'Failed to load filtered results';
    });
}

async function applyFiltersAndSearch() {
    if (state.currentQuery) {
        search(state.currentQuery);
    } else if (hasActiveFilters()) {
        await searchWithFiltersOnly();
    } else if (state.currentView === 'search') {
        search('');
    }
}

function hasActiveFilters() {
    return state.currentStarsFilter || state.currentSourceFilter ||
           state.currentTagFilters.length > 0 || state.currentCategory;
}

async function searchWithFiltersOnly() {
    const startTime = performance.now();
    setCurrentView('search');
    state.displayedCount = 0;

    const baseSkills = await getFilterBaseSkills();
    // The last filter may have been removed, or a later search or tab selected.
    if (state.currentView !== 'search' || state.currentQuery) return;
    let results = baseSkills.map(item => ({ item, score: 0 }));

    results = applyAllFilters(results);

    if (state.currentSort === 'stars') {
        results.sort((a, b) => (b.item.r || 0) - (a.item.r || 0));
    } else if (state.currentSort === 'name') {
        results.sort((a, b) => a.item.n.localeCompare(b.item.n));
    }

    results = uniqueSkillResults(results);
    state.results = results;

    const endTime = performance.now();
    const searchTimeMs = (endTime - startTime).toFixed(1);

    elements.featuredSection.classList.add('hidden');
    elements.leaderboardSection.classList.add('hidden');
    elements.statsSection.classList.add('hidden');
    elements.pluginsSection.classList.add('hidden');
    elements.favoritesSection.classList.add('hidden');
    elements.searchResults.classList.remove('hidden');
    elements.statsBar.classList.remove('hidden');

    document.querySelectorAll('.nav-tab').forEach(tab => tab.classList.remove('active'));

    elements.resultCount.textContent = formatResultCount(results.length);
    elements.searchTime.textContent = `${searchTimeMs}ms`;

    if (results.length === 0) {
        elements.searchResults.classList.add('hidden');
        elements.emptyState.classList.remove('hidden');
        elements.loadMore.classList.add('hidden');
    } else {
        elements.emptyState.classList.add('hidden');
        displayResults();
    }
}

function applyAllFilters(results, includeSource = true) {
    if (state.currentCategory) {
        results = results.filter(r => r.item.c === state.currentCategory);
    }

    if (state.currentStarsFilter) {
        const minStars = parseStarsFilter(state.currentStarsFilter);
        if (minStars === 0) {
            results = results.filter(r => !r.item.r || r.item.r === 0);
        } else if (minStars > 0) {
            results = results.filter(r => (r.item.r || 0) >= minStars);
        }
    }

    if (includeSource && state.currentSourceFilter === 'community' && state.officialOwners) {
        results = results.filter(r => skillSourceKind(r.item, state.officialOwners) === 'community');
    }

    if (state.currentTagFilters.length > 0) {
        results = results.filter(r => {
            const tags = (r.item.g || []).map(t => t.toLowerCase());
            return state.currentTagFilters.some(tf =>
                tags.some(t => t.includes(tf))
            );
        });
    }

    return results;
}

function parseStarsFilter(value) {
    if (value === '0') return 0;
    if (value === '10+') return 10;
    if (value === '100+') return 100;
    if (value === '500+') return 500;
    if (value === '1000+') return 1000;
    return -1;
}

function initTheme() {
    document.documentElement.setAttribute('data-theme', state.theme);
    elements.themeToggle.setAttribute('aria-label', state.theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme');
}

elements.themeToggle.addEventListener('click', () => {
    state.theme = state.theme === 'dark' ? 'light' : 'dark';
    localStorage.setItem('theme', state.theme);
    initTheme();
});

initTheme();

init();
