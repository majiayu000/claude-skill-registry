"""Offline single-flight authentication checks with a synthetic Supabase adapter."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_community_authentication_is_shared_between_startup_and_detail_reads():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('docs/js/supabase-client.js', 'utf8');

async function run(mode) {
    const sessions = [];
    let signIns = 0;
    const rpcCalls = [];
    const events = new Map();
    const storage = new Map([['deviceId', 'device_fixture']]);
    const session = mode === 'existing' ? { user: { id: 'existing_fixture' } } : null;
    const auth = {
        getSession: () => new Promise(resolve => sessions.push(resolve)),
        signInAnonymously: async () => {
            signIns++;
            return mode === 'fallback'
                ? { data: null, error: { message: 'offline fixture' } }
                : { data: { user: { id: 'anon_fixture_' + signIns } }, error: null };
        },
        onAuthStateChange() {},
    };
    const context = vm.createContext({
        supabase: {
            createClient: () => ({
                auth,
                rpc: async (name, params) => {
                    rpcCalls.push([name, params.p_skill_install]);
                    return { data: { likes_count: 0 }, error: null };
                },
            }),
        },
        window: {},
        document: { addEventListener: (name, fn) => events.set(name, fn) },
        localStorage: {
            getItem: key => storage.get(key) ?? null,
            setItem: (key, value) => storage.set(key, value),
        },
        console: { log() {}, warn() {}, error() {} },
        setTimeout() {},
    });
    vm.runInContext(source, context);
    const db = context.window.SkillsDB;

    // The actual startup handler and a detail read overlap normal initAuth calls.
    const startup = events.get('DOMContentLoaded')();
    const stats = db.getSkillStats('fixture/skill', { reportFailure: true });
    const first = db.initAuth();
    const second = db.initAuth();
    const sessionCalls = sessions.length;
    for (const resolve of sessions) resolve({ data: { session } });
    const [, result, user1, user2] = await Promise.all([startup, stats, first, second]);

    const expectedUser = mode === 'existing' ? 'existing_fixture'
        : mode === 'fallback' ? 'device_fixture' : 'anon_fixture_1';
    assert.equal(sessionCalls, 1, 'concurrent callers should share a session check');
    assert.equal(signIns, mode === 'existing' ? 0 : 1);
    assert.equal(user1.id, expectedUser);
    assert.equal(user2.id, expectedUser);
    assert.equal(db.getUserId(), expectedUser);
    assert.equal(result.likes_count, 0);
    assert.deepEqual(rpcCalls, [['get_skill_stats', 'fixture/skill']]);

    // Later calls still use the established result.
    assert.equal((await db.initAuth()).id, expectedUser);
    assert.equal(sessions.length, 1);
}

(async () => {
    for (const mode of ['anonymous', 'existing', 'fallback']) await run(mode);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
