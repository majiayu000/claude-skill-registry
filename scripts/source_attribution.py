"""Reviewed source-specific attribution corrections (never install aliases)."""

# Data PR #119 established the original project attribution. The separately
# discovered copy's own SKILL.md names the same author/repository (v0.5.10).
_COPY_REPO = "atawurrahmantanvir/motion-showcase"
_COPY_PATH = "skill-collection/github/gnawbit--tabretake/SKILL.md"
_ORIGIN_NOTE = (
    "Original author and project: gnawbit (https://github.com/gnawbit/tabretake). "
    "This archive is a separate source copy."
)


def correct_source_attribution(
    metadata: dict, *, repo: str, path: str, branch: str
) -> dict:
    """Correct only the reviewed source; retain all source and license fields."""
    if not isinstance(repo, str) or (repo.lower(), path, branch) != (_COPY_REPO, _COPY_PATH, "main"):
        return metadata
    note = metadata.get("permission_note") or ""
    if _ORIGIN_NOTE not in note:
        note = f"{note} {_ORIGIN_NOTE}".strip()
    return {**metadata, "author": "gnawbit", "permission_note": note}
