# Claude Skills Registry

Find a skill for your next coding task. Search community skills, inspect the original source, and install only what you need.

**[Search skills →](https://majiayu000.github.io/claude-skill-registry/)** · [Browse by category](https://majiayu000.github.io/claude-skill-registry/skills/) · [Browse the archive on GitHub](https://github.com/majiayu000/claude-skill-registry-data/tree/main) · [Install your first skill](https://majiayu000.github.io/claude-skill-registry/choose-a-skill.html)

<p align="center">
  <img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fmajiayu000.github.io%2Fclaude-skill-registry%2Fstats.json&query=%24.archive_skill_md_count_raw&label=SKILL.md%20files%20(raw)&color=blueviolet&style=flat-square" alt="SKILL.md files (raw)">
  <img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fmajiayu000.github.io%2Fclaude-skill-registry%2Fstats.json&query=%24.independent_skill_count&label=Independent%20skills&color=purple&style=flat-square" alt="Independent skills">
  <img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fmajiayu000.github.io%2Fclaude-skill-registry%2Fstats.json&query=%24.total_plugins&label=Plugins&color=1f6feb&style=flat-square" alt="Plugins">
  <img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fmajiayu000.github.io%2Fclaude-skill-registry%2Fstats.json&query=%24.updated_at&label=Updated%20UTC&color=2ea043&style=flat-square" alt="Updated UTC">
  <img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="License">
  <a href="https://majiayu000.github.io/claude-skill-registry/"><img src="https://img.shields.io/badge/Web-Search-blue?style=flat-square" alt="Web Search"></a>
</p>

## Start with one task

1. **Search for the job** — code review, testing, PDF processing, design, or another task you do repeatedly.
2. **Open a skill's guide** — check the original repository, instructions, license, and available registry signals.
3. **Install its exact directory** — follow the guide's command or source instructions. Try it on one project before expanding.

For a worked example, follow the **[code review setup guide](https://majiayu000.github.io/claude-skill-registry/guides/code-review.html)**, from choosing a skill to running a first review and removing it.

The catalog includes skills from many authors. A listing or scan result is not a safety guarantee; review the source and its license before installing. You do not need to clone this archive to use a skill.

Found something useful? **[Star the catalog](https://github.com/majiayu000/claude-skill-registry)** to find it again, or [suggest a missing skill](https://github.com/majiayu000/claude-skill-registry-core/issues/new).

## What the counts mean

Copies with the same normalized name and exact Markdown-body fingerprint count as one independent skill. Sources without a fingerprint count separately by installation path and branch. The badges show the latest published counts.

The maintainer of this mirror is not necessarily the skill author. Follow the original source or the archive metadata's `author`, `source_url`, `license`, and `permission_note`. See [how to trace an archived skill](https://github.com/majiayu000/claude-skill-registry-data#trace-an-archived-skill).

For maintained task bundles, see [Spellbook](https://github.com/majiayu000/spellbook#quick-start). For programmatic access, see [Direct API](#option-3-direct-api).

## Highlights

- **Skill Index** - Independent skills (see badge for live count), with matching source copies linked in each detail view
- **Rich Categories** - Development, Testing, DevOps, Design, and more
- **Daily Updates** - Automated crawling/validation by core scheduled workflows
- **Quality Indexed** - Metadata, descriptions, and star counts
- **Lightweight Search** - Gzip-compressed index for fast client-side search

## Generated Mirror Notice

This repository is the merged publish artifact for browsing and compatibility consumers. Source changes for discovery, download, security scanning, index generation, search, Pages, or publish orchestration belong in [`claude-skill-registry-core`](https://github.com/majiayu000/claude-skill-registry-core). Archived skill body and archive metadata issues belong in [`claude-skill-registry-data`](https://github.com/majiayu000/claude-skill-registry-data).

- **Do not submit normal source PRs here** unless the change is explicitly main-owned, such as publish workflow routing or mirror-only repository metadata.
- **Release status**: this mirror does not cut independent GitHub Releases for daily generated data. Use `provenance/merge-source.json`, `registry_summary.json`, and the generated timestamps to identify the exact `core_sha` and `data_sha` behind an artifact.
- **Use issues here only for mirror artifact problems**, such as mismatched generated files, broken compatibility paths, or incorrect provenance after publish.

## Operational Ownership

- **Core**: source of truth for workflows, crawling, scanning, and index/site generation
- **Data**: canonical archived skill tree (`skills/**`)
- **Main**: publish artifact for merged browsing/compatibility consumers
- **Publish contract**: core dispatches main publish with pinned `core_sha` + `data_sha`
- **Non-goal for main**: main does not initiate canonical syncs, archive updates, or index generation

## Quick Start

### Option 1: Web Search

Visit [https://majiayu000.github.io/claude-skill-registry/](https://majiayu000.github.io/claude-skill-registry/)

For clone/update tips on large repositories, see [docs/FAST_CLONE.md](docs/FAST_CLONE.md).

### Option 2: CLI

After reviewing the skill's source, run the [Skills CLI](https://github.com/vercel-labs/skills)
from your project directory and select your coding agent when prompted:

```bash
npx skills add https://github.com/anthropics/skills/tree/main/skills/docx
```

The earlier `sk` CLI ([claude-skill-manager](https://github.com/majiayu000/claude-skill-manager)) is archived. Use the Skills CLI above instead.

### Option 3: Direct API

The public JSON surface is versioned in
[docs/artifact-api-contract.md](docs/artifact-api-contract.md). Use that
contract when integrating with pointer files, manifests, shards, gzip variants,
and deprecation markers. These are separate examples, not a script to run in full.
See [Search Index Schema](#search-index-schema) for which file to read.

```bash
# Startup search: a bounded selection with quality, security and install signals
curl https://majiayu000.github.io/claude-skill-registry/search-index-lite.json

# Full search: the pointer, its manifest and one example shard
curl https://majiayu000.github.io/claude-skill-registry/search-index.json
curl https://majiayu000.github.io/claude-skill-registry/search-index-manifest.json
curl https://majiayu000.github.io/claude-skill-registry/search-shards/part-000.json

# Optional signal overlays
curl https://majiayu000.github.io/claude-skill-registry/quality-index.json
curl https://majiayu000.github.io/claude-skill-registry/quality-index-manifest.json
curl https://majiayu000.github.io/claude-skill-registry/quality-shards/part-000.json
curl https://majiayu000.github.io/claude-skill-registry/security-index.json
curl https://majiayu000.github.io/claude-skill-registry/security-index-manifest.json
curl https://majiayu000.github.io/claude-skill-registry/security-shards/part-000.json
curl https://majiayu000.github.io/claude-skill-registry/ranking-index.json
curl https://majiayu000.github.io/claude-skill-registry/ranking-index-manifest.json
curl https://majiayu000.github.io/claude-skill-registry/ranking-shards/part-000.json

# Lightweight registry summary (counts only)
curl https://raw.githubusercontent.com/majiayu000/claude-skill-registry-core/main/registry_summary.json

# Full registry manifest and shards (merged publish artifact)
curl https://raw.githubusercontent.com/majiayu000/claude-skill-registry/main/registry-manifest.json
curl https://raw.githubusercontent.com/majiayu000/claude-skill-registry/main/registry-shards/00.json

# Compatibility registry pointer (merged publish artifact)
curl https://raw.githubusercontent.com/majiayu000/claude-skill-registry/main/registry.json

# Category manifest and bounded parts
curl https://majiayu000.github.io/claude-skill-registry/categories/index.json
curl https://majiayu000.github.io/claude-skill-registry/categories/development/manifest.json
curl https://majiayu000.github.io/claude-skill-registry/categories/development/part-000.json

# Legacy category pointer
curl https://majiayu000.github.io/claude-skill-registry/categories/development.json
```

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  Layer 1: Data Collection                                       │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │
│  │ GitHub Crawl │→ │ Download     │→ │ Security     │          │
│  │ (discover)   │  │ (sync)       │  │ (scanner)    │          │
│  └──────────────┘  └──────────────┘  └──────────────┘          │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│  Layer 2: Index Generation                                      │
│  ┌────────────────┐  ┌────────────────┐  ┌────────────────┐    │
│  │ search-index   │  │ categories/    │  │ featured.json  │    │
│  │ .json          │  │ *.json         │  │ (featured set) │    │
│  └────────────────┘  └────────────────┘  └────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│  Layer 3: Consumption                                           │
│  ┌────────────────┐  ┌────────────────┐  ┌────────────────┐    │
│  │ Web UI         │  │ Skills CLI     │  │ API            │    │
│  │ (GitHub Pages) │  │ (npx)          │  │ (JSON)         │    │
│  └────────────────┘  └────────────────┘  └────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

### Search Index Schema

These are static JSON files. For a quick preview, read
`search-index-lite.json` from Pages. Its `skills` array contains
`included_count` entries, which can be fewer than `total_count`. The lite
file is built for Pages and is not included in a checkout of this mirror.

For a complete search, follow `manifest` in `search-index.json` and read
each `shards[].path` relative to the Pages base URL. The pointer has no `s`
array. Its `total_count` (legacy alias `t`) counts source entries. For the
number of independent skills, use `independent_skill_count` in `stats.json`.

```typescript
// Selected fields in one search shard, not the pointer or the lite file
interface SearchShard {
  v: string;           // Build date
  count: number;       // Number of records in this shard (s.length)
  s: SkillMini[];
}

interface SkillMini {
  n: string;           // name
  d: string;           // description (truncated 80 chars)
  c: string;           // category code (dev, ops, sec, etc.)
  g: string[];         // tags (max 5)
  r: number;           // stars
  i: string;           // install path
}
```

---

## Directory Structure (Core)

```
claude-skill-registry-core/
├── registry.json           # Lightweight core registry metadata
├── docs/                   # GitHub Pages
│   ├── index.html          # Web search UI
│   ├── search-index-lite.json
│   ├── search-index.json   # Compatibility pointer to bounded shards
│   ├── search-index-manifest.json
│   ├── search-shards/      # Bounded full search index parts
│   ├── featured.json       # Featured skills snapshot
│   └── categories/         # Category manifests and bounded parts
├── sources/                # Data sources
│   ├── anthropic.json
│   ├── community.json
│   └── skillsmp.json
├── scripts/                # Build scripts
│   ├── build_search_index.py
│   ├── discover_by_topic.py
│   ├── security_scanner.py
│   └── ...
└── (no committed skills/)  # skills/** lives in registry-data; mounted in CI when needed
```

The merged `claude-skill-registry` publish artifact additionally contains
`registry-manifest.json` and `registry-shards/**`. Its [`skills/`](skills/)
directory preserves links for older GitHub URLs. Browse the
[current archive](https://github.com/majiayu000/claude-skill-registry-data/tree/main)
for newly added skills and their source metadata.

---

## Categories

Canonical category slugs, short codes, governance status, and heuristic keywords
live in `taxonomy/categories.yaml`. Pipeline scripts read that file instead of
keeping their own category lists. Legacy category names are diagnostic inputs
only; they are routed to review and are not accepted as publish categories.
The canonical category proposal is documented in
`docs/plan/canonical-taxonomy-proposal.md`, and the current target count report
is `docs/plan/canonical-category-target-counts.json`.
Validate the taxonomy itself with `python scripts/check_taxonomy_governance.py`.
To validate publish output against canonical categories, pass repeated
`--publish-category <slug>` values. To review category quality across the
archive before moving anything, run
`python scripts/audit_category_quality.py --skills-dir skills`.
The default audit uses metadata and paths for a fast full-archive pass; add
`--include-frontmatter` when checking frontmatter/category drift.
The audit also reports non-standard nested skill paths such as
`category/category/skill/SKILL.md`.
For those layout issues, use
`python scripts/normalize_skill_depth.py --skills-dir skills --json` to review
the exact move plan before applying it.
For semantic reclassification, generate a review-only migration plan with
`python scripts/plan_category_migration.py --skills-dir skills --output category-migration-plan.json`.
The plan records action, confidence, source categories, target category, keyword
signals, and reason for every proposed change; it does not move files.
For a bounded second-pass model review, set `MIMO_API_KEY` and run
`python scripts/review_category_plan_with_llm.py --plan category-migration-plan.json --output category-llm-review.json --checkpoint-jsonl category-llm-review.checkpoint.jsonl --resume`.
The default endpoint is `https://token-plan-sgp.xiaomimimo.com/v1` with
`mimo-v2.5-pro`. The default request uses `--thinking disabled` and
`--max-completion-tokens 1024` so the model output budget is reserved for the
required JSON; raise the token value for larger reviews, or pass
`--thinking default` when using a non-MiMo endpoint that does not accept the
provider-specific thinking field. The report remains review-only: it records
model category, confidence, decision, parse status, token/thinking policy, and
evidence without modifying the archive.
The checkpoint file is append-only JSONL, so interrupted long reviews can resume
without re-calling the model for completed candidates.

Category counts are published in `categories/index.json`; full category payloads
are available through `categories/<category>/manifest.json` and bounded
`part-*.json` files. The legacy `categories/<category>.json` URL is now a small
compatibility pointer. The publish path runs
`python scripts/check_category_artifacts.py --categories-dir docs/categories` so
legacy category files cannot silently grow back into large full-payload JSON.
Common category codes include:

| Category | Code | Description |
|----------|------|-------------|
| `development` | `dev` | Development tools, frameworks |
| `data` | `dat` | Data processing, analysis |
| `design` | `des` | UI/UX design, frontend |
| `testing` | `tst` | Testing, QA, automation |
| `devops` | `ops` | DevOps, CI/CD, infrastructure |
| `documents` | `doc` | Document creation (docx, pdf) |
| `productivity` | `pro` | Productivity and automation |
| `product` | `prd` | Product management |
| `security` | `sec` | Security, auditing |
| `marketing` | `mkt` | Marketing, content, SEO |

---

## Roadmap

### Current Status

- [x] **Independent skills:** tracked by badge (`independent_skill_count` from `stats.json`)
- [x] **Archive size:** tracked by badge (raw `SKILL.md` count from `stats.json`)
- [x] **Daily auto-update** via GitHub Actions
- [x] **Security scanning** for archived skills. For [Listed only](CONTRIBUTING.md#upstream-only-listings) entries, the registry checks metadata but does not download, scan, or test the skill itself.
- [x] **Skills CLI** installation guidance

### In Progress

- [x] **Lightweight search index** (gzip-compressed; see stats.json)
- [x] **Web search UI** (GitHub Pages)
- [x] **GitHub Pages deployment** (https://majiayu000.github.io/claude-skill-registry/)

### Planned

- [ ] **AI semantic search** (vector similarity)
- [ ] **Skill recommendations** (based on usage)
- [ ] **Version tracking** for skills
- [ ] **Skill quality scoring**
- [ ] **API rate limiting** and caching

---

## Contributing

### Add Your Skill

**Option 1: Submit via Issue**
1. Open an [issue](https://github.com/majiayu000/claude-skill-registry-core/issues/new)
2. Use the "Add Skill" template
3. Provide: repo URL, name, description, category

**Option 2: Submit via PR**
1. Fork `majiayu000/claude-skill-registry-core`
2. Add your skill to `sources/community.json`:

```json
{
  "name": "your-skill-name",
  "repo": "your-username/your-repo",
  "path": "optional/path/to/skill",
  "description": "What your skill does",
  "category": "development",
  "tags": ["testing", "automation"]
}
```

3. Submit a PR to `majiayu000/claude-skill-registry-core` (not `claude-skill-registry`, which is a generated publish artifact)

### Report Issues

We welcome feedback! Please open an issue for:
- **Bugs** - Search not working, incorrect data
- **Feature requests** - New categories, better search
- **UX improvements** - Web UI, CLI enhancements
- **Data quality** - Duplicate skills, wrong categories

👉 [Open an Issue](https://github.com/majiayu000/claude-skill-registry-core/issues/new)

### Contribute Code

```bash
# Clone the core repo (authoritative pipeline repo)
git clone --filter=blob:none --sparse https://github.com/majiayu000/claude-skill-registry-core.git
cd claude-skill-registry-core

# Pull only what you need (add more paths later as needed)
git sparse-checkout set --cone docs scripts sources schema

# Install dependencies
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt

# Build search index locally
python scripts/build_search_index.py --registry registry.json --output docs

# Test web UI
cd docs && python -m http.server 8000
# Visit http://localhost:8000
```

See `docs/FAST_CLONE.md` for more options (existing clones, getting full checkout, Windows notes).

## Support the registry

Found a skill you use every day? You can support my work on [Ko-fi](https://ko-fi.com/lifcc) or [Afdian](https://ifdian.net/a/lifcc). I keep the index up to date and check source links. Sponsorship never affects which skills appear or how they rank.

---

## The Agent Infra Stack

This project is one layer of an open-source stack for running coding agents (Claude Code, Codex) as serious infrastructure. Every piece works standalone; together they close the loop:

In this stack, the registry is the **Extend** layer — the front door where you discover skills. Scan third-party skills with `argus` before installing, and keep agents honest at runtime with `vibeguard`.

| Layer | Project | What it does |
|---|---|---|
| Extend | [claude-skill-registry](https://github.com/majiayu000/claude-skill-registry) **◀ you are here** | Discover and search community Claude Code skills |
| Extend | [spellbook](https://github.com/majiayu000/spellbook) | Cross-runtime skills for Claude Code, Codex, and multi-agent workflows |
| Trust | [argus](https://github.com/majiayu000/argus) | Static install-time scanner for supply-chain attacks (npm / PyPI / crates.io) |
| Trust | [vibeguard](https://github.com/majiayu000/vibeguard) | Rules, hooks, and guards against hallucinated or unverified agent changes |
| Remember | [remem](https://github.com/majiayu000/remem) | Local-first persistent memory for Claude Code and Codex sessions |
| Orchestrate | [harness](https://github.com/majiayu000/harness) | Rust agent orchestration platform — rules, skills, GC, observability |
| Route | [litellm-rs](https://github.com/majiayu000/litellm-rs) | High-performance Rust AI gateway — 100+ LLM APIs via OpenAI format |
| Keep | [fibo](https://github.com/majiayu000/fibo) | Session command center — monitor, recover, never lose agent work |

---

## Related Projects

| Project | Description |
|---------|-------------|
| [anthropics/skills](https://github.com/anthropics/skills) | Official Anthropic skills |
| [SkillsMP](https://skillsmp.com) | Web-based skill marketplace |
| [awesome-claude-skills](https://github.com/travisvn/awesome-claude-skills) | Curated skill list |

---

## License

MIT License applies to the registry code/pipeline only - see [LICENSE](LICENSE) for details.

## Third-Party License & Attribution

Third-party skills under `skills/**` keep their original licenses and copyright ownership.

- Repository-level MIT does **not** relicense third-party skill content.
- Every imported skill metadata file should include:
  - `author`
  - `source_url`
  - `license`
  - `copyright`
  - `permission_note`
  - `distribution` (`compatible` or `restricted`)
- `restricted` entries are not MIT-compatible by default and require explicit upstream permission before redistribution/use.
- Notices are generated by compliance checks into `THIRD_PARTY_NOTICES.md`.
- Metadata compliance runs in advisory mode by default to avoid blocking ingestion; strict blocking can be enabled when needed.

---

<p align="center">
  Thanks to everyone who builds and shares skills.
</p>

### Author requests

[Request removal or attribution corrections](https://github.com/majiayu000/claude-skill-registry-core/issues/new?template=removal-request.yml). [Read the removal procedure](REMOVAL.md). Skill guides use metadata and source links without reproducing instruction bodies.

---

## Related Tools from the Same Stack

If you run coding agents every day, these companion tools are maintained in the same ecosystem:

- **[Fibo](https://fibo.page/?utm_source=github&utm_medium=readme&utm_campaign=claude-skill-registry)** — Native macOS workbench for running parallel Claude Code & Codex sessions without losing context.
- **[Remem](https://github.com/majiayu000/remem?utm_source=github&utm_medium=readme&utm_campaign=claude-skill-registry)** — Local-first encrypted persistent memory across Claude Code and Codex sessions.
- **[ccstats](https://github.com/majiayu000/ccstats?utm_source=github&utm_medium=readme&utm_campaign=claude-skill-registry)** — Local-first CLI & desktop analytics for token usage and costs.
