"""Official skill publishers, defined once in policy/official-sources.json."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

OFFICIAL_SOURCES_PATH = Path(__file__).resolve().parent.parent / "policy" / "official-sources.json"
_OWNER_RE = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
_REPO_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")


def _valid_owner(owner: str) -> bool:
    return bool(_OWNER_RE.fullmatch(owner)) and owner.lower() != "local"


@lru_cache(maxsize=None)
def load_official_owners(path: Path = OFFICIAL_SOURCES_PATH) -> frozenset[str]:
    """Load the GitHub owners whose repositories publish official skills."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    owners = payload.get("owners") if isinstance(payload, dict) else None
    if not isinstance(owners, list) or not owners or not all(
        isinstance(owner, str) and _valid_owner(owner.strip()) for owner in owners
    ):
        raise ValueError(f"{path}: owners must be a nonempty list of GitHub owner names")
    return frozenset(owner.strip().lower() for owner in owners)


def is_official_repo(repo: str) -> bool:
    """Return whether a repo belongs to an owner listed in the official-sources policy."""
    if not isinstance(repo, str):
        return False
    value = repo.strip().removeprefix("https://github.com/").removesuffix("/")
    owner, separator, name = value.partition("/")
    return (
        bool(separator)
        and _valid_owner(owner)
        and bool(_REPO_NAME_RE.fullmatch(name))
        and name not in {".", ".."}
        and owner.lower() in load_official_owners()
    )
