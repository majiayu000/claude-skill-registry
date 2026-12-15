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
    for (const batch of [state.fuse, ...state.searchBatches]) {
        if (globalThis.scheduler?.postTask) {
            await globalThis.scheduler.postTask(() => {}, { priority: 'background' });
        } else {
            await new Promise(resolve => setTimeout(resolve, 0));
        }
        if (!state.pendingSearch || state.searchRevision !== revision) return false;
        matches.push(...batch.search(query));
    }
    // Stable sort retains original source order for equal scores across slices.
    matches.sort((a, b) => a.score - b.score);
    showMatches(matches, startTime);
    return true;
}

function showMatches(matches, startTime, preview = false) {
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
        displayResults();
    }
}
