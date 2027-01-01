/**
 * Rendering, detail modal, and utility helpers for the registry app.
 * Loaded before app.js; functions resolve app globals at call time.
 */

// Show featured skills
function showFeatured() {
    elements.featuredSection.classList.remove('hidden');
    if (state.featuredPending) {
        elements.featuredList.innerHTML = '<p class="section-note" role="status">Loading featured skills…</p>';
        return;
    }
    const notice = state.featuredIncomplete
        ? '<p class="section-note" role="status">Some featured skills are unavailable. You can still search the catalog.</p>'
        : '';
    elements.featuredList.innerHTML = notice + state.featured.slice(0, 12).map(skill =>
        createSkillCard(skill, true)
    ).join('');
}

// Show leaderboard
async function showLeaderboard(categoryFilter = elements.leaderboardCategory.value) {
    const requestToken = ++state.leaderboardRequestToken;
    const retry = elements.leaderboardRetry;
    retry?.classList.add('hidden');
    elements.leaderboardSection.classList.remove('hidden');
    elements.leaderboardList.innerHTML = '';
    elements.leaderboardStatus.textContent = categoryFilter
        ? 'Loading the first stars-ranked category part…'
        : 'Ranking the already-loaded featured catalog…';

    if (!categoryFilter && state.featuredPending) {
        elements.leaderboardStatus.textContent = 'Waiting for the featured catalog…';
        return;
    }

    let skills;
    try {
        if (categoryFilter) {
            // Reopening the tab must not download the same pending ranking twice.
            const pending = state.leaderboardLoads ??= new Map();
            if (!pending.has(categoryFilter)) {
                const loadRanking = async () => {
                    try {
                        // Keep the shared request until the bounded loader settles.
                        return await loadCategoryLeaderboardSkills(categoryFilter);
                    } finally {
                        pending.delete(categoryFilter);
                    }
                };
                pending.set(categoryFilter, loadRanking());
            }
            skills = await pending.get(categoryFilter);
            if (state.currentView === 'favorites' && state.favorites.length) {
                refreshPendingFavorites(skills);
            }
        } else {
            skills = state.featured.map(normalizeSkillRecord);
        }
        if (requestToken !== state.leaderboardRequestToken) return;
        elements.leaderboardStatus.textContent = categoryFilter
            ? 'Top skills from the first stars-ranked category part'
            : state.featuredIncomplete
                ? 'The featured ranking is incomplete. Reload the page to try again.'
                : 'Top skills from the featured catalog — no full-index download';
    } catch (error) {
        if (requestToken !== state.leaderboardRequestToken) return;
        if (categoryFilter) {
            retry?.classList.remove('hidden');
            const nextStep = retry ? 'Use Retry ranking to try again.'
                : 'Change the category and switch back to retry.';
            elements.leaderboardStatus.textContent =
                `Leaderboard load failed: ${error.message}. ${nextStep}`;
            return;
        }
        elements.leaderboardStatus.textContent =
            `Leaderboard load failed: ${error.message}. Showing highlighted results; change category to retry.`;
        skills = state.index.s;
    }

    // Sort by stars descending
    skills = [...skills]
        .filter(s => s.r > 0)
        .sort((a, b) => (b.r || 0) - (a.r || 0));

    // Take top N
    const topSkills = skills.slice(0, CONFIG.LEADERBOARD_SIZE);
    if (categoryFilter && topSkills.length === 0) {
        elements.leaderboardStatus.textContent = 'No skills with recorded stars in this category.';
    }

    elements.leaderboardList.innerHTML = topSkills.map((skill, index) =>
        createLeaderboardCard(skill, index + 1)
    ).join('');
}

function officialSourceBadge(skill, featured = false) {
    if (skillSourceKind(skill, state.officialOwners, featured) === 'official') {
        return '<span class="official-badge" role="img" aria-label="Official source" title="Official source">✓</span>';
    }
    // Stats can arrive after the cards or the dialog. Keep an inert marker
    // for the displayed source only, never a legacy display-name fallback.
    const install = featured ? skill.install : skill.i;
    if (state.stats === null && !state.officialOwners && !skill.missingInstall &&
        typeof install === 'string' && install) {
        return `<template data-pending-source="${escapeHtml(install)}"></template>`;
    }
    return '';
}

function skillDetailsButton(name) {
    // Let native activation bubble once to the card, alongside (not inside)
    // the existing guide link. The card itself contains other controls.
    return `<button type="button" class="skill-details" aria-haspopup="dialog" aria-controls="skill-modal" aria-label="Details for ${escapeHtml(name)}">Details</button>`;
}

// Create leaderboard card
function createLeaderboardCard(skill, rank) {
    const name = skill.n;
    const description = skill.d;
    const category = categoryDisplayName(skill.c);
    const stars = skill.r;
    const install = skill.i;
    const isFavorite = state.favorites.includes(install);

    let rankClass = '';
    if (rank === 1) rankClass = 'gold';
    else if (rank === 2) rankClass = 'silver';
    else if (rank === 3) rankClass = 'bronze';


    return `
        <div class="leaderboard-card ${rankClass}" data-install="${escapeHtml(install)}" data-branch="${escapeHtml(skill.b || 'main')}" onclick="showSkillDetail(this)">
            <div class="rank ${rankClass}">${String(rank).padStart(2, '0')}</div>
            <div class="leaderboard-info">
                <div class="leaderboard-header">
                    <span class="skill-name">
                        ${skill.u ? `<a href="${escapeHtml(skill.u)}" onclick="event.stopPropagation()">${escapeHtml(name)}</a>` : escapeHtml(name)}
                        ${skillDetailsButton(name)}
                        ${officialSourceBadge(skill)}
                    </span>
                    <span class="skill-stars"><svg class="ic" aria-hidden="true"><use href="#i-star"/></svg> ${stars.toLocaleString()}</span>
                </div>
                <p class="skill-description">${escapeHtml(description)}</p>
                <div class="leaderboard-meta">
                    <span class="skill-category">${escapeHtml(category)}</span>
                    ${skill.tier === 'listed' ? '<span>Listed only · Not archived or verified</span>' : ''}
                    <button class="favorite-btn ${isFavorite ? 'active' : ''}" data-install="${escapeHtml(install)}" onclick="toggleFavorite(event)" title="${isFavorite ? 'Remove from favorites' : 'Add to favorites'}"
                            aria-label="${favoriteLabel(name, install)}" aria-pressed="${isFavorite}">
                        <svg class="ic" aria-hidden="true"><use href="#i-heart"/></svg>
                    </button>
                </div>
            </div>
        </div>
    `;
}

// Show stats
function showStats() {
    elements.statsSection.classList.remove('hidden');

    const totalSkills = getTotalSkillCount();
    const reportedRepos = readNumericStat('unique_repo_count', null);
    const uniqueRepos = reportedRepos ?? countUniqueRepos(state.index.s);
    // A partial stats.json can supply either measure without the other.
    const highlightsOnly = state.index.isLite && state.index.s.length < state.index.t;
    const repoLabel = document.getElementById('stat-repos-label');
    const chartTitle = document.getElementById('repos-chart-title');
    if (repoLabel) repoLabel.textContent = highlightsOnly && reportedRepos === null
        ? 'Repositories in highlights' : 'Repositories';
    if (chartTitle) chartTitle.textContent = highlightsOnly && !hasRepositoryRanking()
        ? 'Top repositories in highlights' : 'Top repositories';
    const categoryCount = state.categories.length || readNumericStat('categories', state.categoryIndexAvailable ? 0 : null);

    document.getElementById('stat-total').textContent = totalSkills === null ? '—' : totalSkills.toLocaleString();
    document.getElementById('stat-repos').textContent = uniqueRepos.toLocaleString();
    document.getElementById('stat-categories').textContent = categoryCount ?? '—';

    renderCategoryChart();
    renderReposChart();
}

function getTotalSkillCount() {
    return readNumericStat('independent_skill_count', null);
}

function getCategoryCount(code) {
    const category = state.categories.find(cat => cat.code === code);
    return Number(category?.count || 0);
}

function getRepoFromInstall(install) {
    const parts = String(install || '').split('/');
    return parts.length >= 2 ? `${parts[0]}/${parts[1]}` : String(install || '');
}

function countUniqueRepos(skills) {
    return new Set(skills.map(skill => getRepoFromInstall(skill.i)).filter(Boolean)).size;
}

// Render category distribution chart
function renderCategoryChart() {
    const chartContainer = document.getElementById('category-chart');

    const sorted = state.categories
        .map(category => [
            category.code,
            Number(category.count || 0),
            categoryReportingLabel(category.code)
        ])
        .filter(([, count]) => count > 0)
        .sort((a, b) => b[1] - a[1]);

    if (sorted.length === 0) {
        chartContainer.innerHTML = '';
        return;
    }

    const maxCount = sorted[0][1];
    const totalSkills = sorted.reduce((total, [, count]) => total + count, 0);

    chartContainer.innerHTML = sorted.map(([code, count, name]) => {
        const percentage = totalSkills > 0 ? ((count / totalSkills) * 100).toFixed(1) : '0.0';
        const barWidth = (count / maxCount) * 100;

        return `
            <div class="chart-row">
                <div class="chart-label">${escapeHtml(name)}</div>
                <div class="chart-bar-container">
                    <div class="chart-bar" style="width: ${barWidth}%"></div>
                </div>
                <div class="chart-value">${count.toLocaleString()} (${percentage}%)</div>
            </div>
        `;
    }).join('');
}

// Render top repositories chart
function renderReposChart() {
    const chartContainer = document.getElementById('repos-chart');

    const sorted = getTopRepositories();

    if (sorted.length === 0) {
        chartContainer.innerHTML = '';
        return;
    }

    const maxCount = sorted[0][1];

    chartContainer.innerHTML = sorted.map(([repo, count], index) => {
        const barWidth = (count / maxCount) * 100;
        return `
            <div class="chart-row">
                <div class="chart-label" title="${escapeHtml(repo)}">${escapeHtml(repo.length > 25 ? repo.slice(0, 25) + '...' : repo)}</div>
                <div class="chart-bar-container">
                    <div class="chart-bar" style="width: ${barWidth}%"></div>
                </div>
                <div class="chart-value">${count.toLocaleString()}</div>
            </div>
        `;
    }).join('');
}

function usableRepositoryRow(entry) {
    if (typeof entry?.repo !== 'string' || !entry.repo.trim()) return false;
    if (typeof entry.count !== 'number' && typeof entry.count !== 'string') return false;
    const count = Number(entry.count);
    return Number.isSafeInteger(count) && count > 0;
}

function hasRepositoryRanking() {
    // The chart and its scope label must agree on whether any reported rows are usable.
    const rows = state.stats?.top_repositories;
    return Array.isArray(rows) && rows.some(usableRepositoryRow);
}

function getTopRepositories() {
    if (hasRepositoryRanking()) {
        return state.stats.top_repositories
            .filter(usableRepositoryRow)
            .slice(0, 10)
            .map(entry => [entry.repo, Number(entry.count)]);
    }

    const repoCounts = {};
    state.index.s.forEach(skill => {
        const repo = getRepoFromInstall(skill.i);
        if (repo) {
            repoCounts[repo] = (repoCounts[repo] || 0) + 1;
        }
    });
    return Object.entries(repoCounts)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 10);
}

// Show plugins
function showPlugins() {
    elements.pluginsSection.classList.remove('hidden');

    const empty = state.pluginStatus === 'ready' && state.plugins.length === 0;
    elements.pluginsEmpty.classList.toggle('hidden', !empty);
    elements.pluginsList.classList.toggle('hidden', empty);
    if (state.pluginStatus === 'loading') {
        elements.pluginsList.innerHTML = '<p class="section-note" role="status">Loading plugins…</p>';
    } else if (state.pluginStatus === 'error') {
        elements.pluginsList.innerHTML = `
            <div>
                <p class="section-note" role="status">Could not load the plugin catalog.</p>
                <button type="button" class="search-all-btn" data-retry-plugins>Retry plugins</button>
            </div>`;
    } else {
        elements.pluginsList.innerHTML = state.plugins.map(createPluginCard).join('');
    }
}

// Create plugin card HTML
function createPluginCard(plugin) {
    const skills = plugin.skills || [];
    const commands = plugin.commands || [];
    const hooks = plugin.hooks || [];
    const tags = plugin.tags || [];
    const category = categoryDisplayName(plugin.category);
    const homepageLabel = /^https?:\/\/(?:www\.)?npmjs\.com\/package\//i.test(plugin.homepage || '') ? 'npm' : 'Project website';

    const skillsHtml = skills.slice(0, 6).map(s =>
        `<span class="plugin-skill-tag">${escapeHtml(s)}</span>`
    ).join('');
    const moreSkills = skills.length > 6 ? `<span class="plugin-skill-tag more">+${skills.length - 6} more</span>` : '';

    const commandsHtml = commands.slice(0, 3).map(c =>
        `<code class="plugin-cmd">${escapeHtml(c)}</code>`
    ).join('');
    const moreCommands = commands.length > 3 ? `<span class="plugin-skill-tag more">+${commands.length - 3}</span>` : '';

    const tagsHtml = tags.slice(0, 4).map(tag =>
        `<span class="skill-tag">#${escapeHtml(tag)}</span>`
    ).join('');

    return `
        <div class="plugin-card">
            <div class="plugin-header">
                <span class="plugin-icon" aria-hidden="true"><svg class="ic"><use href="#i-box"/></svg></span>
                <span class="plugin-name">${escapeHtml(plugin.name)}</span>
                <span class="skill-category">${escapeHtml(category)}</span>
            </div>
            <p class="skill-description">${escapeHtml(plugin.description)}</p>
            <div class="plugin-contents">
                <div class="plugin-row">
                    <span class="plugin-label">Skills (${skills.length}):</span>
                    <div class="plugin-items">${skillsHtml}${moreSkills}</div>
                </div>
                ${commands.length > 0 ? `
                <div class="plugin-row">
                    <span class="plugin-label">Commands (${commands.length}):</span>
                    <div class="plugin-items">${commandsHtml}${moreCommands}</div>
                </div>
                ` : ''}
                ${hooks.length > 0 ? `
                <div class="plugin-row">
                    <span class="plugin-label">Hooks:</span>
                    <div class="plugin-items">${hooks.map(h => `<code class="plugin-cmd">${escapeHtml(h)}</code>`).join('')}</div>
                </div>
                ` : ''}
            </div>
            <div class="skill-meta">${tagsHtml}</div>
            <div class="skill-install">
                <div class="install-cmd">
                    <span class="prefix">$</span>
                    <span>${escapeHtml(plugin.install || 'See repository')}</span>
                    ${plugin.install ? `<button class="copy-btn" data-install="${escapeHtml(plugin.install)}" onclick="copyToClipboard(event)" title="Copy" aria-label="Copy install command"><svg class="ic ic-copy" aria-hidden="true"><use href="#i-copy"/></svg><svg class="ic ic-check" aria-hidden="true"><use href="#i-check"/></svg></button>` : ''}
                </div>
            </div>
            <div class="plugin-footer">
                <a href="https://github.com/${escapeHtml(plugin.repo)}" target="_blank" style="color: var(--accent-primary); font-size: 0.85rem;">
                    View on GitHub →
                </a>
                ${plugin.homepage && /^https?:\/\//i.test(plugin.homepage) ? `<a href="${escapeHtml(plugin.homepage)}" target="_blank" rel="noopener noreferrer" style="color: var(--text-secondary); font-size: 0.85rem;">${homepageLabel} →</a>` : ''}
            </div>
        </div>
    `;
}

// A retry can finish before an earlier clipboard request or its checkmark timer.
const copyAttempts = new WeakMap();

async function writeInstallCommand(btn, value) {
    const attempt = {};
    const isCurrent = () => copyAttempts.get(btn) === attempt && btn.isConnected;
    copyAttempts.get(btn)?.fallback?.remove();
    copyAttempts.set(btn, attempt);
    btn.classList.remove('copied');

    try {
        await navigator.clipboard.writeText(value);
    } catch {
        if (!isCurrent()) return;

        // The command in the card may be truncated. Offer the exact text without
        // moving focus, opening the card's detail modal, or retrying permission.
        const fallback = document.createElement('div');
        const notice = document.createElement('p');
        notice.setAttribute('role', 'alert');
        notice.textContent = 'Copy failed. Select and copy the command below.';
        const field = document.createElement('textarea');
        field.setAttribute('aria-label', 'Install command');
        field.readOnly = true;
        field.rows = 3;
        field.style.width = '100%';
        field.value = value;
        field.addEventListener('focus', () => field.select());
        fallback.addEventListener('click', event => event.stopPropagation());
        fallback.append(notice, field);
        btn.closest('.install-cmd').after(fallback);
        attempt.fallback = fallback;
        return;
    }

    if (!isCurrent()) return;
    btn.classList.add('copied');
    setTimeout(() => {
        if (isCurrent()) btn.classList.remove('copied');
    }, 1500);
}

// Copy text to clipboard
function copyToClipboard(event, text) {
    event.stopPropagation();
    const btn = event.currentTarget;
    const value = text || btn.getAttribute('data-install');
    if (value) return writeInstallCommand(btn, value);
}

// A ranking can finish after the visitor has switched to Favorites.
// Replace just the unresolved rows: other cards may have focus or copy feedback.
function refreshPendingFavorites(skills) {
    const pending = elements.favoritesList.querySelectorAll('[data-unresolved-favorite]');
    if (!pending.length) return;
    const loaded = new Map();
    for (const skill of skills) {
        if (!loaded.has(skill.i)) loaded.set(skill.i, skill);
    }
    for (const row of pending) {
        const skill = loaded.get(row.dataset.unresolvedFavorite);
        if (!skill) continue;
        const focused = row.contains(document.activeElement);
        row.insertAdjacentHTML('afterend', createSkillCard(skill));
        const card = row.nextElementSibling;
        row.remove();
        if (focused) card.querySelector('.favorite-btn').focus({ preventScroll: true });
    }
}

// Show favorites
function showFavorites() {
    if (!state.index) return; // init will render a tab opened during startup.
    elements.favoritesSection.classList.remove('hidden');

    if (state.favorites.length === 0) {
        elements.favoritesList.classList.add('hidden');
        elements.favoritesEmpty.classList.remove('hidden');
        return;
    }

    elements.favoritesEmpty.classList.add('hidden');
    elements.favoritesList.classList.remove('hidden');

    // Favorites store install paths, not a copy of each skill. Prefer the
    // index, then use other records already loaded for cards and leaderboards.
    const pending = new Set(state.favorites);
    const loaded = new Map();
    const sources = [state.index.s, state.featured.map(normalizeSkillRecord), ...Object.values(state.categoryCache)];
    for (const records of sources) {
        for (const skill of records) {
            if (!pending.size) break;
            if (pending.delete(skill.i)) loaded.set(skill.i, skill);
        }
    }

    elements.favoritesList.innerHTML = state.favorites.map(install => {
        const skill = loaded.get(install);
        if (skill) return createSkillCard(skill);
        // Keep an unresolved favorite visible and removable without starting
        // a full download or offering an install based on a saved path alone.
        const source = escapeHtml(install);
        return `<div data-unresolved-favorite="${source}">
            <div class="skill-header">
                <span class="skill-name">${source}</span>
                <button type="button" class="favorite-btn active" data-install="${source}" onclick="toggleFavorite(event)" title="Remove from favorites" aria-label="Remove ${source} from favorites">
                    <svg class="ic" aria-hidden="true"><use href="#i-heart"/></svg>
                </button>
            </div>
            <p class="skill-description">${state.index.isLite
                ? 'Not in the highlights. Choose Search all to check the full catalog.'
                : 'This source is not in the current catalog.'}</p>
        </div>`;
    }).join('');
}

function favoriteLabel(name, install) {
    const title = name && name !== install ? `${name} (${install})` : install;
    return escapeHtml(`Favorite ${title}`);
}

// Keep failed writes as per-path edits; a later retry may also find changes
// saved in a different tab. Startup storage denial stays session-only.
const pendingFavoriteChanges = new Map();

function toggleFavorite(event, install) {
    event.stopPropagation();
    install = install || event.currentTarget.getAttribute('data-install');

    if (typeof install !== 'string' || !install.trim()) return;
    // The clicked heart expresses the action shown in this tab. Do not
    // invert another tab's newer stored value for the same path.
    const desired = !state.favorites.includes(install);
    let favorites = new Set(state.favorites);
    if (desired) favorites.add(install);
    else favorites.delete(install);

    if (!state.favoritesSessionOnly) {
        pendingFavoriteChanges.set(install, desired);
        const stored = readFavorites();
        if (stored !== null) {
            favorites = new Set(stored);
            for (const [path, wanted] of pendingFavoriteChanges) {
                if (wanted) favorites.add(path);
                else favorites.delete(path);
            }
            try {
                localStorage.setItem('skillFavorites', JSON.stringify([...favorites]));
                pendingFavoriteChanges.clear();
            } catch {
                // Still show the merged list and keep pending edits for the next click.
            }
        }
    }
    state.favorites = [...favorites];

    // Refresh covered cards too: another tab may have changed a different path.
    const updateButton = (button, isFavorite) => {
        button.classList.toggle('active', isFavorite);
        button.title = isFavorite ? 'Remove from favorites' : 'Add to favorites';
        // Unresolved rows remain remove-only buttons with their own action label.
        const pressed = button.getAttribute('aria-pressed');
        if (pressed === 'true' || pressed === 'false') {
            button.setAttribute('aria-pressed', String(isFavorite));
        }
    };
    updateButton(event.currentTarget, desired);
    for (const button of document.querySelectorAll('.favorite-btn[data-install]')) {
        if (button !== event.currentTarget) updateButton(button, favorites.has(button.getAttribute('data-install')));
    }

    // Rerendering removes the focused heart. Follow its old position only
    // for a removal from the list itself, never a toggle in the dialog.
    if (state.currentView === 'favorites') {
        const list = elements.favoritesList;
        const selector = '.favorite-btn[data-install]';
        const position = document.activeElement === event.currentTarget
            ? Array.from(list.querySelectorAll(selector)).indexOf(event.currentTarget)
            : -1;
        showFavorites();
        if (position !== -1) {
            // An empty list is hidden but can retain its old children.
            const hearts = state.favorites.length ? list.querySelectorAll(selector) : [];
            const target = hearts[Math.min(position, hearts.length - 1)] ||
                elements.navTabs.querySelector('[data-view="favorites"]');
            target?.focus();
        }
    }
}

// Show random skill
function showRandomSkill() {
    if (!state.index?.s?.length) return;
    const randomIndex = Math.floor(Math.random() * state.index.s.length);
    const skill = state.index.s[randomIndex];

    // Create a temporary card element to pass to showSkillDetail
    const tempCard = document.createElement('div');
    tempCard.dataset.install = skill.i;
    tempCard.dataset.branch = skill.b || 'main';
    showSkillDetail(tempCard);
}

// Create skill card HTML
function createSkillCard(skill, isFeatured = false, showFavoriteBtn = true) {
    const name = isFeatured ? skill.name : skill.n;
    const description = isFeatured ? skill.description : skill.d;
    const category = categoryDisplayName(isFeatured ? skill.category : skill.c);
    const tags = isFeatured ? (skill.tags || []) : (skill.g || []);
    const stars = isFeatured ? skill.stars : skill.r;
    const install = isFeatured ? skill.install : skill.i;
    const branch = (isFeatured ? skill.branch : skill.b) || 'main';

    const isListed = skill.tier === 'listed';
    const installCommand = isListed ? '' : getInstallCommand(install, branch);
    const isFavorite = state.favorites.includes(install);

    const tagsHtml = tags.slice(0, 3).map(tag =>
        `<span class="skill-tag">#${escapeHtml(tag)}</span>`
    ).join('');

    return `
        <div class="skill-card" data-install="${escapeHtml(install)}" data-branch="${escapeHtml(branch)}" onclick="showSkillDetail(this)">
            <div class="skill-header">
                <span class="skill-name">
                    ${skill.u ? `<a href="${escapeHtml(skill.u)}" onclick="event.stopPropagation()">${escapeHtml(name)}</a>` : escapeHtml(name)}
                    ${skillDetailsButton(name)}
                    ${officialSourceBadge(skill, isFeatured)}
                </span>
                <div class="skill-header-right">
                    ${stars > 0 ? `<span class="skill-stars"><svg class="ic" aria-hidden="true"><use href="#i-star"/></svg> ${stars.toLocaleString()}</span>` : ''}
                    ${showFavoriteBtn ? `
                        <button class="favorite-btn ${isFavorite ? 'active' : ''}" data-install="${escapeHtml(install)}" onclick="toggleFavorite(event)" title="${isFavorite ? 'Remove from favorites' : 'Add to favorites'}"
                                aria-label="${favoriteLabel(name, install)}" aria-pressed="${isFavorite}">
                            <svg class="ic" aria-hidden="true"><use href="#i-heart"/></svg>
                        </button>
                    ` : ''}
                </div>
            </div>
            <p class="skill-description">${escapeHtml(description)}</p>
            ${isListed ? '<p class="skill-description">Listed only · Content stays upstream; not archived or verified.</p>' : ''}
            <div class="skill-meta">
                <span class="skill-category">${escapeHtml(category)}</span>
                <div class="skill-tags">${tagsHtml}</div>
            </div>
            <div class="skill-install">
                ${installCommand ? `<div class="install-cmd">
                    <span class="prefix">$</span>
                    <span>${escapeHtml(installCommand)}</span>
                    <button class="copy-btn" data-install="${escapeHtml(install)}" data-branch="${escapeHtml(branch)}" onclick="copyInstall(event)" title="Copy" aria-label="Copy install command"><svg class="ic ic-copy" aria-hidden="true"><use href="#i-copy"/></svg><svg class="ic ic-check" aria-hidden="true"><use href="#i-check"/></svg></button>
                </div>` : `<a href="${escapeHtml(getGitHubUrl(install, branch))}" onclick="event.stopPropagation()">${isListed ? 'View upstream skill →' : 'Open source for manual installation →'}</a>`}
            </div>
        </div>
    `;
}

// Display results with pagination
function displayResults({ pageSize = CONFIG.PAGE_SIZE } = {}) {
    const start = state.displayedCount;
    const end = start + pageSize;
    const pageResults = state.results.slice(start, end);

    const html = pageResults.map(result => createSkillCard(result.item)).join('');

    if (start === 0) {
        elements.searchResults.innerHTML = html;
    } else {
        elements.searchResults.insertAdjacentHTML('beforeend', html);
    }

    state.displayedCount = end;

    // Show/hide load more
    if (state.displayedCount < state.results.length) {
        elements.loadMore.classList.remove('hidden');
    } else {
        elements.loadMore.classList.add('hidden');
    }
}

// A fresh view also distinguishes reopening the same skill from an earlier visit.
let communityView = { rating: 0 };
let skillDetailOpener = null;

function closeSkillDetail() {
    if (elements.modal.classList.contains('hidden')) return;
    elements.modal.classList.add('hidden');
    const opener = skillDetailOpener;
    skillDetailOpener = null;
    if (!opener || opener === document.body) return;
    if (opener.isConnected) opener.focus?.();
    // A filter change or removing a favorite can replace the original card.
    if (document.activeElement !== opener) elements.searchInput.focus?.();
}

// Show skill detail modal with similar skills
async function showSkillDetail(card) {
    const install = card.dataset.install;
    const branch = card.dataset.branch || 'main';
    const matchesSource = skill => skill.i === install && (skill.b || 'main') === branch;

    // Cards may come from search, featured records, or a lazy-loaded category.
    const skill = state.index?.s.find(matchesSource)
        || state.results.map(result => result.item).find(matchesSource)
        || state.featured.map(normalizeSkillRecord).find(matchesSource)
        || Object.values(state.categoryCache).flat().find(matchesSource);
    if (!skill) return;

    const tagsHtml = (skill.g || []).map(tag =>
        `<span class="tag">#${escapeHtml(tag)}</span>`
    ).join(' ');

    const isListed = skill.tier === 'listed';
    const installCommand = isListed ? '' : getInstallCommand(install, branch);
    const needsListedDetail = isListed && skill.d?.endsWith('...');
    const isFavorite = state.favorites.includes(install);

    // Find similar skills based on tags
    const similarSkills = findSimilarSkills(skill, 4);
    const similarHtml = similarSkills.length > 0 ? `
        <div class="similar-skills">
            <h4>Similar skills</h4>
            <div class="similar-grid">
                ${similarSkills.map(s => `
                    <button type="button" aria-controls="skill-modal" class="similar-card" data-install="${escapeHtml(s.i)}" data-branch="${escapeHtml(s.b || 'main')}" onclick="showSkillDetail(this)">
                        <span class="similar-name">${escapeHtml(s.n)}</span>
                        <span class="similar-stars">${s.r > 0 ? '<svg class="ic" aria-hidden="true"><use href="#i-star"/></svg> ' + s.r.toLocaleString() : ''}</span>
                    </button>
                `).join('')}
            </div>
        </div>
    ` : '';

    communityView = { rating: 0 };
    // An unavailable community client must not leave a live-looking form.
    const hasCommunity = Boolean(globalThis.window?.SkillsDB);
    elements.modalBody.innerHTML = `
        <div class="modal-header-row">
            <h2>
                ${escapeHtml(skill.n)}
                ${officialSourceBadge(skill)}
            </h2>
            <button class="favorite-btn large ${isFavorite ? 'active' : ''}" data-install="${escapeHtml(install)}" onclick="toggleFavorite(event)" title="${isFavorite ? 'Remove from favorites' : 'Add to favorites'}"
                    aria-label="${favoriteLabel(skill.n, install)}" aria-pressed="${isFavorite}">
                <svg class="ic" aria-hidden="true"><use href="#i-heart"/></svg>
            </button>
        </div>
        <p style="margin-bottom: 1rem; color: var(--text-secondary);">${escapeHtml(skill.d)}</p>
        ${needsListedDetail ? '<p id="listed-skill-requirements" role="status">This is a shortened description. Check the upstream source for the full requirements.</p>' : ''}
        ${isListed ? '<p>Listed only · Content stays upstream; not archived or verified. Review the source and its requirements before use.</p>' : ''}
        ${skill.u ? `<p><a href="${escapeHtml(skill.u)}">Open full skill guide →</a></p>` : ''}
        <section id="skill-source-copies" aria-live="polite"></section>

        <div style="margin-bottom: 1rem;">
            <strong>Category:</strong> ${escapeHtml(categoryDisplayName(skill.c))}<br>
            <strong>Stars:</strong> ${skill.r > 0 ? '<svg class="ic" aria-hidden="true"><use href="#i-star"/></svg> ' + skill.r.toLocaleString() : 'N/A'}
        </div>

        ${tagsHtml ? `<div style="margin-bottom: 1rem;">${tagsHtml}</div>` : ''}

        ${hasCommunity ? `<!-- Community Stats -->
        <div class="community-stats" id="community-stats-${escapeHtml(install).replace(/[^a-zA-Z0-9]/g, '-')}">
            <button class="like-btn" id="like-btn" data-install="${escapeHtml(install)}" onclick="handleLike(event)">
                <span class="like-icon" aria-hidden="true"><svg class="ic"><use href="#i-thumb"/></svg></span>
                <span class="like-count" id="like-count">—</span>
            </button>
            <span class="comment-count" id="comment-count-display">Comments</span>
        </div>
        <div id="like-status" role="status"></div>` : ''}

        <div style="margin-top: 1.5rem;">
            <strong>${isListed ? 'Upstream source:' : 'Install:'}</strong>
            ${installCommand ? `<div class="install-cmd" style="margin-top: 0.5rem;">
                <span class="prefix">$</span>
                <span>${escapeHtml(installCommand)}</span>
                <button class="copy-btn" data-install="${escapeHtml(install)}" data-branch="${escapeHtml(skill.b || 'main')}" onclick="copyInstall(event)" title="Copy" aria-label="Copy install command"><svg class="ic ic-copy" aria-hidden="true"><use href="#i-copy"/></svg><svg class="ic ic-check" aria-hidden="true"><use href="#i-check"/></svg></button>
            </div>` : `<p>${isListed ? 'Read the upstream documentation for setup and usage.' : 'Open the source below and copy the folder containing SKILL.md into your agent’s skills directory.'}</p>`}
        </div>

        <div style="margin-top: 1rem;">
            <a href="${escapeHtml(getGitHubUrl(install, skill.b || 'main'))}" target="_blank" rel="noopener noreferrer" style="color: var(--accent-primary);">
                View on GitHub →
            </a>
        </div>

        ${similarHtml}

        ${hasCommunity ? `<!-- Comments Section -->
        <div class="comments-section">
            <h4>Comments</h4>
            <div class="comment-form">
                <input type="text" id="comment-nickname" placeholder="Nickname (optional)" maxlength="30">
                <div class="rating-input" id="rating-input" role="group" aria-label="Rating (optional)">
                    <button type="button" class="rating-star" data-rating="1" aria-label="1 out of 5 stars" aria-pressed="false">☆</button>
                    <button type="button" class="rating-star" data-rating="2" aria-label="2 out of 5 stars" aria-pressed="false">☆</button>
                    <button type="button" class="rating-star" data-rating="3" aria-label="3 out of 5 stars" aria-pressed="false">☆</button>
                    <button type="button" class="rating-star" data-rating="4" aria-label="4 out of 5 stars" aria-pressed="false">☆</button>
                    <button type="button" class="rating-star" data-rating="5" aria-label="5 out of 5 stars" aria-pressed="false">☆</button>
                    <button type="button" class="btn clear-rating">Clear rating</button>
                </div>
                <textarea id="comment-content" placeholder="Share your thoughts about this skill..." maxlength="500"></textarea>
                <button class="submit-comment-btn" data-install="${escapeHtml(install)}" onclick="handleSubmitComment(event)">Post Comment</button>
            </div>
            <div id="comment-post-status" role="status"></div>
            <div class="comments-list" id="comments-list">
                <div class="loading-comments">Loading comments...</div>
            </div>
        </div>` : '<p role="status">Likes and comments are unavailable. Reload the page to try again.</p>'}
    `;

    // Keep the original list trigger when following a related skill.
    if (!card.classList?.contains?.('similar-card')) {
        skillDetailOpener = card.querySelector?.('.skill-details') || document.activeElement;
    }
    elements.modal.classList.remove('hidden');
    elements.modalClose?.focus?.();
    if (needsListedDetail) loadListedDescription(skill);
    if (!isListed) loadSkillSourceCopies(skill);
    // Similar navigation replaces only the body. The two scroll containers survive.
    elements.modal.scrollTop = 0;
    if (elements.modalBody.parentElement) elements.modalBody.parentElement.scrollTop = 0;

    // Load community stats and comments
    if (hasCommunity) loadCommunityData(install);
}

async function loadListedDescription(skill) {
    const notice = document.getElementById('listed-skill-requirements');
    const description = notice?.previousElementSibling;
    const id = skill.canonical_id;
    if (!description || !/^[a-z0-9_-]{43}$/.test(id || '')) return;
    try {
        const shard = await fetchJson(`skill-detail-shards/${id[0]}.json`);
        if (notice !== document.getElementById('listed-skill-requirements')) return;
        const record = shard.skills.find(row => row.id === id && row.tier === 'listed'
            && row.install === skill.i && row.branch === (skill.b || 'main'));
        if (typeof record?.listed_description !== 'string' || !record.listed_description.trim()) return;
        description.textContent = record.listed_description;
        notice.remove();
    } catch {
        // Keep the shortened-description notice and upstream link if data is unavailable.
    }
}

async function loadSkillSourceCopies(skill) {
    const container = document.getElementById('skill-source-copies');
    const canonicalId = skill.canonical_id;
    if (!container || !canonicalId) return;
    container.innerHTML = '<p>Loading matching sources…</p>';
    try {
        const shard = await fetchJson(`skill-detail-shards/${canonicalId[0]}.json`);
        if (container !== document.getElementById('skill-source-copies')) return;
        const canonical = shard.skills.find(record => record.id === canonicalId);
        if (!Array.isArray(canonical?.source_copies)) throw new Error('Matching sources are unavailable');
        // A refresh can change group membership without changing the representative's ID.
        const includesSelection = skill.i && canonical.source_copies.some(copy =>
            copy.install === skill.i && copy.branch === (skill.b || 'main')
        );
        if (!includesSelection) {
            container.innerHTML = '<p>Matching sources could not be confirmed for this path and branch. Reload the page to refresh the catalog.</p>';
            return;
        }
        const links = canonical.source_copies.map(copy =>
            `<li><a href="${escapeHtml(getGitHubUrl(copy.install, copy.branch))}" target="_blank" rel="noopener noreferrer">${escapeHtml(copy.install)}</a> (${escapeHtml(copy.branch)})</li>`
        ).join('');
        container.innerHTML = `<h4>Found in ${canonical.copies.toLocaleString()} repositories</h4><p>Matching Markdown bodies and names. The selected representative does not establish original authorship.</p><ul>${links}</ul>`;
    } catch (error) {
        if (container === document.getElementById('skill-source-copies')) {
            container.innerHTML = '<p>Matching sources could not be loaded. Please try again.</p>';
        }
        console.error('Failed to load skill sources:', error);
    }
}

async function readDetailStats(install) {
    try {
        return await window.SkillsDB.getSkillStats(install, { reportFailure: true });
    } catch {
        return null;
    }
}

// Keep a failed read distinct from an empty page, without changing the
// default paging or the fallback for other callers of SkillsDB.getComments.
async function readDetailComments(install) {
    try {
        const comments = await window.SkillsDB.getComments(install, undefined, undefined, { reportFailure: true });
        // Malformed rows must not turn an acknowledged post into a failed post.
        if (!Array.isArray(comments) || comments.some(row =>
            typeof row?.content !== 'string' ||
            (row.rating != null && (!Number.isInteger(row.rating) || row.rating < 1 || row.rating > 5))
        )) return null;
        return comments;
    } catch {
        return null;
    }
}

// undefined = opening stats pending, null = no reliable total. A capped
// comments page can disprove a total but cannot supply a replacement.
function updateCommentCount(view, total, comments, posted = false) {
    const minimum = Math.max(comments?.length || 0, posted ? 1 : 0);
    view.commentCount = Number.isSafeInteger(total) && total >= minimum ? total : null;

    const display = document.getElementById('comment-count-display');
    if (!display) return;
    if (view.commentCount !== null) {
        display.textContent = `${total} ${total === 1 ? 'comment' : 'comments'}`;
    } else if (Array.isArray(comments) && (!posted || comments.length)) {
        display.textContent = `${comments.length} ${comments.length === 1 ? 'comment' : 'comments'} shown`;
    } else {
        display.textContent = posted ? 'Comment posted' : 'Comments';
    }
}

// Load community data (stats + comments)
async function loadCommunityData(install) {
    if (!window.SkillsDB) return;
    const view = communityView;

    let openingRows;
    async function loadStats() {
        const stats = await readDetailStats(install);
        if (view !== communityView) return;
        const likeBtn = document.getElementById('like-btn');
        const likeCount = document.getElementById('like-count');

        if (stats && likeBtn && likeCount && !view.likeUpdated) {
            // An absent tally is not a confirmed public zero.
            likeCount.textContent = Number.isSafeInteger(stats.likes_count) && stats.likes_count >= 0
                ? stats.likes_count : '—';
            if (stats.liked) {
                likeBtn.classList.add('liked');
            }
        }
        if (view.commentsUpdated) return;
        updateCommentCount(view, stats?.comments_count, openingRows);
        // An empty page is not proof that the skill has no comments.
        if (openingRows?.length === 0) renderComments(openingRows);
    }

    async function loadRows() {
        const rows = await readDetailComments(install);
        if (view !== communityView || view.commentsUpdated) return;
        openingRows = rows;
        if (view.commentCount !== undefined) {
            updateCommentCount(view, view.commentCount, rows);
        } else if (rows?.length === 0) {
            return; // Wait for the total before claiming this is the first comment.
        }
        renderComments(rows);
    }

    try {
        await Promise.all([loadStats(), loadRows()]);
    } catch (error) {
        console.error('Error loading community data:', error);
    }
}

// Handle like button click
async function handleLike(event) {
    if (!window.SkillsDB) return;
    const view = communityView;
    const install = event.currentTarget.getAttribute('data-install');

    const likeBtn = document.getElementById('like-btn');
    const likeCount = document.getElementById('like-count');

    if (view.likePending) return;
    view.likePending = true;
    const status = document.getElementById('like-status');
    if (status) status.textContent = 'Updating like…';
    try {
        const result = await window.SkillsDB.toggleLike(install);
        if (view !== communityView) return;
        if (typeof result?.liked !== 'boolean' || !Number.isSafeInteger(result.count) || result.count < 0) {
            throw new Error('Unconfirmed like result');
        }
        view.likeUpdated = true;
        likeBtn.classList.toggle('liked', result.liked);
        // Local storage has no public total. Only a confirmed server zero is a zero.
        likeCount.textContent = result.localOnly ? '—' : result.count;
        if (status) status.textContent = result.localOnly
            ? (result.liked ? 'Liked on this device. Public total unavailable.'
                : 'Local like removed. Public total unavailable.')
            : '';
    } catch {
        if (view !== communityView) return;
        view.likeUpdated = true;
        likeCount.textContent = '—';
        if (status) status.textContent = 'Could not confirm this change. Reopen the skill to check.';
    } finally {
        view.likePending = false;
    }
}

// Handle rating click
document.addEventListener('click', (e) => {
    if (e.target.classList.contains('clear-rating')) {
        communityView.rating = 0;
        updateRatingDisplay(0);
    } else if (e.target.classList.contains('rating-star')) {
        const rating = parseInt(e.target.dataset.rating);
        communityView.rating = rating;
        updateRatingDisplay(rating);
    }
});

function updateRatingDisplay(rating) {
    document.querySelectorAll('.rating-star').forEach((star, index) => {
        star.textContent = index < rating ? '★' : '☆';
        star.classList.toggle('active', index < rating);
        // All stars through the rating are filled, but only one value is selected.
        star.setAttribute('aria-pressed', String(index + 1 === rating));
    });
}

// Handle comment submission
async function handleSubmitComment(event) {
    if (!window.SkillsDB) return;
    const view = communityView;
    const install = event.currentTarget.getAttribute('data-install');

    const nicknameInput = document.getElementById('comment-nickname');
    const contentInput = document.getElementById('comment-content');
    const submitBtn = document.querySelector('.submit-comment-btn');

    const draft = { content: contentInput.value, nickname: nicknameInput.value, rating: view.rating };
    const content = draft.content.trim();
    if (!content) {
        alert('Please enter a comment');
        return;
    }

    const nickname = draft.nickname.trim() || 'Anonymous';

    const receipt = document.getElementById('comment-post-status');
    if (receipt) receipt.textContent = '';

    // Disable button
    submitBtn.disabled = true;
    submitBtn.textContent = 'Posting...';

    try {
        const result = await window.SkillsDB.addComment(install, content, nickname, draft.rating || null);
        if (view !== communityView) return;

        if (result.success) {
            view.commentsUpdated = true;
            if (receipt) receipt.textContent = 'Comment posted. Refreshing comments…';
            // The form stays editable while posting. Preserve a newer draft.
            if (contentInput.value === draft.content && nicknameInput.value === draft.nickname
                && view.rating === draft.rating) {
                contentInput.value = '';
                nicknameInput.value = '';
                view.rating = 0;
                updateRatingDisplay(0);
            }

            // If the opening stats are still pending, read the total after the
            // write instead of adding one to a placeholder (or a paged list).
            const [comments, stats] = await Promise.all([
                readDetailComments(install),
                view.commentCount === undefined ? readDetailStats(install) : null
            ]);
            if (view !== communityView) return;
            // A failed refresh must not report the successful post as failed.
            const count = view.commentCount === undefined ? stats?.comments_count
                : view.commentCount === null ? null : view.commentCount + 1;
            updateCommentCount(view, count, comments, true);
            renderComments(comments, true);
            if (receipt) {
                // A full or stale page may omit a successful write. Match the RPC
                // ID, not the text: another person can post an identical comment.
                const missing = result.id && comments?.length
                    && comments.every(row => row.id && row.id !== result.id);
                receipt.textContent = missing ? 'Comment posted. It isn’t among the comments shown.' : '';
            }
        } else {
            alert('Failed to post comment. Please try again.');
        }
    } catch (error) {
        if (view !== communityView) return;
        console.error('Error posting comment:', error);
        alert('Failed to post comment. Please try again.');
    } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = 'Post Comment';
    }
}

// Render comments
function renderComments(comments, posted = false) {
    const commentsList = document.getElementById('comments-list');
    if (!commentsList) return;

    if (!Array.isArray(comments) || (posted && comments.length === 0)) {
        const message = posted
            ? 'Comment posted. Reopen this skill to refresh the comments.'
            : 'Could not load comments. Reopen this skill to try again.';
        commentsList.innerHTML = `<div class="no-comments" role="status">${message}</div>`;
        return;
    }

    if (comments.length === 0 && communityView.commentCount !== 0) {
        commentsList.innerHTML = '<div class="no-comments" role="status">No comments returned. Reopen this skill to refresh.</div>';
        return;
    }

    if (comments.length === 0) {
        commentsList.innerHTML = '<div class="no-comments">No comments yet. Be the first to share your thoughts!</div>';
        return;
    }

    commentsList.innerHTML = comments.map(comment => {
        const date = new Date(comment.created_at).toLocaleDateString();
        const ratingHtml = comment.rating ?
            `<span class="comment-rating">${'★'.repeat(comment.rating)}${'☆'.repeat(5 - comment.rating)}</span>` : '';

        return `
            <div class="comment-item">
                <div class="comment-header">
                    <span class="comment-author">${escapeHtml(comment.nickname)}</span>
                    ${ratingHtml}
                    <span class="comment-date">${date}</span>
                </div>
                <p class="comment-text">${escapeHtml(comment.content)}</p>
            </div>
        `;
    }).join('');
}

// Find similar skills based on tags and category
function findSimilarSkills(skill, limit = 4) {
    const tags = skill.g || [];
    const category = skill.c;

    // Featured cards can open before the search index supplies related skills.
    if (!state.index || (tags.length === 0 && !category)) return [];

    // Score each skill by similarity
    const scored = state.index.s
        .filter(s => s.i !== skill.i &&
            (!skill.canonical_id || s.canonical_id !== skill.canonical_id))
        .map(s => {
            let score = 0;
            const sTags = s.g || [];

            // Tag overlap
            const tagOverlap = tags.filter(t => sTags.includes(t)).length;
            score += tagOverlap * 2;

            // Same category
            if (category && s.c === category) score += 1;

            // Popularity can break ties, but cannot establish similarity.
            if (score > 0 && s.r > 0) score += 0.1;

            return { skill: s, score };
        })
        .filter(item => item.score > 0)
        .sort((a, b) => b.score - a.score);

    // Full search keeps source copies. As in search results, keep the best
    // matching source per independent skill before applying the display cap.
    const seen = new Set();
    const suggestions = [];
    for (const { skill: candidate } of scored) {
        if (suggestions.length >= limit) break;
        const key = candidate.canonical_id || `${candidate.i}|${candidate.b || 'main'}`;
        if (seen.has(key)) continue;
        seen.add(key);
        suggestions.push(candidate);
    }
    return suggestions;
}

// Copy install command
function copyInstall(event, install) {
    event.stopPropagation();
    install = install || event.currentTarget.getAttribute('data-install');
    const branch = event.currentTarget.getAttribute('data-branch') || 'main';
    const cmd = getInstallCommand(install, branch);
    if (cmd) return writeInstallCommand(event.currentTarget, cmd);
}

// parseSkillSource, getGitHubUrl and getInstallCommand live in skill-source.js

function escapeHtml(text) {
    if (!text) return '';
    return String(text).replace(/[&<>\x22\x27]/g, ch => {
        if (ch === '&') return '&amp;';
        if (ch === '<') return '&lt;';
        if (ch === '>') return '&gt;';
        if (ch === '\x22') return '&quot;';
        return '&#39;';
    });
}

// Debounce
function debounce(func, wait) {
    let timeout;
    function debounced(...args) {
        clearTimeout(timeout);
        timeout = setTimeout(() => {
            timeout = undefined;
            func.apply(this, args);
        }, wait);
    }
    debounced.cancel = () => {
        if (timeout === undefined) return false;
        clearTimeout(timeout);
        timeout = undefined;
        return true;
    };
    return debounced;
}
