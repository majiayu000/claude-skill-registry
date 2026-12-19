// Preview and rank catalog matches before rendering the current page.
function uniqueSkillResults(results) {
    const seen = new Set();
    return results.filter(({ item }) => {
        const key = item.canonical_id || `${item.i}|${item.b || 'main'}`;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

// Fuse 7 accepts a hit in any 32-code-unit chunk, overlapping the last one.
// Myers' bit-vector edit distance rules out impossible fields in one pass.
// A free text prefix matches ignoreLocation. Fuse still scores every survivor.
function longQueryCandidate(query) {
    const chunks = [];
    for (let offset = 0; offset < query.length; offset += 32) {
        const start = Math.min(offset, Math.max(0, query.length - 32));
        const part = query.slice(start, start + 32);
        const masks = new Int32Array(65536);
        for (let i = 0; i < part.length; i++) masks[part.charCodeAt(i)] |= 1 << i;
        const limit = Math.floor(part.length * CONFIG.FUSE_OPTIONS.threshold);
        const last = 1 << (part.length - 1);
        chunks.push(text => {
            let distance = part.length;
            if (text.length < distance - limit) return false;
            let positive = ~0, negative = 0;
            for (let i = 0; i < text.length; i++) {
                const equal = masks[text.charCodeAt(i)];
                const vertical = equal | negative;
                const horizontal = (((equal & positive) + positive) ^ positive) | equal;
                const up = negative | ~(horizontal | positive);
                const down = positive & horizontal;
                if (up & last) distance++;
                if (down & last) distance--;
                if (distance <= limit) return true;
                positive = (down << 1) | ~(vertical | (up << 1));
                negative = (up << 1) & vertical;
            }
            return false;
        });
    }
    function possible(text) {
        if (!text) return false;
        const lower = text.toLowerCase();
        return chunks.some(matches => matches(lower));
    }
    return item => possible(item.n) || possible(item.d) || possible(item.c) || item.g?.some(possible);
}

async function searchFullCatalog(query, startTime) {
    const revision = ++state.searchRevision;
    // Show literal name hits while the more expensive fuzzy ranking runs.
    const names = [];
    if (query.length >= CONFIG.FUSE_OPTIONS.minMatchCharLength) {
        for (const item of state.index.s) {
            const name = item.n.toLowerCase();
            if (name.includes(query)) names.push({ item, score: name === query ? 0 : 1 });
        }
        names.sort((a, b) => a.score - b.score);
    }
    showMatches(names, startTime, true);

    const matches = [];
    // Limit scratch space to two masks. Short queries have many survivors.
    const candidate = query.length >= 10 && query.length <= 64 ? longQueryCandidate(query) : null;
    const batches = [state.fuse, ...state.searchBatches];
    let offset = 0;
    for (const batch of batches) {
        if (globalThis.scheduler?.postTask) {
            await globalThis.scheduler.postTask(() => {}, { priority: 'background' });
        } else {
            await new Promise(resolve => setTimeout(resolve, 0));
        }
        if (!state.pendingSearch || state.searchRevision !== revision) return false;
        if (candidate) {
            const end = offset + batch.getIndex().size();
            const items = state.index.s.slice(offset, end).filter(candidate);
            offset = end;
            if (items.length) matches.push(...new Fuse(items, CONFIG.FUSE_OPTIONS).search(query));
        } else {
            matches.push(...batch.search(query));
        }
    }
    // Stable sort retains original source order for equal scores across slices.
    matches.sort((a, b) => a.score - b.score);
    // The same search replaces its name preview after the last yield.
    const restoreFocus = captureRankedResultFocus();
    showMatches(matches, startTime);
    restoreFocus?.();
    return true;
}

function captureRankedResultFocus() {
    const doc = globalThis.document;
    const focused = doc?.activeElement;
    const list = doc?.getElementById?.('search-results');
    const previous = focused?.closest?.('.skill-card');
    if (!previous || !list?.contains?.(previous)) return null;

    const selectors = ['button.favorite-btn', 'button.copy-btn', 'button.skill-details',
        '.skill-name a[href]', '.skill-install a[href]'];
    const selector = focused === previous ? null
        : selectors.find(key => previous.querySelector(key) === focused);
    if (selector === undefined) return null;
    const { install, branch } = previous.dataset;
    const href = focused.getAttribute('href');

    return () => {
        if (list.classList.contains('hidden') || list.contains(focused)) return;
        if (doc.activeElement && doc.activeElement !== doc.body && doc.activeElement !== focused) return;
        // Match the exact source and branch, not the result's rank or name.
        const card = [...list.querySelectorAll('.skill-card')].find(item =>
            item.dataset.install === install && item.dataset.branch === branch);
        const target = selector ? card?.querySelector(selector) : card;
        if (!target || target.disabled || target.getAttribute('href') !== href) return;
        if (!selector) target.tabIndex = -1;
        target.focus({ preventScroll: true });
    };
}

function showMatches(matches, startTime, preview = false) {
    // search() resets paging for each new query or filter. Keep any pages
    // opened during this scan's name preview when the final ranking arrives.
    const pageSize = Math.max(CONFIG.PAGE_SIZE, state.displayedCount);
    state.displayedCount = 0;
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

    if (preview) {
        elements.resultCount.textContent = results.length ? 'Name matches · Searching…' : 'Searching…';
        elements.searchTime.textContent = '';
        elements.emptyState.classList.add('hidden');
        displayResults();
        return;
    }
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
        displayResults({ pageSize });
    }
}
