"""Check exact upstream source-link casing without opening GitHub or installing skills."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_source_links_preserve_exact_skill_filename_casing():
    result = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ctx = vm.createContext({});
vm.runInContext(fs.readFileSync('docs/js/skill-source.js', 'utf8'), ctx);
const base = 'https://github.com/fixture/repo/blob/';

const explicit = [
    ['fixture/repo/skill.md', 'main', base + 'main/skill.md', "npx skills add 'fixture/repo#main'"],
    ['fixture/repo/skills/demo/Skill.MD', 'release/v2', base + 'release%2Fv2/skills/demo/Skill.MD',
        "npx skills add 'fixture/repo/skills/demo#release%2Fv2'"],
    ['fixture/repo/测试 组/sKiLl.mD/', 'feature/demo',
        base + 'feature%2Fdemo/%E6%B5%8B%E8%AF%95%20%E7%BB%84/sKiLl.mD',
        "npx skills add 'fixture/repo/测试 组#feature%2Fdemo'"],
];
for (const [install, branch, url, command] of explicit) {
    assert.equal(ctx.getGitHubUrl(install, branch), url);
    assert.equal(ctx.getInstallCommand(install, branch), command);
}

// Plain directory aliases and canonical generated archive names retain the
// historical uppercase filename. Install commands still identify directories.
assert.equal(ctx.getGitHubUrl('fixture/repo', 'main'), base + 'main/SKILL.md');
assert.equal(ctx.getGitHubUrl('fixture/repo/skills/demo', 'main'), base + 'main/skills/demo/SKILL.md');
assert.equal(ctx.getGitHubUrl('fixture/repo/skills/demo/SKILL.md', 'main'), base + 'main/skills/demo/SKILL.md');
assert.equal(ctx.getInstallCommand('fixture/repo/skills/demo/SKILL.md', 'main'),
    "npx skills add 'fixture/repo/skills/demo#main'");
assert.equal(ctx.getGitHubUrl('local/development/demo'),
    'https://github.com/majiayu000/claude-skill-registry/blob/main/skills/development/demo/SKILL.md');
assert.equal(ctx.getInstallCommand('local/development/demo'), '');
"""], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
