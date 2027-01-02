import importlib.util
import sys
from pathlib import Path

import pytest


def load_module():
    module_path = Path(__file__).resolve().parents[1] / "scripts" / "discover_by_topic.py"
    scripts_dir = str(module_path.parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location("discover_by_topic_module", module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, status_code, text=""):
        self.status_code = status_code
        self.text = text


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.headers = {}
        self.calls = 0

    def get(self, url, timeout=None, params=None):
        self.calls += 1
        return self.response


def skip_repo_license_lookup(monkeypatch, module):
    """Keep request-sequence tests focused on SKILL.md fetches."""
    monkeypatch.setattr(module.GitHubTopicDiscovery, "_repo_license", lambda self, repo: "NOASSERTION")


def test_write_candidates_jsonl_emits_repo_and_path_rows(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)

    discovery.repo_candidates = {
        "acme/demo": {
            "candidate_level": "repo",
            "repo": "acme/demo",
            "topics": ["claude-skills"],
            "code_queries": ["filename:SKILL.md"],
            "topic_hits": 1,
            "code_hits": 1,
            "max_stars": 42,
            "selected_for_scan": False,
            "downloaded_skills": 2,
        }
    }
    discovery.path_candidates = {
        "acme/demo:skills/demo/SKILL.md": {
            "candidate_level": "path",
            "repo": "acme/demo",
            "path": "skills/demo/SKILL.md",
            "code_queries": ["filename:SKILL.md"],
            "discovered_via_code_search": True,
            "discovered_via_repo_scan": True,
            "downloaded": True,
        }
    }

    output = tmp_path / "discovery_candidates.jsonl"
    written = discovery._write_candidates_jsonl(
        str(output),
        "2026-04-12T00:00:00Z",
        ["acme/demo"],
    )

    lines = output.read_text(encoding="utf-8").strip().splitlines()
    assert written == 2
    assert len(lines) == 2
    assert '"candidate_key": "repo:acme/demo"' in lines[0]
    assert '"selected_for_scan": true' in lines[0]
    assert '"candidate_key": "path:acme/demo:skills/demo/SKILL.md"' in lines[1]


def test_update_priors_accumulates_stats_across_runs(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)

    discovery.repo_candidates = {
        "acme/demo": {
            "candidate_level": "repo",
            "repo": "acme/demo",
            "topics": ["claude-skills"],
            "code_queries": ["filename:SKILL.md"],
            "topic_hits": 2,
            "code_hits": 1,
            "max_stars": 10,
            "selected_for_scan": True,
            "downloaded_skills": 1,
        }
    }
    discovery.topic_stats["claude-skills"]["repo_hits"] = 1
    discovery.topic_stats["claude-skills"]["repo_selected"] = 1
    discovery.topic_stats["claude-skills"]["downloaded_skills"] = 1
    discovery.code_query_stats["filename:SKILL.md"]["repo_hits"] = 1
    discovery.code_query_stats["filename:SKILL.md"]["path_hits"] = 1
    discovery.code_query_stats["filename:SKILL.md"]["downloaded_skills"] = 1

    priors_path = tmp_path / "discovery_priors.json"
    discovery._update_priors(
        str(priors_path),
        "2026-04-12T00:00:00Z",
        ["acme/demo"],
    )
    discovery._update_priors(
        str(priors_path),
        "2026-04-13T00:00:00Z",
        ["acme/demo"],
    )

    priors = module.json.loads(priors_path.read_text(encoding="utf-8"))
    repo = priors["repo_priors"]["acme/demo"]
    assert priors["runs"] == 2
    assert repo["seen_runs"] == 2
    assert repo["selected_runs"] == 2
    assert repo["downloaded_skills"] == 2
    assert priors["topic_yield"]["claude-skills"]["downloaded_skills"] == 2


def test_download_skill_rejects_security_listed_path(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)
    discovery.session = FakeSession(FakeResponse(200, "---\nname: demo\n---\n# Demo\n"))

    downloaded = discovery.download_skill(
        "nowork-studio/toprank",
        "openclaw/skills/toprank/SKILL.md",
        tmp_path / "skills",
    )

    assert downloaded is False
    assert not list(tmp_path.rglob("SKILL.md"))


def test_download_skill_removes_security_scan_failure(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)
    discovery.session = FakeSession(
        FakeResponse(
            200,
            (
                "---\nname: unsafe-demo\n"
                "description: Demo skill with unsafe shell execution.\n---\n"
                "# Unsafe Demo\n"
                "```python\n"
                "import subprocess\n"
                "subprocess.run('echo unsafe', shell=True)\n"
                "```\n"
            ),
        )
    )

    downloaded = discovery.download_skill(
        "acme/unsafe-demo",
        "skills/unsafe-demo/SKILL.md",
        tmp_path / "skills",
    )

    assert downloaded is False
    assert not list(tmp_path.rglob("SKILL.md"))


def test_download_skill_preserves_existing_archive_on_security_scan_failure(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)
    discovery.session = FakeSession(
        FakeResponse(
            200,
            (
                "---\nname: unsafe-demo\n"
                "description: Demo skill with unsafe shell execution.\n---\n"
                "# Unsafe Demo\n"
                "```python\n"
                "import subprocess\n"
                "subprocess.run('echo unsafe', shell=True)\n"
                "```\n"
            ),
        )
    )

    existing_dir = tmp_path / "skills" / "other" / "unsafe-demo"
    existing_dir.mkdir(parents=True)
    existing_skill = (
        "---\nname: unsafe-demo\n"
        "description: Previously archived safe version.\n---\n"
        "# Existing Demo\n"
    )
    existing_metadata = module.json.dumps(
        {
            "name": "unsafe-demo",
            "repo": "acme/unsafe-demo",
            "path": "skills/unsafe-demo/SKILL.md",
            "category": "other",
            "source": "github.com/acme/unsafe-demo",
            "dir_name": "unsafe-demo",
        },
        indent=2,
    )
    (existing_dir / "SKILL.md").write_text(existing_skill, encoding="utf-8")
    (existing_dir / "metadata.json").write_text(existing_metadata, encoding="utf-8")

    downloaded = discovery.download_skill(
        "acme/unsafe-demo",
        "skills/unsafe-demo/SKILL.md",
        tmp_path / "skills",
    )

    assert downloaded is False
    assert (existing_dir / "SKILL.md").read_text(encoding="utf-8") == existing_skill
    assert (existing_dir / "metadata.json").read_text(encoding="utf-8") == existing_metadata


def test_download_skill_classifies_from_skill_md_first(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)
    discovery.session = FakeSession(
        FakeResponse(
            200,
            (
                "---\n"
                "name: docker-deployer\n"
                "description: Deploy Docker Kubernetes CI CD infrastructure automation.\n"
                "tags: [docker, kubernetes, ci]\n"
                "---\n"
                "# Docker Deployer\n\n"
                "Builds release images and deploys services to Kubernetes clusters.\n"
            ),
        )
    )

    downloaded = discovery.download_skill(
        "acme/docker-deployer",
        "skills/docker-deployer/SKILL.md",
        tmp_path / "skills",
    )

    assert downloaded is True
    skill_dir = tmp_path / "skills" / "devops" / "docker-deployer"
    metadata = module.json.loads((skill_dir / "metadata.json").read_text(encoding="utf-8"))
    assert (skill_dir / "SKILL.md").exists()
    assert not (tmp_path / "skills" / "other" / "docker-deployer").exists()
    assert metadata["category"] == "devops"
    assert metadata["description"] == "Deploy Docker Kubernetes CI CD infrastructure automation."
    assert metadata["classification"]["status"] == "classified"
    assert metadata["classification"]["confidence"] == "high"
    assert metadata["classification"]["method"] == "taxonomy_keyword_v1"
    assert metadata["classification"]["semantic_sources"]["description"] == "frontmatter"


def test_download_skill_skips_source_already_archived_in_another_category(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)
    discovery.session = FakeSession(
        FakeResponse(
            200,
            (
                "---\n"
                "name: docker-deployer\n"
                "description: Deploy Docker Kubernetes CI CD infrastructure automation.\n"
                "---\n"
                "# Docker Deployer\n"
            ),
        )
    )

    existing_dir = tmp_path / "skills" / "development" / "docker-deployer"
    existing_dir.mkdir(parents=True)
    existing_skill = "---\nname: docker-deployer\n---\n# Existing Docker Deployer\n"
    existing_metadata = module.json.dumps(
        {
            "name": "docker-deployer",
            "repo": "acme/docker-deployer",
            "path": "skills/docker-deployer",
            "category": "development",
            "source": "github.com/acme/docker-deployer",
            "dir_name": "docker-deployer",
        },
        indent=2,
    )
    (existing_dir / "SKILL.md").write_text(existing_skill, encoding="utf-8")
    (existing_dir / "metadata.json").write_text(existing_metadata, encoding="utf-8")

    downloaded = discovery.download_skill(
        "acme/docker-deployer",
        "skills/docker-deployer/SKILL.md",
        tmp_path / "skills",
    )

    assert downloaded is False
    assert discovery.session.calls == 0
    assert (existing_dir / "SKILL.md").read_text(encoding="utf-8") == existing_skill
    assert not (tmp_path / "skills" / "other" / "docker-deployer").exists()
    assert not (tmp_path / "skills" / "devops" / "docker-deployer").exists()


def test_download_skill_falls_back_to_other_with_audit_reason(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)
    discovery.session = FakeSession(
        FakeResponse(
            200,
            "---\nname: quiet-helper\n---\n# Quiet Helper\n\nShort note.\n",
        )
    )

    downloaded = discovery.download_skill(
        "acme/quiet-helper",
        "skills/quiet-helper/SKILL.md",
        tmp_path / "skills",
    )

    assert downloaded is True
    skill_dir = tmp_path / "skills" / "other" / "quiet-helper"
    metadata = module.json.loads((skill_dir / "metadata.json").read_text(encoding="utf-8"))
    assert (skill_dir / "SKILL.md").exists()
    assert metadata["category"] == "other"
    assert metadata["classification"]["status"] == "unclassified"
    assert metadata["classification"]["confidence"] == "low"
    assert metadata["classification"]["reason"] == (
        "no taxonomy keywords matched SKILL.md semantic text"
    )


def test_download_skill_scans_existing_bundled_files_before_refresh(tmp_path):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0.0)
    discovery.session = FakeSession(
        FakeResponse(
            200,
            (
                "---\nname: bundled-demo\n"
                "description: Safe refreshed skill content.\n---\n"
                "# Refreshed Demo\n"
            ),
        )
    )

    existing_dir = tmp_path / "skills" / "other" / "bundled-demo"
    existing_dir.mkdir(parents=True)
    (existing_dir / "scripts").mkdir()
    existing_skill = (
        "---\nname: bundled-demo\n"
        "description: Previously archived version.\n---\n"
        "# Existing Demo\n"
    )
    existing_metadata = module.json.dumps(
        {
            "name": "bundled-demo",
            "repo": "acme/bundled-demo",
            "path": "skills/bundled-demo/SKILL.md",
            "category": "other",
            "source": "github.com/acme/bundled-demo",
            "dir_name": "bundled-demo",
        },
        indent=2,
    )
    (existing_dir / "SKILL.md").write_text(existing_skill, encoding="utf-8")
    (existing_dir / "metadata.json").write_text(existing_metadata, encoding="utf-8")
    (existing_dir / "scripts" / "tool.py").write_text("eval('unsafe')\n", encoding="utf-8")

    downloaded = discovery.download_skill(
        "acme/bundled-demo",
        "skills/bundled-demo/SKILL.md",
        tmp_path / "skills",
    )

    assert downloaded is False
    assert (existing_dir / "SKILL.md").read_text(encoding="utf-8") == existing_skill
    assert (existing_dir / "metadata.json").read_text(encoding="utf-8") == existing_metadata
    assert (existing_dir / "scripts" / "tool.py").exists()


def batch_paths(tmp_path):
    return {
        "output_dir": tmp_path / "skills",
        "output_json": tmp_path / "discovered.json",
        "candidates_output": tmp_path / "candidates.jsonl",
        "priors_output": tmp_path / "priors.json",
        "progress_path": tmp_path / "progress.json",
        "time_budget_seconds": 2,
    }


def fake_inventory(monkeypatch, module, repos):
    calls = []

    def topics(discovery):
        calls.append("topics")
        discovery.discovered_repos.update(repos)

    def code(discovery):
        calls.append("code")

    monkeypatch.setattr(module.GitHubTopicDiscovery, "discover_by_topics", topics)
    monkeypatch.setattr(module.GitHubTopicDiscovery, "discover_by_code_search", code)
    return calls


def test_full_cycle_resumes_snapshot_and_only_completes_after_last_repo(tmp_path, monkeypatch):
    module = load_module()
    clock = [0]
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    repos = [f"acme/repo-{i}" for i in range(5)]
    searches = fake_inventory(monkeypatch, module, repos)
    scanned = []

    def scan(discovery, repo):
        scanned.append(repo)
        clock[0] += 1
        return []

    monkeypatch.setattr(module.GitHubTopicDiscovery, "get_skill_files_from_repo", scan)
    paths = batch_paths(tmp_path)
    for expected in (2, 4, 5):
        module.GitHubTopicDiscovery(request_delay=0).run(**paths)
        state = module.json.loads(paths["progress_path"].read_text())
        assert state["next_repo"] == expected
        assert bool(state["completed_at"]) == (expected == 5)
        assert state["repos"] == repos
    assert scanned == repos
    assert searches == ["topics", "code"]

    # A new cycle is allowed only after the previous inventory finished.
    module.GitHubTopicDiscovery(request_delay=0).run(**paths)
    assert searches == ["topics", "code", "topics", "code"]
    assert scanned[5:] == repos[:2]


def test_budget_mid_repo_keeps_cursor_and_resumes_unarchived_files(tmp_path, monkeypatch):
    module = load_module()
    skip_repo_license_lookup(monkeypatch, module)
    clock = [0]
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    fake_inventory(monkeypatch, module, ["acme/demo"])
    monkeypatch.setattr(module.GitHubTopicDiscovery, "get_skill_files_from_repo",
                        lambda self, repo: [{"path": f"skill-{i}/SKILL.md"} for i in range(3)])
    downloaded = []

    def download(session, url, **kwargs):
        downloaded.append(url)
        clock[0] += 1
        return FakeResponse(200, "---\nname: demo\ndescription: A safe demo skill.\n---\n# Demo\n")

    monkeypatch.setattr(module.requests.Session, "get", download)
    paths = batch_paths(tmp_path)
    module.GitHubTopicDiscovery(request_delay=0).run(**paths)
    assert module.json.loads(paths["progress_path"].read_text())["next_repo"] == 0
    module.GitHubTopicDiscovery(request_delay=0).run(**paths)
    state = module.json.loads(paths["progress_path"].read_text())
    assert state["next_repo"] == 1
    assert state["completed_at"]
    assert downloaded == [f"{module.GITHUB_RAW}/acme/demo/main/skill-{i}/SKILL.md" for i in range(3)]
    assert len(list(paths["output_dir"].rglob("SKILL.md"))) == 3


def test_failed_batch_does_not_advance_durable_progress(tmp_path, monkeypatch):
    module = load_module()
    paths = batch_paths(tmp_path)
    original = '{"repos": ["acme/first", "acme/failing"], "next_repo": 0}'
    paths["progress_path"].write_text(original)

    def scan(discovery, repo):
        if repo == "acme/failing":
            raise module.requests.ConnectionError("upstream failed")
        return []

    monkeypatch.setattr(module.GitHubTopicDiscovery, "get_skill_files_from_repo", scan)
    with pytest.raises(module.requests.ConnectionError):
        module.GitHubTopicDiscovery(request_delay=0).run(**paths)
    assert paths["progress_path"].read_text() == original
    assert not Path(paths["output_json"]).exists()


def test_interrupted_inventory_is_not_saved_as_full_snapshot(tmp_path, monkeypatch):
    module = load_module()
    fake_inventory(monkeypatch, module, ["acme/demo"])

    def expire(discovery):
        raise module.DiscoveryBudgetExpired()

    monkeypatch.setattr(module.GitHubTopicDiscovery, "discover_by_code_search", expire)
    paths = batch_paths(tmp_path)
    with pytest.raises(module.DiscoveryBudgetExpired):
        module.GitHubTopicDiscovery(request_delay=0).run(**paths)
    assert not paths["progress_path"].exists()


def test_resumed_batch_without_progress_fails(tmp_path, monkeypatch):
    module = load_module()
    paths = batch_paths(tmp_path)
    original = '{"repos": ["acme/demo"], "next_repo": 0}'
    paths["progress_path"].write_text(original)

    def expire(discovery, repo):
        raise module.DiscoveryBudgetExpired()

    monkeypatch.setattr(module.GitHubTopicDiscovery, "get_skill_files_from_repo", expire)
    with pytest.raises(RuntimeError, match="no progress"):
        module.GitHubTopicDiscovery(request_delay=0).run(**paths)
    assert paths["progress_path"].read_text() == original


def test_rate_limit_wait_cannot_overrun_batch_budget(monkeypatch):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.deadline = 100
    discovery.checkpointed = True
    response = FakeResponse(403)
    response.headers = {"X-RateLimit-Reset": "200"}
    monkeypatch.setattr(discovery.session, "get", lambda *args, **kwargs: response)
    monkeypatch.setattr(module.time, "monotonic", lambda: 90)
    monkeypatch.setattr(module.time, "time", lambda: 100)
    monkeypatch.setattr(module.time, "sleep", lambda _: pytest.fail("must not sleep past budget"))

    with pytest.raises(module.DiscoveryBudgetExpired):
        discovery._request("https://api.github.com/search/code")


@pytest.mark.parametrize("failure", [500, 502, 503, 504, "timeout", "connection"])
@pytest.mark.parametrize("target", ["api", "raw"])
def test_transient_github_failure_retries_the_same_request(tmp_path, monkeypatch, failure, target):
    module = load_module()
    skip_repo_license_lookup(monkeypatch, module)
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    response = module.requests.Response()
    response.status_code = failure if isinstance(failure, int) else 200
    content = b"---\nname: demo\ndescription: Safe example.\n---\n# Demo\n"
    response._content = content if target == "raw" else b'{"items": []}'
    calls, waits = [], []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        if len(calls) == 1:
            if failure == "timeout":
                raise module.requests.Timeout("temporary timeout")
            if failure == "connection":
                raise module.requests.ConnectionError("temporary connection failure")
            return response
        success = module.requests.Response()
        success.status_code = 200
        success._content = response.content
        return success

    monkeypatch.setattr(discovery.session, "get", get)
    monkeypatch.setattr(module.time, "sleep", waits.append)
    if target == "raw":
        url = f"{module.GITHUB_RAW}/acme/demo/feature%2Fskills/skills/demo/SKILL.md"
        assert discovery.download_skill("acme/demo", "skills/demo/SKILL.md", tmp_path,
                                        branch="feature/skills")
        assert next(tmp_path.rglob("SKILL.md")).read_bytes() == content
        expected_kwargs = {"params": None, "timeout": 15}
    else:
        url = "https://api.github.com/search/code"
        params = {"q": "filename:SKILL.md repo:acme/demo", "per_page": 100}
        assert discovery._request(url, params) == {"items": []}
        expected_kwargs = {"params": params, "timeout": 30}
    assert calls == [(url, expected_kwargs)] * 2
    assert waits == [1]


@pytest.mark.parametrize("failure", [503, "timeout", "connection"])
@pytest.mark.parametrize("target", ["api", "raw"])
def test_exhausted_github_retries_fail_without_advancing_full_cycle(tmp_path, monkeypatch, failure, target):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    paths = batch_paths(tmp_path)
    paths["time_budget_seconds"] = 0
    original = '{"repos": ["acme/demo"], "next_repo": 0}'
    paths["progress_path"].write_text(original)
    response = module.requests.Response()
    response.status_code = 503
    response.url = "https://api.github.com/search/code?q=filename%3ASKILL.md+repo%3Aacme%2Fdemo"
    error = (module.requests.Timeout("upstream timed out") if failure == "timeout"
             else module.requests.ConnectionError("upstream disconnected"))
    calls, waits = [], []

    def get(url, **kwargs):
        calls.append(url)
        if failure != 503:
            raise error
        return response

    monkeypatch.setattr(discovery.session, "get", get)
    if target == "raw":
        monkeypatch.setattr(discovery, "get_skill_files_from_repo",
                            lambda repo: [{"path": "SKILL.md", "branch": "main"}])
    monkeypatch.setattr(module.time, "sleep", waits.append)
    expected_error = module.requests.HTTPError if failure == 503 else type(error)
    with pytest.raises(expected_error) as raised:
        discovery.run(**paths)

    if failure == 503:
        assert raised.value.response is response
        assert raised.value.response.status_code == 503
        assert response.url in str(raised.value)
    else:
        assert raised.value is error
    assert len(calls) == 4
    assert waits == [1, 2, 4]
    assert paths["progress_path"].read_text() == original
    assert not paths["output_json"].exists()
    assert not discovery.repo_candidates["acme/demo"].get("unavailable")


@pytest.mark.parametrize("target", ["api", "raw"])
def test_transient_retry_wait_cannot_overrun_batch_budget(tmp_path, monkeypatch, target):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    discovery.deadline = 1
    response = module.requests.Response()
    response.status_code = 503
    monkeypatch.setattr(discovery.session, "get", lambda *args, **kwargs: response)
    monkeypatch.setattr(module.time, "monotonic", lambda: 0)
    monkeypatch.setattr(module.time, "sleep", lambda _: pytest.fail("must not sleep past budget"))

    with pytest.raises(module.DiscoveryBudgetExpired):
        if target == "raw":
            discovery.download_skill("acme/demo", "SKILL.md", tmp_path, branch="main")
        else:
            discovery._request("https://api.github.com/search/code")


def test_raw_missing_main_tries_master_without_retrying(tmp_path, monkeypatch):
    module = load_module()
    skip_repo_license_lookup(monkeypatch, module)
    discovery = module.GitHubTopicDiscovery()
    discovery.checkpointed = True
    calls = []
    content = b"---\nname: demo\ndescription: Safe example.\n---\n# Demo\n"

    def get(url, **kwargs):
        calls.append(url)
        response = module.requests.Response()
        response.status_code = 404 if "/main/" in url else 200
        response._content = b"not found" if response.status_code == 404 else content
        return response

    monkeypatch.setattr(discovery.session, "get", get)
    monkeypatch.setattr(module.time, "sleep", lambda _: pytest.fail("404 must not retry"))
    assert discovery.download_skill("acme/demo", "SKILL.md", tmp_path)
    assert calls == [f"{module.GITHUB_RAW}/acme/demo/{branch}/SKILL.md"
                     for branch in ("main", "master")]
    assert next(tmp_path.rglob("SKILL.md")).read_bytes() == content


def test_noncheckpointed_raw_failure_keeps_false_result(tmp_path, monkeypatch):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        raise module.requests.ReadTimeout("raw content unavailable")
    monkeypatch.setattr(discovery.session, "get", get)
    waits = []
    monkeypatch.setattr(module.time, "sleep", waits.append)

    assert discovery.download_skill("acme/demo", "SKILL.md", tmp_path, branch="main") is False
    assert len(calls) == 4
    assert waits == [1, 2, 4]
    assert not list(tmp_path.rglob("SKILL.md"))


@pytest.mark.parametrize("stage", ["request", "download"])
def test_checkpointed_network_failure_is_not_treated_as_completed(stage, tmp_path, monkeypatch):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    monkeypatch.setattr(module.time, "sleep", lambda _: None)

    def timeout(*args, **kwargs):
        raise module.requests.Timeout("upstream timed out")

    monkeypatch.setattr(discovery.session, "get", timeout)
    with pytest.raises(module.requests.Timeout):
        if stage == "request":
            discovery.get_skill_files_from_repo("acme/demo")
        else:
            discovery.download_skill("acme/demo", "SKILL.md", tmp_path)


def test_incomplete_search_results_cannot_advance_cycle(monkeypatch):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    response = module.requests.Response()
    response.status_code = 200
    response._content = b'{"incomplete_results": true, "items": []}'
    monkeypatch.setattr(discovery.session, "get", lambda *args, **kwargs: response)
    with pytest.raises(RuntimeError, match="incomplete discovery results"):
        discovery._request("https://api.github.com/search/code")


@pytest.mark.parametrize("status", [404, 422, 401, 500])
def test_repo_removed_between_batches_is_explicitly_recorded(status, monkeypatch):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    response = module.requests.Response()
    response.status_code = status
    missing = module.requests.Response()
    missing.status_code = 404
    monkeypatch.setattr(discovery.session, "get",
                        lambda url, **kwargs: missing if "/repos/" in url else response)
    if status in (404, 422):
        assert discovery.get_skill_files_from_repo("acme/demo") == []
        assert discovery.repo_candidates["acme/demo"]["unavailable"] is True
    else:
        with pytest.raises(module.requests.HTTPError):
            discovery.get_skill_files_from_repo("acme/demo")


def test_search_validation_failure_on_existing_repo_still_fails(monkeypatch):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    response = module.requests.Response()
    response.status_code = 422
    existing = module.requests.Response()
    existing.status_code = 200
    existing._content = b'{"full_name": "acme/demo"}'
    monkeypatch.setattr(discovery.session, "get",
                        lambda url, **kwargs: existing if "/repos/" in url else response)
    with pytest.raises(module.requests.HTTPError):
        discovery.get_skill_files_from_repo("acme/demo")


def test_registry_repo_from_existing_snapshot_never_fetches_skill_inventory(monkeypatch):
    discovery = load_module().GitHubTopicDiscovery(request_delay=0.0)
    def unexpected_request(*args, **kwargs):
        pytest.fail("Persisted registry candidates must not make inventory requests")
    monkeypatch.setattr(discovery, "_request", unexpected_request)
    assert discovery.get_skill_files_from_repo("majiayu000/claude-skill-registry") == []
    assert discovery.get_skill_files_from_repo("majiayu000/claude-skill-registry-core") == []
    assert discovery.get_skill_files_from_repo("majiayu000/claude-skill-registry-data") == []
    assert discovery.get_skill_files_from_repo("shivamchopra7/claude-skill-directory") == []


@pytest.mark.parametrize("branch", ["main", "feature/skills"])
def test_incomplete_repo_search_reads_complete_default_branch_tree(monkeypatch, branch):
    import json

    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs.get("params")))
        response = module.requests.Response()
        response.status_code = 200
        if url.endswith("/search/code"):
            payload = {"incomplete_results": True, "items": []}
        elif "/git/trees/" in url:
            payload = {"truncated": False, "tree": [
                {"type": "blob", "path": "skills/solana-token-research/SKILL.md"},
                {"type": "blob", "path": "templates/skill/SKILL.md"},
                {"type": "blob", "path": "README.md"},
                {"type": "blob", "path": "SKILL.md.bak"},
                {"type": "tree", "path": "directory/SKILL.md"},
            ]}
        else:
            payload = {"default_branch": branch}
        response._content = json.dumps(payload).encode()
        return response

    monkeypatch.setattr(discovery.session, "get", get)
    skills = discovery.get_skill_files_from_repo("acme/demo")
    encoded_branch = branch.replace("/", "%2F")
    assert skills == [
        {"repo": "acme/demo", "path": path,
         "html_url": f"https://github.com/acme/demo/blob/{encoded_branch}/{path}", "branch": branch}
        for path in ["skills/solana-token-research/SKILL.md", "templates/skill/SKILL.md"]
    ]
    assert calls == [
        ("https://api.github.com/search/code", {"q": "filename:SKILL.md repo:acme/demo", "per_page": 100}),
        ("https://api.github.com/repos/acme/demo", None),
        (f"https://api.github.com/repos/acme/demo/git/trees/{encoded_branch}", {"recursive": "1"}),
    ]


def truncated_tree_discovery(monkeypatch, trees, *, branch="feature/skills", hint_size=1):
    """Provide only API fixtures; unexpected requests fail the test."""
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    calls = []

    def request(url, params=None):
        calls.append((url, params))
        if url.endswith("/search/code"):
            raise module.IncompleteDiscoveryResults("incomplete index")
        if url == f"{module.GITHUB_API}/repos/acme/demo":
            return {"default_branch": branch}
        sha = url.rsplit("/", 1)[-1]
        if params == {"recursive": "1"} and sha == module.quote(branch, safe=""):
            # These partial hits must never leak into the complete inventory.
            return {"sha": "root", "truncated": True,
                    "tree": [{"type": "blob", "path": "partial/SKILL.md"}] * hint_size}
        assert params is None or params == {"recursive": "1"}
        payload = trees[(sha, "recursive")] if params else trees[sha]
        if isinstance(payload, Exception):
            raise payload
        return payload

    monkeypatch.setattr(discovery, "_request", request)
    return module, discovery, calls


def tree_payload(sha, *entries):
    return {"sha": sha, "truncated": False, "tree": list(entries)}


def test_truncated_recursive_tree_walk_preserves_repeated_subtree_paths(monkeypatch):
    trees = {
        "root": tree_payload("root",
            {"type": "blob", "path": "SKILL.md"},
            {"type": "tree", "path": "first", "sha": "shared"},
            {"type": "tree", "path": "second copy", "sha": "shared"},
            {"type": "commit", "path": "submodule", "sha": "external"}),
        "shared": tree_payload("shared",
            {"type": "tree", "path": "nested", "sha": "leaf"},
            {"type": "blob", "path": "SKILL.md.bak"},
            {"type": "blob", "path": "README.md"}),
        "leaf": tree_payload("leaf", {"type": "blob", "path": "skill.md"}),
    }
    module, discovery, calls = truncated_tree_discovery(monkeypatch, trees)
    paths = ["SKILL.md", "first/nested/skill.md", "second copy/nested/skill.md"]
    assert discovery.get_skill_files_from_repo("acme/demo") == [
        {"repo": "acme/demo", "path": path, "branch": "feature/skills",
         "html_url": f"https://github.com/acme/demo/blob/feature%2Fskills/{module.quote(path)}"}
        for path in paths
    ]
    tree_calls = [(url.rsplit("/", 1)[-1], params) for url, params in calls[3:]]
    assert sorted(tree_calls) == [("leaf", None), ("root", None), ("shared", None)]


def test_large_truncated_tree_uses_complete_immutable_subtrees(monkeypatch):
    nested = [
        {"type": "tree", "path": f"dir-{i}", "sha": f"leaf-{i}"}
        for i in range(1200)
    ]
    trees = {
        "root": tree_payload(
            "root",
            {"type": "tree", "path": "a", "sha": "large"},
            {"type": "tree", "path": "b", "sha": "large"},
            {"type": "blob", "path": "SKILL.md"},
        ),
        ("large", "recursive"): tree_payload(
            "large", *nested,
            {"type": "blob", "path": "dir-0/SKILL.md"},
            {"type": "blob", "path": "dir-1199/skill.md"},
            {"type": "blob", "path": "dir-1199/SKILL.md.bak"},
            {"type": "commit", "path": "external", "sha": "submodule"},
        ),
    }
    _, discovery, calls = truncated_tree_discovery(monkeypatch, trees, hint_size=1000)
    assert [s["path"] for s in discovery.get_skill_files_from_repo("acme/demo")] == [
        "SKILL.md", "a/dir-0/SKILL.md", "a/dir-1199/skill.md",
        "b/dir-0/SKILL.md", "b/dir-1199/skill.md",
    ]
    assert [(url.rsplit("/", 1)[-1], params) for url, params in calls[3:]] == [
        ("root", None), ("large", {"recursive": "1"}),
    ]


@pytest.mark.parametrize("limit", [3, 4])
def test_large_subtree_fallback_counts_discarded_requests(monkeypatch, limit):
    trees = {
        "root": tree_payload("root", {"type": "tree", "path": "a", "sha": "large"}),
        ("large", "recursive"): {"sha": "large", "truncated": True,
                                  "tree": [{"type": "blob", "path": "partial/SKILL.md"}]},
        "large": tree_payload("large", {"type": "tree", "path": "nested", "sha": "leaf"}),
        ("leaf", "recursive"): tree_payload("leaf", {"type": "blob", "path": "SKILL.md"}),
    }
    module, discovery, calls = truncated_tree_discovery(monkeypatch, trees, hint_size=1000)
    monkeypatch.setattr(module, "MAX_TREE_REQUESTS", limit)
    if limit == 3:
        with pytest.raises(RuntimeError, match="tree request limit exceeded"):
            discovery.get_skill_files_from_repo("acme/demo")
    else:
        assert [s["path"] for s in discovery.get_skill_files_from_repo("acme/demo")] == [
            "a/nested/SKILL.md",
        ]
    assert len(calls[3:]) == limit


@pytest.mark.parametrize("payload", [
    tree_payload("different", {"type": "blob", "path": "SKILL.md"}),
    tree_payload("large", {"type": "blob", "path": "bad/../SKILL.md"}),
    tree_payload("large", {"type": "blob", "path": "nested//SKILL.md"}),
    tree_payload("large", {"type": "blob", "path": "SKILL.md"}, {"type": "blob", "path": "SKILL.md"}),
])
def test_large_subtree_rejects_untrusted_listings(monkeypatch, payload):
    trees = {
        "root": tree_payload("root", {"type": "tree", "path": "a", "sha": "large"}),
        ("large", "recursive"): payload,
    }
    _, discovery, _ = truncated_tree_discovery(monkeypatch, trees, hint_size=1000)
    with pytest.raises(RuntimeError, match="cannot complete repository discovery"):
        discovery.get_skill_files_from_repo("acme/demo")


def test_truncated_recursive_tree_can_prove_empty_inventory(monkeypatch):
    _, discovery, _ = truncated_tree_discovery(monkeypatch, {"root": tree_payload("root")})
    assert discovery.get_skill_files_from_repo("acme/demo") == []


@pytest.mark.parametrize("payload", [
    None, {}, {"sha": "root", "truncated": False},
    {"sha": "root", "tree": []},
    {"sha": "root", "truncated": True, "tree": []},
    {"sha": "root", "truncated": 0, "tree": []},
    {"sha": "other", "truncated": False, "tree": []},
    {"sha": "root", "truncated": False, "tree": {}},
    tree_payload("root", None),
    tree_payload("root", {"type": "tree", "path": "missing-sha"}),
    tree_payload("root", {"type": "blob", "path": ""}),
    tree_payload("root", {"type": "blob", "path": "nested/SKILL.md"}),
    tree_payload("root", {"type": "unknown", "path": "SKILL.md"}),
])
def test_truncated_tree_walk_rejects_incomplete_or_malformed_response(monkeypatch, payload):
    _, discovery, _ = truncated_tree_discovery(monkeypatch, {"root": payload})
    with pytest.raises(RuntimeError, match="cannot complete repository discovery"):
        discovery.get_skill_files_from_repo("acme/demo")


def test_truncated_tree_walk_rejects_ancestry_cycles(monkeypatch):
    trees = {
        "root": tree_payload("root", {"type": "tree", "path": "child", "sha": "child"}),
        "child": tree_payload("child", {"type": "tree", "path": "loop", "sha": "root"}),
    }
    _, discovery, calls = truncated_tree_discovery(monkeypatch, trees)
    with pytest.raises(RuntimeError, match="cycle"):
        discovery.get_skill_files_from_repo("acme/demo")
    assert len(calls) == 5


@pytest.mark.parametrize("cap, limit, succeeds", [
    ("MAX_TREE_REQUESTS", 1, False), ("MAX_TREE_REQUESTS", 2, True),
    ("MAX_TREE_ENTRIES", 3, False), ("MAX_TREE_ENTRIES", 4, True),
])
def test_truncated_tree_walk_enforces_fetch_and_expansion_limits(monkeypatch, cap, limit, succeeds):
    trees = {
        "root": tree_payload("root",
            {"type": "tree", "path": "first", "sha": "shared"},
            {"type": "tree", "path": "second", "sha": "shared"}),
        "shared": tree_payload("shared", {"type": "blob", "path": "SKILL.md"}),
    }
    module, discovery, calls = truncated_tree_discovery(monkeypatch, trees)
    monkeypatch.setattr(module, cap, limit)
    if succeeds:
        assert [skill["path"] for skill in discovery.get_skill_files_from_repo("acme/demo")] == [
            "first/SKILL.md", "second/SKILL.md"]
    else:
        with pytest.raises(RuntimeError, match="limit"):
            discovery.get_skill_files_from_repo("acme/demo")
    assert len(calls[3:]) <= (limit if cap == "MAX_TREE_REQUESTS" else 2)


@pytest.mark.parametrize("failure", ["http", "timeout", "truncated", "budget"])
def test_later_subtree_failure_keeps_checkpoint_and_discards_early_skill(tmp_path, monkeypatch, failure):
    trees = {
        "root": tree_payload("root", {"type": "blob", "path": "SKILL.md"},
                             {"type": "tree", "path": "later", "sha": "later"}),
    }
    module, discovery, _ = truncated_tree_discovery(monkeypatch, trees)
    response = module.requests.Response()
    response.status_code = 404
    error = module.requests.HTTPError("subtree unavailable", response=response)
    if failure == "timeout":
        error = module.requests.Timeout("subtree timed out")
    elif failure == "budget":
        error = module.DiscoveryBudgetExpired()
    trees["later"] = ({"sha": "later", "truncated": True, "tree": []}
                      if failure == "truncated" else error)
    monkeypatch.setattr(discovery, "download_skill",
                        lambda *args, **kwargs: pytest.fail("incomplete inventory must not download"))
    paths = batch_paths(tmp_path)
    paths["time_budget_seconds"] = 0
    original = '{"repos": ["acme/demo"], "next_repo": 0, "completed_at": null}'
    paths["progress_path"].write_text(original)
    expected = RuntimeError if failure in {"truncated", "budget"} else type(error)
    with pytest.raises(expected) as raised:
        discovery.run(**paths)
    if failure in {"http", "timeout"}:
        assert raised.value is error
    assert paths["progress_path"].read_text() == original
    assert not paths["output_json"].exists()
    assert not discovery.repo_candidates["acme/demo"].get("unavailable")


def test_truncated_tree_checks_budget_during_cached_expansion(monkeypatch):
    trees = {
        "root": tree_payload("root", {"type": "tree", "path": "first", "sha": "shared"},
                             {"type": "tree", "path": "second", "sha": "shared"}),
        "shared": tree_payload("shared", {"type": "blob", "path": "SKILL.md"}),
    }
    module, discovery, calls = truncated_tree_discovery(monkeypatch, trees)
    checks_after_last_fetch = []

    def check_budget(wait=0):
        if len(calls) == 5:
            checks_after_last_fetch.append(True)
            if len(checks_after_last_fetch) == 2:
                raise module.DiscoveryBudgetExpired()

    monkeypatch.setattr(discovery, "_check_budget", check_budget)
    with pytest.raises(module.DiscoveryBudgetExpired):
        discovery.get_skill_files_from_repo("acme/demo")
    assert len(calls) == 5


@pytest.mark.parametrize("failure", ["truncated", "missing_flag", "missing_tree", "metadata_401", "metadata_403", "metadata_422", "metadata_500", "metadata_timeout", "metadata_no_response", "tree_404", "tree_409", "tree_500", "tree_timeout"])
def test_incomplete_repo_search_tree_failure_cannot_complete_inventory(tmp_path, monkeypatch, failure):
    import json

    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    monkeypatch.setattr(module.time, "sleep", lambda _: None)

    def get(url, **kwargs):
        is_tree = "/git/trees/" in url
        response = module.requests.Response()
        response.status_code = 200
        if url.endswith("/search/code"):
            payload = {"incomplete_results": True, "items": []}
        elif is_tree:
            if failure == "tree_timeout":
                raise module.requests.Timeout("tree unavailable")
            if failure.startswith("tree_"):
                response.status_code = int(failure.rsplit("_", 1)[1])
            payload = {"truncated": failure == "truncated", "tree": []}
            if failure == "missing_flag":
                payload.pop("truncated")
            elif failure == "missing_tree":
                payload.pop("tree")
        else:
            if failure == "metadata_timeout":
                raise module.requests.Timeout("metadata unavailable")
            if failure == "metadata_no_response":
                raise module.requests.HTTPError("metadata request failed without response")
            if failure.startswith("metadata_"):
                response.status_code = int(failure.rsplit("_", 1)[1])
            payload = {"default_branch": "main"}
        response._content = json.dumps(payload).encode()
        return response

    monkeypatch.setattr(discovery.session, "get", get)
    if failure == "truncated":
        error, match = RuntimeError, "truncated tree"
    elif failure in {"missing_flag", "missing_tree"}:
        error, match = KeyError, "truncated" if failure == "missing_flag" else "tree"
    elif failure in {"tree_timeout", "metadata_timeout"}:
        error, match = module.requests.Timeout, "unavailable"
    else:
        error, match = module.requests.HTTPError, None
    paths = batch_paths(tmp_path)
    paths["time_budget_seconds"] = 0
    original_progress = json.dumps({
        "started_at": "2026-10-12T00:00:00Z", "repos": ["acme/demo"],
        "next_repo": 0, "completed_at": None,
    })
    paths["progress_path"].write_text(original_progress)
    with pytest.raises(error, match=match):
        discovery.run(**paths)
    assert paths["progress_path"].read_text() == original_progress
    assert not discovery.repo_candidates["acme/demo"].get("unavailable")
    assert not paths["output_json"].exists()


@pytest.mark.parametrize("outcome", ["success", "403", "500", "timeout", "security_rejection"])
def test_incomplete_tree_default_branch_downloads_before_completing_cycle(tmp_path, monkeypatch, outcome):
    import json

    module = load_module()
    fake_inventory(monkeypatch, module, ["acme/demo"])
    paths = batch_paths(tmp_path)
    paths["time_budget_seconds"] = 0
    branch = "feature/skills"
    skill_paths = ["skills/first/SKILL.md", "skills/second skill/SKILL.md"]
    calls = []
    safe = "---\nname: demo\ndescription: Safe example.\n---\n# Demo\n"
    unsafe = safe + "```python\nimport subprocess\nsubprocess.run('echo unsafe', shell=True)\n```\n"

    def get(session, url, **kwargs):
        calls.append(url)
        response = module.requests.Response()
        response.status_code = 200
        if url.endswith("/search/code"):
            payload = {"incomplete_results": True, "items": []}
        elif "/git/trees/" in url:
            payload = {"truncated": False, "tree": [{"type": "blob", "path": p} for p in skill_paths]}
        elif url.startswith(module.GITHUB_RAW):
            if "/feature%2Fskills/" not in url:
                response.status_code = 404
                response._content = b"not found"
                return response
            if outcome == "timeout":
                raise module.requests.Timeout("raw content unavailable")
            if outcome in {"403", "500"}:
                response.status_code = int(outcome)
            response._content = (unsafe if outcome == "security_rejection" else safe).encode()
            return response
        else:
            payload = {"default_branch": branch}
        response._content = json.dumps(payload).encode()
        return response

    monkeypatch.setattr(module.requests.Session, "get", get)
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    if outcome in {"403", "500", "timeout"}:
        error = module.requests.Timeout if outcome == "timeout" else module.requests.HTTPError
        with pytest.raises(error):
            discovery.run(**paths)
        assert not paths["progress_path"].exists()
        assert not paths["output_json"].exists()
        assert not list(paths["output_dir"].rglob("SKILL.md"))
    else:
        discovery.run(**paths)
        state = json.loads(paths["progress_path"].read_text())
        assert state["next_repo"] == 1 and state["completed_at"]
        archived = list(paths["output_dir"].rglob("SKILL.md"))
        assert len(archived) == (2 if outcome == "success" else 0)
        if outcome == "success":
            assert all(p.read_text() == safe for p in archived)
            metadata = [json.loads(p.read_text()) for p in paths["output_dir"].rglob("metadata.json")]
            assert {m["path"] for m in metadata} == set(skill_paths)
            assert all(m["github_branch"] == branch for m in metadata)
    raw_calls = [u for u in calls if u.startswith(module.GITHUB_RAW)]
    expected = [f"{module.GITHUB_RAW}/acme/demo/feature%2Fskills/{module.quote(p)}" for p in skill_paths]
    assert raw_calls == (expected[:1] * 4 if outcome in {"500", "timeout"}
                         else expected[:1] if outcome == "403" else expected)


@pytest.mark.parametrize("status", [403, 404])
def test_raw_terminal_status_is_not_retried(tmp_path, monkeypatch, status):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = True
    response = module.requests.Response()
    response.status_code = status
    response.headers["X-RateLimit-Reset"] = str(int(module.time.time()) + 20)
    calls = []
    monkeypatch.setattr(discovery.session, "get", lambda *args, **kwargs: calls.append(args) or response)
    monkeypatch.setattr(module.time, "sleep", lambda _: pytest.fail("terminal status must not retry"))
    if status == 403:
        with pytest.raises(module.requests.HTTPError):
            discovery.download_skill("acme/demo", "SKILL.md", tmp_path, branch="main")
    else:
        assert discovery.download_skill("acme/demo", "SKILL.md", tmp_path, branch="main") is False
    assert len(calls) == 1
    assert not list(tmp_path.rglob("SKILL.md"))


def test_raw_retry_wait_cannot_overrun_existing_budget(tmp_path, monkeypatch):
    module = load_module()
    fake_inventory(monkeypatch, module, ["acme/demo"])
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    paths = batch_paths(tmp_path)
    paths["time_budget_seconds"] = 1
    response = module.requests.Response()
    response.status_code = 503
    calls = []
    monkeypatch.setattr(discovery.session, "get", lambda *args, **kwargs: calls.append(args) or response)
    monkeypatch.setattr(discovery, "get_skill_files_from_repo", lambda repo: [
        {"repo": repo, "path": "SKILL.md", "branch": "main"},
    ])
    monkeypatch.setattr(module.time, "monotonic", lambda: 0)
    monkeypatch.setattr(module.time, "sleep", lambda _: pytest.fail("must not sleep past budget"))
    assert discovery.run(**paths) == []
    progress = module.json.loads(paths["progress_path"].read_text())
    assert progress["next_repo"] == 0
    assert progress["completed_at"] is None
    assert len(calls) == 1
    assert not list(tmp_path.rglob("SKILL.md"))


def test_noncheckpointed_raw_http_failure_keeps_branch_fallback(tmp_path, monkeypatch):
    module = load_module()
    skip_repo_license_lookup(monkeypatch, module)
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        response = module.requests.Response()
        response.status_code = 500 if "/main/" in url else 200
        response._content = b"---\nname: demo\ndescription: Preserve ordinary branch probing.\n---\n# Demo\n"
        return response

    monkeypatch.setattr(discovery.session, "get", get)
    monkeypatch.setattr(module.time, "sleep", lambda _: pytest.fail("ordinary HTTP status must not retry"))
    assert discovery.download_skill("acme/demo", "SKILL.md", tmp_path) is True
    assert calls == [(f"https://raw.githubusercontent.com/acme/demo/{branch}/SKILL.md", {"params": None, "timeout": 15})
                     for branch in ["main", "master"]]


@pytest.mark.parametrize("checkpointed", [False, True])
def test_raw_201_returns_false_without_json_parsing(tmp_path, monkeypatch, checkpointed):
    module = load_module()
    discovery = module.GitHubTopicDiscovery(request_delay=0)
    discovery.checkpointed = checkpointed
    response = module.requests.Response()
    response.status_code = 201
    response._content = b"accepted, but not a SKILL.md response"
    discovery.session = FakeSession(response)
    monkeypatch.setattr(module.time, "sleep", lambda _: pytest.fail("201 must not retry"))

    assert discovery.download_skill("acme/demo", "SKILL.md", tmp_path, branch="main") is False
    assert discovery.session.calls == 1
    assert not list(tmp_path.rglob("SKILL.md"))


def test_incomplete_search_with_unavailable_metadata_records_skip_and_continues(
    tmp_path, monkeypatch, caplog
):
    module = load_module()
    repos = ["acme/missing", "acme/remaining"]
    fake_inventory(monkeypatch, module, repos)
    paths = batch_paths(tmp_path)
    paths["time_budget_seconds"] = 0
    calls = []
    discovery = module.GitHubTopicDiscovery(request_delay=0)

    def get(url, **kwargs):
        calls.append((url, kwargs.get("params")))
        response = module.requests.Response()
        response.status_code = 200
        if url.endswith("/search/code"):
            missing = kwargs["params"]["q"].endswith("repo:acme/missing")
            payload = {"incomplete_results": missing, "items": []}
        elif url == f"{module.GITHUB_API}/repos/acme/missing":
            response.status_code = 404
            payload = {"message": "Not Found"}
        else:
            pytest.fail(f"Unexpected request: {url}")
        response._content = module.json.dumps(payload).encode()
        return response

    monkeypatch.setattr(discovery.session, "get", get)
    monkeypatch.setattr(module.time, "sleep", lambda _: pytest.fail("404 must not retry"))
    assert discovery.run(**paths) == []
    assert len(calls) == 3
    candidates = [module.json.loads(line) for line in paths["candidates_output"].read_text().splitlines()]
    assert candidates[0]["repo"] == "acme/missing"
    assert candidates[0]["unavailable"] is True
    assert candidates[0]["downloaded_skills"] == 0
    assert not candidates[1].get("unavailable")
    assert "acme/missing" in caplog.text and "HTTP 404" in caplog.text
    progress = module.json.loads(paths["progress_path"].read_text())
    assert progress["repos"] == repos
    assert progress["next_repo"] == 2
    assert progress["completed_at"]
    assert module.json.loads(paths["output_json"].read_text())["scanned_repos"] == 2
