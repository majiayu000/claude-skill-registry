"""Source-only install pin evidence, separate from verified discovery."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

import yaml

SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
ROOT_PIN_STATUSES = ("root_source", "root_source_unavailable")


def frontmatter_identity(data: bytes) -> tuple[str, str] | None:
    """Return (name, description) when they satisfy the discovery index rules."""
    from utils import split_frontmatter_content

    try:
        raw, _ = split_frontmatter_content(data.decode("utf-8"))
        meta = yaml.safe_load(raw) if raw is not None else None
    except (UnicodeDecodeError, yaml.YAMLError):
        return None
    if not isinstance(meta, dict):
        return None
    name, description = meta.get("name"), meta.get("description")
    if not isinstance(name, str) or not SKILL_NAME_RE.fullmatch(name) or len(name) > 64:
        return None
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        return None
    return name, description.strip()


def root_identity(data):
    """Require explicit unique frontmatter keys for root source selection."""
    identity = frontmatter_identity(data)
    if not identity:
        return None
    from utils import split_frontmatter_content

    raw, _ = split_frontmatter_content(data.decode("utf-8"))
    try:
        node = yaml.compose(raw, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return None
    if not isinstance(node, yaml.MappingNode):
        return None
    keys = [key.value for key, _ in node.value
            if isinstance(key, yaml.ScalarNode) and key.tag == "tag:yaml.org,2002:str"]
    if len(keys) != len(node.value) or len(keys) != len(set(keys)) or not {"name", "description"} <= set(keys):
        return None
    return identity


def root_pin_checked_at(pin):
    """Parse timezone-aware root pin observation times without using wall clock."""
    value = pin.get("checked_at")
    if not isinstance(value, str):
        return None
    try:
        observed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return observed if observed.utcoffset() is not None else None


def root_source_matches(record, pin, data):
    """Bind cached root selection to the exact record and archived identity."""
    identity = root_identity(data)
    commit = pin.get("commit")
    return bool(root_pin_checked_at(pin) and identity and pin.get("name") == identity[0] == record.get("name")
                and record.get("path", "") in ("", "SKILL.md")
                and pin.get("path") == "SKILL.md"
                and pin.get("repo") == record.get("repo")
                and pin.get("branch") == (record.get("branch") or "main")
                and isinstance(commit, str) and COMMIT_RE.fullmatch(commit))


def root_source_result(entries, record, commit, data):
    """Pin only a single regular root skill in the complete recursive tree.

    A name-only CLI listing can collapse mirrors; never infer uniqueness from
    it. Symlinks and gitlinks could hide additional selection candidates.
    """
    unavailable = {"status": "root_source_unavailable"}
    identity = root_identity(data)
    if not identity or not isinstance(commit, str) or not COMMIT_RE.fullmatch(commit):
        return unavailable
    if record.get("name") != identity[0] or record.get("path", "") not in ("", "SKILL.md"):
        return unavailable
    paths = set()
    skill_paths = []
    for entry in entries:
        path = entry.get("path")
        sha = entry.get("sha")
        if (not isinstance(path, str) or not path or "\\" in path
                or any(part in ("", ".", "..") for part in path.split("/"))
                or path.casefold() in paths or not isinstance(sha, str) or not COMMIT_RE.fullmatch(sha)):
            return unavailable
        paths.add(path.casefold())
        kind, mode = entry.get("type"), entry.get("mode")
        if (kind, mode) not in (("blob", "100644"), ("blob", "100755"), ("tree", "040000")):
            return unavailable
        if path.rsplit("/", 1)[-1].casefold() == "skill.md":
            skill_paths.append(path)
    if skill_paths != ["SKILL.md"]:
        return unavailable
    return {"status": "root_source", "path": "SKILL.md", "commit": commit, "name": identity[0]}


def skill_directory(path: str) -> str:
    """The CLI takes a folder; catalog paths can be folders or SKILL.md files."""
    path = path.strip("/")
    parent, _, name = path.rpartition("/")
    return parent if name.casefold() == "skill.md" else path


def current_install_pin(record, pin, archive_source):
    """Publish a cached pin only for the current archived bytes behind this guide.

    ``pinned`` pins back the verified discovery install; ``bundled_files`` pins
    and ``root_source`` pins only fix the source install command to the commit whose SKILL.md matched.
    """
    archive_path = record.get("archive_path")
    if not isinstance(pin, dict):
        return None
    commit = pin.get("commit")
    if (pin.get("status") not in ("pinned", "bundled_files", "root_source")
            or not isinstance(commit, str) or not COMMIT_RE.fullmatch(commit)
            or archive_source is None or not archive_path):
        return None
    if pin.get("archive_path") != archive_path or pin.get("repo") != record.get("repo"):
        return None
    if pin["status"] == "bundled_files" and not skill_directory(str(pin.get("path") or "")):
        return None  # A missing or repository-root path cannot identify a bundle directory.
    root = Path(archive_source).resolve()
    source = (root / archive_path).resolve()
    if not source.is_relative_to(root) or not source.is_file():
        return None
    data = source.read_bytes()
    if pin["status"] == "root_source" and not root_source_matches(record, pin, data):
        return None
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    return pin if pin.get("digest") == digest else None
