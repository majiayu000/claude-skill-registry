#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Sync main repo from core + data (merge artifact).

Usage:
  scripts/sync_main_repo.sh --core <core_dir> --data <data_dir> --main <main_dir> [--no-rebuild] [--skills-mirror | --no-skills-mirror]

Options:
  --no-skills-mirror  Default: build artifacts directly from <data_dir>, leaving
                      frozen pointers in <main_dir>/skills untouched.
                      Rebuild steps may prune orphan metadata.json in <data_dir>.
  --skills-mirror     Opt in to replacing <main_dir>/skills with the data archive,
                      including deleting or overwriting any frozen pointers.
                      Use only for a separate archive-mirror output directory.
  If both mirror flags are provided, the last one takes effect.

Example:
  scripts/sync_main_repo.sh \
    --core ../claude-skill-registry-core \
    --data ../claude-skill-registry-data \
    --main ../claude-skill-registry
EOF
}

core_dir=""
data_dir=""
main_dir=""
rebuild=1
mirror_skills=0
security_report_path=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --core) core_dir="$2"; shift 2;;
    --data) data_dir="$2"; shift 2;;
    --main) main_dir="$2"; shift 2;;
    --no-rebuild) rebuild=0; shift;;
    --skills-mirror) mirror_skills=1; shift;;
    --no-skills-mirror) mirror_skills=0; shift;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown arg: $1"; usage; exit 2;;
  esac
done

if [[ -z "$core_dir" || -z "$data_dir" || -z "$main_dir" ]]; then
  usage
  exit 2
fi

core_dir="$(cd "$core_dir" && pwd)"
data_dir="$(cd "$data_dir" && pwd)"
main_dir="$(cd "$main_dir" && pwd)"
cd "$main_dir"

timestamp() {
  date -u +"%Y-%m-%dT%H:%M:%SZ"
}

log() {
  printf '[%s] %s\n' "$(timestamp)" "$*"
}

start_group() {
  local label="$1"
  if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
    printf '::group::%s\n' "$label"
  fi
  log "START: $label"
}

end_group() {
  local label="$1"
  local status="$2"
  local elapsed="$3"
  log "END: $label status=$status elapsed=${elapsed}s"
  if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
    printf '::endgroup::\n'
  fi
}

run_step() {
  local label="$1"
  shift
  local started="$SECONDS"
  local status
  start_group "$label"
  set +e
  "$@"
  status="$?"
  set -e
  end_group "$label" "$status" "$((SECONDS - started))"
  return "$status"
}

cleanup() {
  if [[ -n "$security_report_path" && -f "$security_report_path" ]]; then
    rm -f "$security_report_path"
  fi
}
trap cleanup EXIT

remove_local_artifacts_under() {
  local root="$1"
  [[ -d "$root" ]] || return 0
  rm -rf \
    "$root/.ruff_cache" \
    "$root/.pytest_cache" \
    "$root/.mypy_cache" \
    "$root/.venv" \
    "$root/node_modules" \
    "$root/metadata-compliance-report.json" \
    "$root/THIRD_PARTY_NOTICES.generated.md" \
    "$root/THIRD_PARTY_NOTICES.generated.d"
  find "$root" \
    \( -path "$root/.git" -o -path "$root/skills" \) -prune \
    -o -name '__pycache__' -type d -prune -exec rm -rf {} +
  find "$root" \
    \( -path "$root/.git" -o -path "$root/skills" \) -prune \
    -o \( -name '*.pyc' -o -name '.DS_Store' \) -type f -exec rm -f {} +
}

sync_core_to_main() {
  # Keep main-owned workflows, their security tests, and routing docs/templates stable.
  # Mirroring a new workflow file from core requires token workflow scope in the
  # publish repo and breaks scheduled publish.
  # docs/categories/ is ignored in core and generated in main. Keep main's
  # previous parts through the mirror so the rebuild can carry forward the
  # updated_at of unchanged parts instead of rewriting every part.
  rsync -a --delete \
    --exclude '.git' \
    --exclude '.gitignore' \
    --exclude 'README.md' \
    --exclude '/docs/categories' \
    --exclude 'skills' \
    --exclude 'skills/**' \
    --exclude '.github/ISSUE_TEMPLATE' \
    --exclude '.github/ISSUE_TEMPLATE/**' \
    --exclude '.github/PULL_REQUEST_TEMPLATE.md' \
    --exclude '.github/workflows/*.yml' \
    --exclude '.github/workflows/*.yaml' \
    --exclude 'tests/test_publish_from_core_workflow.py' \
    --exclude '.ruff_cache' \
    --exclude '.pytest_cache' \
    --exclude '.mypy_cache' \
    --exclude '.venv' \
    --exclude 'node_modules' \
    --exclude '__pycache__' \
    --exclude '*/__pycache__' \
    --exclude '*.pyc' \
    --exclude '.DS_Store' \
    --exclude 'metadata-compliance-report.json' \
    --exclude 'THIRD_PARTY_NOTICES.generated.md' \
    --exclude 'THIRD_PARTY_NOTICES.generated.d' \
    "$core_dir/" "$main_dir/"
  remove_local_artifacts_under "$main_dir"
}

sync_data_to_main() {
  mkdir -p "$main_dir/skills"
  rsync -a --delete \
    --exclude '.git' \
    --exclude '.ruff_cache' \
    --exclude '.pytest_cache' \
    --exclude '__pycache__' \
    --exclude '*/__pycache__' \
    --exclude '*.pyc' \
    "$data_dir/" "$main_dir/skills/"
  remove_local_artifacts_under "$main_dir/skills"
}

run_step "Sync core -> main (excluding skills and local caches)" sync_core_to_main
if [[ "$mirror_skills" -eq 1 ]]; then
  run_step "Sync data -> main/skills" sync_data_to_main
  archive_dir="$main_dir/skills"
else
  log "Skipping data -> main/skills mirror; building from $data_dir"
  # main/skills contains frozen legacy URL pointers. The core rsync excludes
  # this tree; leave it untouched even when it is absent from sparse checkout.
  archive_dir="$data_dir"
fi

if [[ "$rebuild" -eq 1 ]]; then
  run_step "Rebuild registry shards and category indexes" python "$main_dir/scripts/rebuild_registry.py" \
    --skills-dir "$archive_dir" \
    --registry "$main_dir/registry.json" \
    --categories-dir "$main_dir/docs/categories" \
    --compat-manifest-pointer

  run_step "Build registry summary" python "$main_dir/scripts/build_registry_summary.py" \
    --registry "$main_dir/registry.json" \
    --plugins "$main_dir/sources/plugins.json" \
    --output "$main_dir/registry_summary.json"

  security_report_path="$(mktemp)"
  mkdir -p "$main_dir/docs"
  run_step "Generate required security evidence" python "$main_dir/scripts/security_scanner.py" \
    "$archive_dir" \
    --quiet \
    --progress-interval 10000 \
    --report-only \
    --output "$security_report_path"

  run_step "Build search and signal indexes" python "$main_dir/scripts/build_search_index.py" \
    --skills-dir "$archive_dir" \
    --output "$main_dir/docs" \
    --security-report "$security_report_path"

  # --archive writes category READMEs; only the publishing mirror is writable.
  # --archive-source only reads bytes to validate pins, including in no-mirror mode.
  page_args=(--catalog "$main_dir/docs/page-catalog.json")
  if [[ "$mirror_skills" -eq 1 ]]; then
    page_args+=(--archive "$archive_dir")
  fi
  page_args+=(--output "$main_dir/docs" --archive-source "$archive_dir")
  # Core's build-index workflow maintains the pin cache; guides without a pin
  # keep the source-path install only.
  if [[ -f "$main_dir/install-pins.json" ]]; then
    page_args+=(--install-pins "$main_dir/install-pins.json")
  fi
  if [[ -f "$main_dir/skill-content-history.json" ]]; then
    page_args+=(--content-history "$main_dir/skill-content-history.json")
  fi
  run_step "Build static featured skill pages" python "$main_dir/scripts/build_static_skill_pages.py" "${page_args[@]}"
  run_step "Remove temporary guide catalog" rm "$main_dir/docs/page-catalog.json"
  rm -f "$security_report_path"
  security_report_path=""

  run_step "Check published categories are canonical" python "$main_dir/scripts/check_canonical_categories.py" \
    --skills-dir "$archive_dir" \
    --registry-shards "$main_dir/registry-shards" \
    --docs-dir "$main_dir/docs"

  run_step "Check generated artifact sizes" python "$main_dir/scripts/check_generated_file_sizes.py" \
    --root "$main_dir" \
    --include registry.json \
    --include registry-shards \
    --include docs

  run_step "Check category artifacts" python "$main_dir/scripts/check_category_artifacts.py" \
    --categories-dir "$main_dir/docs/categories"

  run_step "Validate static artifact API v1" python "$main_dir/scripts/check_artifact_api.py" \
    --root "$main_dir" \
    --docs-dir "$main_dir/docs"
fi

run_step "Generate third-party notices (advisory full-archive metadata scan)" python "$main_dir/scripts/check_metadata_compliance.py" \
  --skills-dir "$archive_dir" \
  --metadata-schema "$main_dir/schema/metadata.schema.json" \
  --notices "$main_dir/THIRD_PARTY_NOTICES.md" \
  --report-only

run_step "Check published notice sizes" python "$main_dir/scripts/check_generated_file_sizes.py" \
  --root "$main_dir" \
  --include THIRD_PARTY_NOTICES.md \
  --include THIRD_PARTY_NOTICES.d

log "Done."
