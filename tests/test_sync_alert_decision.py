import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sync_alert_decision as alert  # noqa: E402

NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)
OK = {"preflight": "success", "sync": "success", "publish": "success"}


def progress(next_repo, total=4, started_days_ago=1.0, completed_at=None):
    return {
        "started_at": (NOW - timedelta(days=started_days_ago)).isoformat().replace("+00:00", "Z"),
        "repos": [f"owner/repo{i}" for i in range(total)],
        "next_repo": next_repo,
        "completed_at": completed_at,
    }


def decide(**overrides):
    kwargs = dict(event_name="schedule", is_full=True, results=OK, run_attempt=1,
                  progress=progress(2), weekly_issue_last_alert_at=None, now=NOW)
    kwargs.update(overrides)
    kwargs.setdefault("published_progress", kwargs["progress"])
    return alert.decide(**kwargs)


def test_advancing_cycle_is_not_reported():
    assert decide()["action"] == "none"


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
def test_completion_after_last_alert_closes_weekly_issue_from_any_trigger(event):
    result = decide(
        event_name=event,
        is_full=False,
        progress=progress(4, completed_at="2026-10-05T04:36:22Z"),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, 2, 40, tzinfo=timezone.utc),
    )
    assert result["action"] == "close"
    assert result["title"] == alert.WEEKLY_TITLE
    assert "2026-10-05T04:36:22Z" in result["message"]


def test_completion_before_last_alert_does_not_close_weekly_issue():
    result = decide(
        event_name="workflow_dispatch",
        is_full=False,
        progress=progress(4, completed_at="2026-10-01T00:00:00Z"),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
    )
    assert result["action"] == "none"


def test_completed_handoff_recovers_its_own_publish_failure():
    result = decide(
        run_attempt=2, results=dict(OK, sync="skipped"), progress=progress(2),
        published_progress=progress(4, completed_at="2026-10-01T00:00:00Z"),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
        run_url="https://github.com/owner/core/actions/runs/1234",
        weekly_issue_last_alert_run_url="https://github.com/owner/core/actions/runs/1234",
    )
    assert result["action"] == "close"
    assert result["title"] == alert.WEEKLY_TITLE


@pytest.mark.parametrize("attempt,origin", [(1, "1234"), (2, "5678"), (2, "")])
def test_recovery_requires_current_run_in_latest_alert(attempt, origin):
    result = decide(
        event_name="workflow_dispatch", run_attempt=attempt,
        results=dict(OK, sync="skipped" if attempt > 1 else "success"),
        progress=progress(4, completed_at="2026-10-01T00:00:00Z"),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
        run_url="https://github.com/owner/core/actions/runs/1234",
        weekly_issue_last_alert_run_url=f"https://github.com/owner/core/actions/runs/{origin}" if origin else "",
    )
    assert result["action"] == "none"


def test_incomplete_handoff_cannot_use_originating_failure_exception():
    result = decide(
        run_attempt=2, results=dict(OK, sync="skipped"),
        progress=progress(4, completed_at="2026-10-05T04:36:22Z"),
        published_progress=progress(2),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
        run_url="https://github.com/owner/core/actions/runs/1234",
        weekly_issue_last_alert_run_url="https://github.com/owner/core/actions/runs/1234",
    )
    assert result["action"] == "none"


@pytest.mark.parametrize("attempt", [1, 2])
def test_skip_discovery_never_closes_weekly_issue(attempt):
    result = decide(
        event_name="workflow_dispatch", is_full=False, skip_discovery=True,
        run_attempt=attempt, results=dict(OK, sync="skipped" if attempt > 1 else "success"),
        progress=progress(4, completed_at="2026-10-05T04:36:22Z"),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
        run_url="https://github.com/owner/core/actions/runs/1234",
        weekly_issue_last_alert_run_url="https://github.com/owner/core/actions/runs/1234",
    )
    assert result["action"] == "none"


def test_completion_does_not_close_when_this_run_did_not_succeed():
    result = decide(
        results={"preflight": "success", "sync": "success", "publish": "cancelled"},
        progress=progress(4, completed_at="2026-10-05T04:36:22Z"),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
    )
    assert result["action"] == "none"


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
def test_old_incomplete_handoff_cannot_close_latest_main_completion(event):
    result = decide(
        event_name=event,
        run_attempt=2,
        results=dict(OK, sync="skipped"),
        progress=progress(4, completed_at="2026-10-05T04:36:22Z"),
        published_progress=progress(2),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
    )
    assert result["action"] == "none"


@pytest.mark.parametrize("published", [None, progress(4, completed_at="2026-10-01T00:00:00Z")])
def test_full_run_requires_published_completion_after_last_alert(published):
    result = decide(
        progress=progress(4, completed_at="2026-10-05T04:36:22Z"),
        published_progress=published,
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
    )
    assert result["action"] == "none"


def test_published_completion_can_close_after_main_starts_another_cycle():
    result = decide(
        progress=progress(2),
        published_progress=progress(4, completed_at="2026-10-05T04:36:22Z"),
        weekly_issue_last_alert_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
    )
    assert result["action"] == "close"
    assert result["title"] == alert.WEEKLY_TITLE
    assert "4/4" in result["message"]


def test_missing_published_progress_still_allows_daily_recovery():
    result = decide(is_full=False, published_progress=None)
    assert result["action"] == "close"
    assert result["title"] == alert.DAILY_TITLE


@pytest.mark.parametrize("is_full,title", [(True, alert.WEEKLY_TITLE), (False, alert.DAILY_TITLE)])
def test_scheduled_job_failure_still_reports(is_full, title):
    result = decide(is_full=is_full, results=dict(OK, sync="failure"))
    assert result == {"action": "report", "title": title,
                      "scope": "weekly full sync" if is_full else "daily sync"}


def test_manual_failure_is_not_reported():
    assert decide(event_name="workflow_dispatch", results=dict(OK, sync="failure"))["action"] == "none"


def test_overdue_cycle_is_flagged_on_schedule_only():
    stale = progress(2, started_days_ago=alert.DEFAULT_MAX_CYCLE_DAYS + 1)
    result = decide(progress=stale)
    assert result["action"] == "flag"
    assert result["title"] == alert.WEEKLY_TITLE
    assert "2/4" in result["message"]
    assert decide(event_name="workflow_dispatch", progress=stale)["action"] == "none"


def test_max_cycle_days_is_configurable():
    four_days = progress(2, started_days_ago=4)
    assert decide(progress=four_days)["action"] == "none"
    assert decide(progress=four_days, max_cycle_days=3)["action"] == "flag"


def test_successful_scheduled_daily_run_closes_daily_issue():
    result = decide(is_full=False, progress=progress(4, completed_at="2026-09-01T00:00:00Z"))
    assert result["action"] == "close"
    assert result["title"] == alert.DAILY_TITLE


def test_rerun_with_skipped_sync_counts_as_success():
    results = dict(OK, sync="skipped")
    assert decide(is_full=False, results=results, run_attempt=2)["action"] == "close"
    assert decide(is_full=False, results=results, run_attempt=1)["action"] == "none"


def test_full_run_without_progress_file_is_left_alone():
    assert decide(progress=None)["action"] == "none"


def test_parse_time_treats_naive_timestamps_as_utc():
    assert alert.parse_time("2026-10-05T04:36:22") == datetime(2026, 10, 5, 4, 36, 22, tzinfo=timezone.utc)
    assert alert.parse_time("") is None


def test_load_progress_handles_missing_file(tmp_path):
    assert alert.load_progress(None) is None
    assert alert.load_progress(str(tmp_path / "missing.json")) is None


def test_load_progress_propagates_malformed_json(tmp_path):
    path = tmp_path / "progress.json"
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        alert.load_progress(str(path))


def run_cli(capsys, *args):
    assert alert.main(list(args)) == 0
    return json.loads(capsys.readouterr().out)


def test_cli_reads_progress_file(tmp_path, capsys):
    path = tmp_path / "progress.json"
    path.write_text(json.dumps(progress(4, completed_at="2026-10-05T04:36:22Z")), encoding="utf-8")
    decision = run_cli(
        capsys, "--event-name", "workflow_dispatch", "--is-full", "true",
        "--preflight-result", "success", "--sync-result", "success", "--publish-result", "success",
        "--progress", str(path), "--published-progress", str(path),
        "--weekly-issue-last-alert-at", "2026-10-04T02:40:00Z",
        "--max-cycle-days", "", "--now", NOW.isoformat(),
    )
    assert decision["action"] == "close"


def test_cli_applies_max_cycle_days_and_defaults_now(tmp_path, capsys):
    path = tmp_path / "progress.json"
    stale = progress(2)
    stale["started_at"] = "2020-01-01T00:00:00Z"
    path.write_text(json.dumps(stale), encoding="utf-8")
    decision = run_cli(
        capsys, "--event-name", "schedule", "--is-full", "true",
        "--preflight-result", "success", "--sync-result", "success", "--publish-result", "success",
        "--run-attempt", "1", "--progress", str(path), "--max-cycle-days", "30",
    )
    assert decision["action"] == "flag"
    assert "30 days" in decision["message"]


def test_cli_rejects_non_positive_max_cycle_days(capsys):
    with pytest.raises(SystemExit) as excinfo:
        alert.main(["--event-name", "schedule", "--is-full", "true", "--max-cycle-days", "0"])
    assert excinfo.value.code == 2


def test_script_entry_point_runs(tmp_path):
    output = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "sync_alert_decision.py"),
         "--event-name", "workflow_dispatch", "--is-full", "false",
         "--progress", str(tmp_path / "missing.json")],
        capture_output=True, text=True, check=True,
    ).stdout
    assert json.loads(output)["action"] == "none"


@pytest.mark.parametrize("event,skip,sync,action", [
    ("schedule", "false", "failure", "report"),
    ("workflow_dispatch", "false", "failure", "none"),
    ("workflow_dispatch", "true", "success", "none"),
])
def test_cli_handles_decisive_outcome_with_unreadable_progress(tmp_path, capsys, event, skip, sync, action):
    path = tmp_path / "progress.json"
    path.write_text("{", encoding="utf-8")
    decision = run_cli(
        capsys, "--event-name", event, "--is-full", "true", "--skip-discovery", skip,
        "--preflight-result", "success", "--sync-result", sync,
        "--publish-result", "skipped" if sync == "failure" else "success",
        "--progress", str(path), "--published-progress", str(path),
    )
    assert decision["action"] == action
    if action == "report":
        assert decision["title"] == alert.WEEKLY_TITLE


def test_cli_still_rejects_corrupt_progress_when_judging_cycle(tmp_path, capsys):
    path = tmp_path / "progress.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        run_cli(
            capsys, "--event-name", "schedule", "--is-full", "true",
            "--preflight-result", "success", "--sync-result", "success",
            "--publish-result", "success", "--progress", str(path),
        )
