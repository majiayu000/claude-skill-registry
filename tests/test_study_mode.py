import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_node(script: str) -> dict:
    completed = subprocess.run(
        ["node", "-e", script],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


def test_study_recorder_requires_consent_and_excludes_raw_search_text():
    result = run_node(
        r"""
const assert = require('assert');
const study = require('./docs/js/study-mode.js');
const values = new Map();
const storage = {
  getItem: key => values.get(key) || null,
  setItem: (key, value) => values.set(key, value),
  removeItem: key => values.delete(key)
};
let currentTime = 1000;
const recorder = study.createRecorder({
  storage,
  now: () => currentTime,
  isoNow: () => `time-${currentTime}`,
  makeId: () => 'participant-session'
});

assert.strictEqual(recorder.track('search_submitted', {}), false);
assert.strictEqual(study.normalizeCohort('2026Q3'), '2026q3');
recorder.start('alice@example.com');
assert.strictEqual(recorder.isActive(), true);
assert.strictEqual(recorder.track('unknown_event', {}), false);
assert.strictEqual(recorder.track('search_submitted', {
  query_length_bucket: study.bucketQueryLength('private search text'),
  result_count_bucket: study.bucketResultCount(42),
  source: 'enter',
  query_text: 'private search text'
}), true);
currentTime = 2500;
assert.strictEqual(recorder.track('skill_detail_opened', {
  skill_install: 'owner/repo/path',
  source_view: 'search',
  referrer: 'https://private.example'
}), true);

const summary = recorder.finish();
assert.strictEqual(summary.active, false);
assert.strictEqual(summary.started_ms, undefined);
assert.strictEqual(summary.cohort, '');
assert.strictEqual(summary.events[0].elapsed_ms, 0);
assert.strictEqual(summary.events[1].elapsed_ms, 1500);
assert.strictEqual(summary.events[0].details.query_text, undefined);
assert.strictEqual(summary.events[1].details.referrer, undefined);
assert.strictEqual(JSON.stringify(summary).includes('private search text'), false);
assert.strictEqual(recorder.track('github_opened', {}), false);
console.log(JSON.stringify(summary));
"""
    )

    assert result["schema_version"] == 1
    assert [event["name"] for event in result["events"]] == [
        "search_submitted",
        "skill_detail_opened",
    ]


def test_study_mode_is_query_gated_and_has_no_network_sender():
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    source = (ROOT / "docs" / "js" / "study-mode.js").read_text(encoding="utf-8")

    assert '<script defer src="js/study-mode.js"></script>' in html
    assert 'id="study-panel"' in html
    assert "params.get('study') !== '1'" in source
    assert "fetch(" not in source
    assert "XMLHttpRequest" not in source
    assert "query_text" not in source
    assert "userAgent" not in source
    assert "document.referrer" not in source


def test_browser_study_tracks_automatic_search_and_random_without_plugin_misattribution():
    result = run_node(
        r"""
const assert = require('assert');

function makeClassList(initial = []) {
  const values = new Set(initial);
  return {
    add: value => values.add(value),
    remove: value => values.delete(value),
    contains: value => values.has(value)
  };
}

function makeControl(id, classes = []) {
  const listeners = {};
  return {
    id,
    disabled: false,
    textContent: '',
    classList: makeClassList(classes),
    addEventListener(type, handler) { listeners[type] = handler; },
    listeners
  };
}

const controls = {
  'study-panel': makeControl('study-panel', ['hidden']),
  'study-start': makeControl('study-start'),
  'study-finish': makeControl('study-finish'),
  'study-download': makeControl('study-download'),
  'study-status': makeControl('study-status'),
  'result-count': makeControl('result-count'),
  'search-results': makeControl('search-results'),
  'skill-modal': makeControl('skill-modal', ['hidden'])
};
let searchResultCount = 42;
controls['result-count'].textContent = '42 results';

const documentHandlers = {};
let modalCopyButton = null;
const fakeDocument = {
  activeElement: { id: '' },
  getElementById: id => controls[id] || null,
  querySelector(selector) {
    if (selector === '.nav-tab.active') return { dataset: { view: 'featured' } };
    if (selector === '#modal-body .install-cmd .copy-btn') return modalCopyButton;
    return null;
  },
  addEventListener(type, handler) {
    documentHandlers[type] = handler;
  },
  createElement() { return { click() {} }; }
};

const stored = new Map();
let resolveClipboard;
let nextTimerId = 1;
const timers = new Map();
const fakeWindow = {
  document: fakeDocument,
  getSearchResultCount: () => searchResultCount,
  location: { search: '?study=1&cohort=2026q3' },
  sessionStorage: {
    getItem: key => stored.get(key) || null,
    setItem: (key, value) => stored.set(key, value),
    removeItem: key => stored.delete(key)
  },
  crypto: { randomUUID: () => 'browser-session' },
  navigator: {
    clipboard: {
      writeText: () => new Promise(resolve => { resolveClipboard = resolve; })
    }
  },
  setTimeout(handler, delay) {
    const id = nextTimerId++;
    timers.set(id, { handler, delay, cancelled: false });
    return id;
  },
  clearTimeout(id) {
    if (timers.has(id)) timers.get(id).cancelled = true;
  }
};
global.window = fakeWindow;

function flushTimers() {
  const queued = [...timers.values()].sort((a, b) => a.delay - b.delay);
  timers.clear();
  queued.forEach(timer => {
    if (!timer.cancelled) timer.handler();
  });
}

const study = require('./docs/js/study-mode.js');
fakeWindow.showSkillDetail = card => {
  const { install, branch } = card.dataset;
  // A successful render replaces the modal contents. A lookup miss keeps the old nodes.
  if (install === 'owner/unavailable' || branch === 'missing') return;
  modalCopyButton = card.noCommand ? null : {
    getAttribute: name => (name === 'data-install' ? install : null)
  };
};
const heart = {
  dataset: { install: 'owner/favorite' },
  classList: makeClassList(),
  getAttribute: key => key === 'data-install' ? heart.dataset.install : null,
  closest: selector => ['.favorite-btn', '[data-install]'].includes(selector) ? heart : null
};
fakeWindow.toggleFavorite = event => {
  const classes = event.currentTarget.classList;
  if (classes.contains('active')) classes.remove('active');
  else classes.add('active');
};
documentHandlers.DOMContentLoaded();

const searchTarget = { id: 'search-input', value: 'before consent' };
documentHandlers.input({ target: searchTarget });
controls['study-start'].listeners.click();
flushTimers();
assert.strictEqual(controls['study-download'].disabled, true);

searchTarget.value = 'security';
documentHandlers.input({ target: searchTarget });
flushTimers();
documentHandlers.keydown({ key: 'Enter', target: searchTarget });
flushTimers();

fakeWindow.showSkillDetail({ dataset: { install: 'owner/unavailable' } });

const randomTarget = {
  closest: selector => selector === '#random-btn' ? randomTarget : null
};
documentHandlers.click({ target: randomTarget });
flushTimers();
fakeWindow.showSkillDetail({ dataset: { install: 'owner/ordinary-skill' } });

documentHandlers.keydown({ key: 'r', target: { id: '' } });
fakeWindow.showSkillDetail({ dataset: { install: 'owner/keyboard-random-skill' } });
flushTimers();

documentHandlers.click({ target: randomTarget });
fakeWindow.showSkillDetail({ dataset: { install: 'owner/random-skill' } });
flushTimers();
assert.strictEqual(modalCopyButton.getAttribute('data-install'), 'owner/random-skill');

const modalCopyTarget = {
  closest(selector) {
    if (selector === '.copy-btn') return modalCopyTarget;
    return null;
  }
};
documentHandlers.click({ target: modalCopyTarget });

const modalGitHubTarget = {
  closest: selector => selector === '#modal-body a[href*="github.com/"]'
    ? modalGitHubTarget
    : null
};
documentHandlers.click({ target: modalGitHubTarget });

const pluginCard = {};
const pluginCopyTarget = {
  closest(selector) {
    if (selector === '.copy-btn') return pluginCopyTarget;
    if (selector === '.plugin-card') return pluginCard;
    return null;
  }
};
documentHandlers.click({ target: pluginCopyTarget });

(async () => {
  const finishPromise = controls['study-finish'].listeners.click();
  assert.strictEqual(controls['study-download'].disabled, false);
  resolveClipboard();
  await finishPromise;
  const summary = study.recorder.summary();
  assert.strictEqual(summary.cohort, '2026q3');
  assert.deepStrictEqual(summary.events.map(event => event.name), [
    'search_submitted',
    'skill_detail_opened',
    'skill_detail_opened',
    'skill_detail_opened',
    'install_copy_clicked',
    'github_opened'
  ]);
  assert.strictEqual(summary.events[0].details.source, 'input');
  assert.deepStrictEqual(summary.events.slice(1).map(event => event.details.skill_install), [
    'owner/ordinary-skill',
    'owner/keyboard-random-skill',
    'owner/random-skill',
    'owner/random-skill',
    'owner/random-skill'
  ]);
  assert.notStrictEqual(summary.events[1].details.source_view, 'random');
  assert.strictEqual(summary.events[2].details.source_view, 'random');
  assert.strictEqual(summary.events[3].details.source_view, 'random');

  controls['study-start'].listeners.click();
  let completeSearch;
  const searchCompletion = new Promise(resolve => { completeSearch = resolve; });
  fakeWindow.waitForSearchCompletion = () => searchCompletion;
  searchResultCount = 0;
  controls['result-count'].textContent = '0 results in highlighted index';
  searchTarget.value = 'old';
  documentHandlers.input({ target: searchTarget });
  flushTimers();
  assert.strictEqual(study.recorder.summary().events.length, 0, 'wait for expanded results');
  searchTarget.value = 'falsify';
  documentHandlers.input({ target: searchTarget });
  flushTimers();
  searchResultCount = 8;
  controls['result-count'].textContent = '8 results';
  completeSearch(true);
  await Promise.resolve();
  const searchEvents = study.recorder.summary().events;
  assert.strictEqual(searchEvents.length, 1, 'discard replaced pending queries');
  assert.strictEqual(searchEvents[0].details.result_count_bucket, study.bucketResultCount(8));
  assert.strictEqual(searchEvents[0].details.query_length_bucket, study.bucketQueryLength('falsify'));

  // The UI formats counts with toLocaleString(); export the model's count
  // rather than parsing grouping characters or non-Latin numerals.
  fakeWindow.waitForSearchCompletion = () => Promise.resolve(true);
  for (const [count, label] of [[1234, '1.234'], [1234, '1\u202f234'],
                                [1234, '١٬٢٣٤'], [0, '٠']]) {
    searchResultCount = count;
    controls['result-count'].textContent = label + ' results';
    documentHandlers.input({ target: searchTarget });
    flushTimers();
    await Promise.resolve();
    const event = study.recorder.summary().events.at(-1);
    assert.strictEqual(event.details.result_count_bucket, count ? '101+' : '0', label);
  }

  // The page leaves its previous results on screen while the OS candidate
  // window is open. No provisional input or candidate-confirmation Enter
  // represents a new search, even after the normal debounce has elapsed.
  const beginComposition = () => documentHandlers.compositionstart?.({ target: searchTarget });
  const endComposition = () => documentHandlers.compositionend?.({ target: searchTarget });
  const eventCount = () => study.recorder.summary().events.length;
  const beforeIme = eventCount();
  beginComposition();
  searchTarget.value = 'pin';
  documentHandlers.input({ target: searchTarget, isComposing: true });
  documentHandlers.keydown({ key: 'Enter', target: searchTarget, isComposing: true });
  // The composition lifecycle also covers engines without per-event flags.
  documentHandlers.input({ target: searchTarget });
  documentHandlers.keydown({ key: 'Enter', target: searchTarget });
  flushTimers();
  await Promise.resolve();
  assert.strictEqual(eventCount(), beforeIme, 'do not export candidates with the previous result count');
  searchTarget.value = '拼音';
  endComposition();
  // Some engines send 229 after compositionend and omit the trailing input.
  documentHandlers.keydown({ key: 'Enter', keyCode: 229, target: searchTarget });
  searchResultCount = 8;
  flushTimers();
  await Promise.resolve();
  assert.strictEqual(eventCount(), beforeIme + 1);
  assert.deepStrictEqual(study.recorder.summary().events.at(-1).details, {
    query_length_bucket: '1-3', result_count_bucket: '1-10', source: 'input'
  });

  // An interrupted typing timer resumes on cancellation; a composition
  // canceled over an already recorded field produces no extra event.
  searchTarget.value = 'typed before';
  documentHandlers.input({ target: searchTarget });
  beginComposition();
  flushTimers();
  await Promise.resolve();
  assert.strictEqual(eventCount(), beforeIme + 1);
  endComposition();
  flushTimers();
  await Promise.resolve();
  assert.strictEqual(eventCount(), beforeIme + 2);
  beginComposition();
  endComposition();
  flushTimers();
  await Promise.resolve();
  assert.strictEqual(eventCount(), beforeIme + 2);
  const beforeInvalid = eventCount();

  // An incompatible/missing search script must not turn an unknown count into zero.
  const readCount = fakeWindow.getSearchResultCount;
  delete fakeWindow.getSearchResultCount;
  documentHandlers.input({ target: searchTarget });
  flushTimers();
  await Promise.resolve();
  assert.strictEqual(study.recorder.summary().events.length, beforeInvalid);
  fakeWindow.getSearchResultCount = readCount;

  fakeWindow.waitForSearchCompletion = () => Promise.resolve(false);
  searchTarget.value = 'failed search';
  documentHandlers.input({ target: searchTarget });
  flushTimers();
  await Promise.resolve();
  assert.strictEqual(study.recorder.summary().events.length, beforeInvalid, 'failed or abandoned loads are not successful search outcomes');
  // Two toggles before the next timer must keep their own outcomes and
  // remain on the correct sides of an intervening copy click.
  fakeWindow.showSkillDetail({ dataset: { install: 'owner/normal' } });
  const offset = study.recorder.summary().events.length;
  const toggle = () => {
    documentHandlers.click({ target: heart });
    fakeWindow.toggleFavorite({ currentTarget: heart });
  };
  toggle();
  documentHandlers.click({ target: modalCopyTarget });
  toggle();
  flushTimers();
  const changes = study.recorder.summary().events.slice(offset);
  assert.deepStrictEqual(changes.map(e => [e.name, e.details.skill_install, e.details.selected]), [
    ['favorite_toggled', 'owner/favorite', true],
    ['install_copy_clicked', 'owner/normal', undefined],
    ['favorite_toggled', 'owner/favorite', false]
  ]);

  // Reopening a real detail creates a new button, even for the same install.
  const first = study.recorder.summary().events.length;
  const normal = { dataset: { install: 'owner/normal' } };
  fakeWindow.showSkillDetail(normal);
  fakeWindow.showSkillDetail(normal);
  fakeWindow.showSkillDetail({ dataset: { ...normal.dataset, branch: 'missing' } });
  documentHandlers.click({ target: modalGitHubTarget });
  fakeWindow.showSkillDetail({ dataset: { install: 'owner/listed' }, noCommand: true });
  documentHandlers.click({ target: modalGitHubTarget });
  fakeWindow.showSkillDetail({ dataset: { install: 'owner/manual' }, noCommand: true });
  documentHandlers.click({ target: modalGitHubTarget });
  fakeWindow.showSkillDetail(normal);
  documentHandlers.click({ target: modalGitHubTarget });
  const transitions = study.recorder.summary().events.slice(first);
  assert.deepStrictEqual(transitions.map(e => [e.name, e.details.skill_install]), [
    ['skill_detail_opened', 'owner/normal'],
    ['skill_detail_opened', 'owner/normal'],
    ['github_opened', 'owner/normal'],
    ['github_opened', ''],
    ['github_opened', ''],
    ['skill_detail_opened', 'owner/normal'],
    ['github_opened', 'owner/normal']
  ]);
  // Start remains available while Finish & copy is waiting for the browser.
  // Even repeated mock session IDs must not let an old result change the status.
  const copies = [];
  fakeWindow.navigator.clipboard.writeText = text => new Promise((resolve, reject) => {
    copies.push({ text, resolve, reject });
  });
  const status = controls['study-status'];
  study.track('full_search_requested');
  const old = controls['study-finish'].listeners.click();
  controls['study-start'].listeners.click();
  const recording = status.textContent;
  copies[0].resolve();
  await old;
  assert.strictEqual(status.textContent, recording);
  assert.strictEqual(study.isActive(), true);
  assert.strictEqual(controls['study-download'].disabled, true);

  const previous = controls['study-finish'].listeners.click();
  controls['study-start'].listeners.click();
  const latest = controls['study-finish'].listeners.click();
  copies[2].resolve();
  await latest;
  assert.strictEqual(status.textContent, 'Study finished. Summary copied to the clipboard.');
  copies[1].reject(new Error('Delayed rejection'));
  await previous;
  assert.strictEqual(status.textContent, 'Study finished. Summary copied to the clipboard.');
  assert.strictEqual(controls['study-download'].disabled, false);
  assert.strictEqual(copies.length, 3);
  assert.strictEqual(JSON.parse(copies[0].text).events.length > 0, true);
  assert.strictEqual(JSON.parse(copies[2].text).events.length, 0);

  // A full sessionStorage must not strand the current recording behind disabled export controls.
  controls['study-start'].listeners.click();
  let attemptedWrites = 0;
  fakeWindow.sessionStorage.setItem = () => { attemptedWrites++; throw Error('quota exceeded'); };
  study.track('full_search_requested');
  assert.match(status.textContent, /export before leaving/i);
  assert.strictEqual(stored.size, 0, 'discard the now-stale active snapshot');
  study.track('install_copy_clicked', { skill_install: 'owner/example' });
  const quotaFinish = controls['study-finish'].listeners.click();
  assert.strictEqual(controls['study-download'].disabled, false);
  assert.deepStrictEqual(JSON.parse(copies.at(-1).text).events.map(e => e.name),
    ['full_search_requested', 'install_copy_clicked']);
  assert.strictEqual(JSON.parse(copies.at(-1).text).active, false);
  copies.at(-1).resolve();
  await quotaFinish;
  assert.match(status.textContent, /copied to the clipboard/i);
  assert.match(status.textContent, /export before leaving/i);
  assert.strictEqual(attemptedWrites, 1);

  console.log(JSON.stringify(summary));
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
"""
    )

    assert result["active"] is False
