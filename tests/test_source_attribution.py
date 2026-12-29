"""A reviewed attribution is independent of the archive/install location."""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from rebuild_registry import scan_skills
from sync_download_support import build_archived_skill_metadata

COPY = "AtawurRahmanTanvir/motion-showcase"
PATH = "skill-collection/github/gnawbit--tabretake/SKILL.md"
ORIGINAL = "gnawbit/tabretake"
ORIGIN = "https://github.com/gnawbit/tabretake"
NOTE = "Respect the existing attribution requirements."


def imported(repo, path, branch, author="", note=NOTE):
    return build_archived_skill_metadata(
        {"author": author, "permission_note": note, "license": "MIT"},
        name="tabretake", repo=repo, resolved_path=path, branch=branch,
        dir_name="archive", bundled_files=[],
    )


def test_fresh_import_corrects_exact_source_only():
    record = imported(COPY, PATH, "main")
    assert record["author"] == "gnawbit"
    assert record["repo"] == COPY and record["path"] == PATH
    assert record["source_url"] == f"https://github.com/{COPY}/blob/main/{PATH}"
    assert record["license"] == "MIT"
    assert record["permission_note"].startswith(NOTE)
    assert ORIGIN in record["permission_note"]
    assert imported(COPY, PATH, "main", note=record["permission_note"]) == record
    for repo, path, branch in [
        (ORIGINAL, "SKILL.md", "main"), (COPY, "other/SKILL.md", "main"),
        (COPY, PATH, "other"), ("another/tabretake", PATH, "main")
    ]:
        control = imported(repo, path, branch, author="unrelated")
        assert control["author"] == "unrelated"
        assert control["permission_note"] == NOTE


def test_existing_archive_rebuild_is_repeatable_and_nonmutating(tmp_path):
    def archive(directory, metadata):
        folder = tmp_path / "other" / directory
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("---\nname: tabretake\ndescription: demo\n---\n")
        (folder / "metadata.json").write_text(json.dumps(metadata))
    stale = imported(COPY, PATH, "main")
    stale["author"] = "AtawurRahmanTanvir"
    stale["permission_note"] = NOTE
    archive("copy", stale)
    archive("original", imported(ORIGINAL, "SKILL.md", "main", author="gnawbit"))
    archive("unrelated", imported("another/tabretake", "SKILL.md", "main", author="unrelated"))
    def snapshot():
        return {str(p.relative_to(tmp_path)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in tmp_path.rglob("*") if p.is_file()}
    before = snapshot()
    rows = {row["repo"]: row for row in scan_skills(tmp_path)}
    assert set(rows) == {COPY, ORIGINAL, "another/tabretake"}
    assert rows[COPY]["author"] == "gnawbit"
    assert ORIGIN in rows[COPY]["permission_note"]
    assert rows[COPY]["source_url"] == stale["source_url"]
    assert rows[ORIGINAL]["permission_note"] == NOTE
    assert rows["another/tabretake"]["author"] == "unrelated"
    assert {row["repo"]: row for row in scan_skills(tmp_path)} == rows
    assert before == snapshot()
