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
    searchBatches: [],
    pendingSearch: null,
    searchRevision: 0,
    featured: [],
    featuredIncomplete: false,
    featuredPending: true,
    plugins: [],
    pluginStatus: 'loading',
    categories: [],
    categoryIndexAvailable: false,
    stats: null,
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
    leaderboardRetry: document.getElementById('leaderboard-retry-btn'),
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
    // These fields count records. Keep decimal strings and real zeroes, but
    // don't let coercion turn booleans or arrays into reported totals.
    if (typeof rawValue !== 'number' &&
        !(typeof rawValue === 'string' && /^[0-9]+$/.test(rawValue.trim()))) {
        return fallback;
    }

    const value = Number(rawValue);
    return Number.isSafeInteger(value) && value >= 0 ? value : fallback;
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
        'hero-stat-skills': readNumericStat('independent_skill_count', null),
        'hero-stat-repos': readNumericStat('unique_repo_count', null),
        'hero-stat-categories': state.categories.length || readNumericStat('categories', state.categoryIndexAvailable ? 0 : null)
    };
    Object.entries(values).forEach(([id, value]) => {
        const node = document.getElementById(id);
        if (!node) return;
        node.textContent = value === null ? '—' : value.toLocaleString();
    });
}

function updateRegistryCountDisplay({ refreshScope = true } = {}) {
    if (refreshScope) updateSearchScopeDisplay();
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

function setEmptySearchMessage(heading, advice) {
    // A cached page may still have the older static empty state.
    const title = document.getElementById('empty-search-heading');
    const hint = document.getElementById('empty-search-advice');
    if (title) title.textContent = heading;
    if (hint) hint.textContent = advice;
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
    if (full) {
        setEmptySearchMessage('No skills found', 'Try different keywords or clear a filter.');
    } else {
        setEmptySearchMessage('No matches in highlights',
            'Try different keywords, clear a filter, or use Search all to check the full catalog.');
    }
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

// Featured is optional, but its records are also reused in Favorites and the
// leaderboard. Keep usable rows in order without invalidating the search index.
function setFeaturedSkills(payload) {
    const rows = payload?.skills;
    state.featured = Array.isArray(rows) ? rows.filter(skill =>
        typeof skill?.name === 'string' && skill.name.trim() &&
        typeof skill.install === 'string' && skill.install.trim() &&
        (skill.branch == null || typeof skill.branch === 'string') &&
        (skill.tags == null || Array.isArray(skill.tags))) : [];
    state.featuredIncomplete = !Array.isArray(rows) || state.featured.length !== rows.length ||
        (payload.count !== undefined && payload.count !== rows.length);
}

function applyCategoryIndex(categoriesData) {
    // Navigation is optional. Reject partial breakdowns without blocking search.
    const categories = categoriesData?.categories;
    const usable = Array.isArray(categories) && categories.every(category =>
        typeof category?.code === 'string' && category.code.trim() &&
        Number.isSafeInteger(category.count) && category.count >= 0) &&
        new Set(categories.map(category => category.code)).size === categories.length;
    state.categories = usable ? categories : [];
    state.categoryIndexAvailable = usable;
    for (const select of [elements.categoryFilter, elements.leaderboardCategory]) {
        select.disabled = !usable;
        if (!usable && select.options?.[0]) select.options[0].textContent = 'All Categories (filter unavailable)';
    }
    populateCategoryFilter();
    populateLeaderboardCategoryFilter();
    updateHeroStats();
    if (state.currentView === 'stats') showStats();
}

async function loadFeaturedCatalog() {
    const data = await fetchJson(CONFIG.FEATURED_URL).catch(() => null);
    setFeaturedSkills(data);
    state.featuredPending = false;
    if (state.currentView === 'featured') {
        // Keep the initial shell until startup, but refresh an explicitly opened tab.
        if (state.index || state.startupInput === 'navigated') showFeatured();
    } else if (state.currentView === 'leaderboard' && !elements.leaderboardCategory.value) {
        void showLeaderboard();
    } else if (state.index && state.currentView === 'favorites' && state.favorites.length) {
        refreshPendingFavorites(state.featured.map(normalizeSkillRecord));
    }
}

async function loadCatalogStats() {
    state.stats = (await fetchJson(CONFIG.STATS_URL).catch(() => null)) || {};
    configureSourceFilter(state.stats);
    // Update only the marker; the user may be focused in a result or editing a comment.
    for (const marker of document.querySelectorAll('template[data-pending-source]')) {
        marker.outerHTML = officialSourceBadge({ i: marker.dataset.pendingSource });
    }
    if (!state.index) return;
    // Stats may arrive during full search or after an error. Keep its status and retry button.
    updateRegistryCountDisplay({ refreshScope: false });
    updateHeroStats();
    if (state.currentView === 'stats') showStats();
}

async function init() {
    elements.sourceFilter.disabled = true;
    elements.categoryFilter.disabled = true;
    elements.leaderboardCategory.disabled = true;
    try {
        // Optional panels and their counts must not hold up the first search.
        void loadPluginCatalog();
        void loadFeaturedCatalog();
        void loadCatalogStats();
        const categoryIndex = fetchJson(CONFIG.CATEGORIES_URL).catch(() => null);
        const [rawIndex, taxonomyData] = await Promise.all([
            fetchJson(CONFIG.INDEX_URL),
            fetchJson(CONFIG.TAXONOMY_URL)
        ]);

        validateCategoryTaxonomy(taxonomyData);
        configureCategoryTaxonomy(taxonomyData);
        state.index = normalizeSearchIndex(rawIndex);
        state.taxonomy = taxonomyData;

        state.fuse = new Fuse(state.index.s, CONFIG.FUSE_OPTIONS);

        updateRegistryCountDisplay();
        updateHeroStats();
        elements.lastUpdated.textContent = `Updated: ${state.index.v}`;

        // Labels depend on the taxonomy, but search does not need navigation.
        void categoryIndex.then(applyCategoryIndex);

        if (state.currentView === 'favorites') {
            showFavorites();
        } else if (state.currentView === 'plugins') {
            showPlugins();
        } else if (state.currentView === 'leaderboard') {
            void showLeaderboard();
        } else {
            showFeatured();
        }

        // A tab click dismisses the linked default. Typing or submitting
        // afterwards still requests a search, whichever tab was selected.
        const input = elements.searchInput;
        const initialQuery = new URLSearchParams(globalThis.location?.search || '').get('q');
        if (['elapsed', 'submitted'].includes(state.startupInput) && input.value) {
            runInputSearch(input.value, state.startupInput === 'submitted');
        } else if (state.startupInput === 'untouched' && initialQuery) {
            if (!input.value) input.value = initialQuery;
            search(input.value);
        } else if (state.currentView === 'search' && hasActiveFilters()) {
            runFilterSearch();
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
    setEmptySearchMessage('Checking the full catalog…', 'Results will update when the search finishes.');
    elements.searchScope.textContent = 'Loading the complete offline search index…';
    state.fullSearchPromise = (async () => {
        try {
            const index = await loadFullSearchIndex();
            // Each Fuse instance owns a disjoint slice. Build the entire set
            // before installing the full index, so a failed batch leaves
            // highlighted search usable and consistent.
            const batchSize = 512;
            const fuse = new Fuse(index.s.slice(0, batchSize), CONFIG.FUSE_OPTIONS);
            const searchBatches = [];
            for (let i = batchSize; i < index.s.length; i += batchSize) {
                searchBatches.push(new Fuse(index.s.slice(i, i + batchSize), CONFIG.FUSE_OPTIONS));
            }
            state.index = index;
            state.fuse = fuse;
            state.searchBatches = searchBatches;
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
            // If activation never replaced the highlighted index, do not
            // cache the failed full candidate. Retry must reread its shards.
            if (state.index?.isLite) state.fullIndex = null;
            state.fullSearchError = error;
            elements.searchScope.textContent = `Full search failed: ${error.message}`;
            elements.searchAllBtn.textContent = 'Retry Search all';
            setEmptySearchMessage('Full search unavailable',
                'Use Retry Search all to check the full catalog, or try different keywords.');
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

// Numeric count after ranking, filters and canonical deduplication; the
// visible label is localized and is not a machine-readable count.
function getSearchResultCount() {
    return state.results.length;
}

async function waitForSearchCompletion() {
    const completed = await state.fullSearchPromise;
    const pending = state.pendingSearch;
    if (pending && !(await pending)) return false;
    return completed !== false && !state.fullSearchError && state.currentView === 'search';
}

function setCurrentView(view) {
    state.pendingSearch = null;
    state.currentView = view;
    document.querySelectorAll('.featured-static').forEach(node => {
        node.hidden = view === 'search';
    });
}

function updateViewButtons(view) {
    document.querySelectorAll('.nav-tab').forEach(tab => {
        const current = tab.dataset.view === view;
        tab.classList.toggle('active', current);
        if (current) tab.setAttribute('aria-current', 'true');
        else tab.removeAttribute('aria-current');
    });
}

function switchView(view) {
    setCurrentView(view);
    updateViewButtons(view);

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

    updateViewButtons('search');

    if (state.searchBatches.length) {
        state.pendingSearch = searchFullCatalog(state.currentQuery, startTime);
        return;
    }
    showMatches(state.fuse.search(state.currentQuery), startTime);
}

// Replay the latest input after startup, preserving Enter's full-search intent.
let pausedSubmission = null;
function runInputSearch(value, submitted = false) {
    // A cancelled IME session can resume via the typing timer, even if
    // the index arrived while the candidate list was open.
    submitted ||= pausedSubmission === value;
    pausedSubmission = null;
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

function queueSearchInput(e) {
    // A genuine edit (including clearing and then retyping the same
    // query) supersedes Enter. A trailing same-value IME input does not.
    if (e.target.value !== pausedSubmission) pausedSubmission = null;
    searchAfterTyping(e);
}

// The timer reads the live field, so suspend even a previously queued
// search until the IME has committed (or cancelled) its candidate.
elements.searchInput.addEventListener('compositionstart', (e) => {
    const pending = searchAfterTyping.cancel?.();
    if (!state.fuse && state.startupInput === 'submitted') pausedSubmission = e.target.value;
    searchComposition = {
        initial: e.target.value,
        pending: pending || (!state.fuse && ['elapsed', 'submitted'].includes(state.startupInput))
    };
    if (!state.fuse) state.startupInput = 'debouncing';
});

elements.searchInput.addEventListener('compositionend', (e) => {
    const held = searchComposition;
    searchComposition = null;
    if (held && (held.pending || e.target.value !== held.initial)) queueSearchInput(e);
});

elements.searchInput.addEventListener('input', (e) => {
    if (!state.fuse) state.startupInput = 'debouncing';
    if (searchComposition || e.isComposing) {
        searchAfterTyping.cancel?.();
        return;
    }
    queueSearchInput(e);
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

elements.loadMoreBtn.addEventListener('click', (event) => {
    // New cards precede the trigger in tab order. On keyboard activation,
    // give Tab a starting point in the new page without adding a tab stop.
    const keyboard = event?.detail === 0 && document.activeElement === elements.loadMoreBtn;
    const start = state.displayedCount;
    displayResults();
    if (!keyboard) return;
    const firstNew = elements.searchResults.children[start];
    if (firstNew) {
        firstNew.tabIndex = -1;
        firstNew.focus();
    }
});
elements.searchAllBtn.addEventListener('click', () => {
    pausedSubmission = null;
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
        pausedSubmission = null;
        if (!state.fuse) state.startupInput = 'navigated';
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

elements.leaderboardRetry?.addEventListener('click', e => {
    const retry = e.currentTarget;
    if (state.currentView !== 'leaderboard' || retry.classList.contains('hidden')
        || !elements.leaderboardCategory.value) return;
    // A keyboard user should keep a working focus target when the button hides.
    if (document.activeElement === retry) elements.leaderboardCategory.focus();
    return showLeaderboard();
});

elements.randomBtn.addEventListener('click', showRandomSkill);

elements.quickTags.addEventListener('click', (e) => {
    if (e.target.classList.contains('tag')) {
        searchAfterTyping.cancel?.();
        searchComposition = null;
        pausedSubmission = null;
        const query = e.target.dataset.query;
        elements.searchInput.value = query;
        search(query);
    }
});

elements.modalClose.addEventListener('click', closeSkillDetail);
elements.modal.querySelector('.modal-backdrop').addEventListener('click', closeSkillDetail);

document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'Escape') {
        // Some IMEs report their final cancellation with 229 after compositionend.
        if (e.keyCode === 229) return;
        closeSkillDetail();
        return;
    }

    if (e.key === 'Tab' && !elements.modal.classList.contains('hidden')) {
        // Matching sources can arrive later and Post is disabled while saving.
        // Recheck the edges on every Tab; leave ordinary movement to the browser.
        const controls = [...elements.modal.querySelectorAll(
            'a[href], button, input, select, textarea, [tabindex]'
        )];
        const canTab = el => el.tabIndex >= 0 && !el.matches(':disabled') &&
            !el.closest('[inert]') && el.getClientRects().length > 0 &&
            window.getComputedStyle(el).visibility === 'visible';
        const first = controls.find(canTab);
        if (!first) return;
        const last = controls.reverse().find(canTab);
        const current = document.activeElement;
        if (current === (e.shiftKey ? first : last) || !controls.includes(current) || !canTab(current)) {
            e.preventDefault();
            (e.shiftKey ? last : first).focus();
        }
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
    const expanded = !elements.advancedFilters.classList.toggle('hidden');
    elements.filterToggle.classList.toggle('active', expanded);
    elements.filterToggle.setAttribute('aria-expanded', String(expanded));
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
        // Cards and active filters display #tag. Accept that spelling without
        // adding a second #, but leave a lone # and embedded hashes (C#) intact.
        const tag = e.target.value.trim().replace(/^#(?=\S)/, '').toLowerCase();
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
        return `<span class="active-tag">#${safe}<button type="button" class="remove-tag-btn" data-tag="${safe}" aria-label="Remove tag ${safe}">&times;</button></span>`;
    }).join('');
}

elements.activeTags.addEventListener('click', (e) => {
    const btn = e.target.closest('.remove-tag-btn');
    if (btn) {
        const tag = btn.dataset.tag;
        const buttons = Array.from(elements.activeTags.querySelectorAll('.remove-tag-btn'));
        const focused = buttons.indexOf(document.activeElement);
        const removed = buttons.indexOf(btn);
        state.currentTagFilters = state.currentTagFilters.filter(t => t !== tag);
        renderActiveTags();
        if (focused !== -1) {
            // Keep the same chip, or its next (then previous) neighbor if removed.
            const remaining = elements.activeTags.querySelectorAll('.remove-tag-btn');
            const index = focused > removed ? focused - 1 : focused;
            (remaining[Math.min(index, remaining.length - 1)] || elements.tagFilter).focus();
        }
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
    // Apply the filter to the visible text, not the previous query. A
    // temporary miss on that old query can download the entire catalog.
    if (!state.isLoading && state.fuse && !searchComposition && searchAfterTyping.cancel?.()) {
        runInputSearch(elements.searchInput.value);
        return;
    }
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

    // Keep the requested view for init(), without reading a missing index.
    if (!state.index) return;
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

    updateViewButtons('search');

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
    initTheme();
    try {
        localStorage.setItem('theme', state.theme);
    } catch {
        // The theme still applies for this page when preferences cannot be saved.
    }
});

initTheme();

init();
