"""Side-effect-free detection of skill dependencies on bundled assets."""

from __future__ import annotations

import re

BUNDLED_DIR_ALLOWLIST = {
    "bin",
    "connectors",
    "references",
    "resources",
    "reference",
    "scripts",
    "assets",
    "knowledge",
    "templates",
    "examples",
    "prompts",
    "rules",
    "src",
}

BUNDLED_ROOT_FILE_ALLOWLIST = {
    "audit.md",
    "config.json",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "requirements.txt",
    "pyproject.toml",
    "setup.md",
    "uv.lock",
    "README.md",
    "LICENSE",
    "LICENSE.md",
    "NOTICE",
    "NOTICE.md",
    "NOTICE.txt",
}

# Quoted URLs may contain shell punctuation. Keep a local path immediately
# after an unquoted logical or pipeline operator visible to the asset check.
_URL_RE = re.compile(
    r"""(?:"https?://(?:\\[^\n]|[^"\\\n])*"|'https?://[^'\n]*'|https?://(?:(?!(?:&&|\|\|?)(?:\./)?[a-z0-9_.-]+/)\S)+)""",
    re.IGNORECASE,
)
_ABSOLUTE_PATH_RE = re.compile(
    r"""(?<![a-z0-9_.~${})/\\-])(?:"(?:~?/|[a-z]:[\\/])[^"\n]*"|'(?:~?/|[a-z]:[\\/])[^'\n]*'|(?:~?/|[a-z]:[\\/])(?:\\[^\n]|[^\s`"'<>()\[\]&|;])*)""",
    re.IGNORECASE,
)


def requires_complete_bundled_archive(skill_content: str) -> bool:
    """Return True when SKILL.md explicitly depends on bundled support files.

    Only directory-scoped references count as a dependency. A bare filename such as
    ``package.json`` or ``auth.py`` normally names a file in the repository the skill
    operates on, so it is no evidence that the skill ships that file itself.
    Absolute and home-relative paths name external installations, not files
    relative to the skill directory.
    """
    without_urls = _URL_RE.sub("", skill_content or "")
    normalized = _ABSOLUTE_PATH_RE.sub("", without_urls).lower().replace("\\", "/")
    for dirname in BUNDLED_DIR_ALLOWLIST:
        if re.search(rf"(?<![a-z0-9_.-]){re.escape(dirname)}/", normalized):
            return True
    return bool(re.search(r"(?<![a-z0-9_.-])design-[a-z0-9-]+/", normalized))
