from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

import yaml

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_SITE = "https://majiayu000.github.io/claude-skill-registry/"


def read_repo_file(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_homepage_declares_main_registry_as_its_public_identity():
    homepage = read_repo_file("docs/index.html")

    assert f'<link rel="canonical" href="{PUBLIC_SITE}">' in homepage
    assert '<meta property="og:type" content="website">' in homepage
    assert '<meta property="og:title" content="Claude Skills Registry">' in homepage
    assert f'<meta property="og:url" content="{PUBLIC_SITE}">' in homepage
    assert '<meta name="twitter:card" content="summary_large_image">' in homepage
    assert '<meta name="twitter:title" content="Claude Skills Registry">' in homepage


def test_choose_a_skill_guide_matches_the_current_installation_path():
    guide = read_repo_file("docs/choose-a-skill.html")

    assert "npx skills add https://github.com/anthropics/skills/tree/main/skills/docx" in guide
    assert "npx skills list" in guide
    assert 'href="guides/code-review.html"' in guide
    assert 'href="https://github.com/majiayu000/spellbook#quick-start"' in guide
    assert "sk install" not in guide


def test_robots_and_sitemap_publish_only_the_main_registry_url():
    robots = read_repo_file("docs/robots.txt")
    sitemap = ElementTree.fromstring(read_repo_file("docs/sitemap.xml"))
    namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locations = [node.text for node in sitemap.findall("sm:url/sm:loc", namespace)]

    assert robots == (
        "User-agent: *\n"
        "Allow: /\n"
        f"Sitemap: {PUBLIC_SITE}sitemap.xml\n"
    )
    assert locations == [
        PUBLIC_SITE,
        f"{PUBLIC_SITE}reports/skill-drift-2026-10/",
    ]


def test_core_build_generates_artifacts_without_deploying_duplicate_pages():
    workflow_text = read_repo_file(".github/workflows/build-index.yml")
    workflow = yaml.safe_load(workflow_text)
    permissions = workflow["permissions"]
    step_uses = [
        step.get("uses", "")
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
    ]

    assert permissions["contents"] == "read"
    assert permissions["actions"] == "read"
    assert "pages" not in permissions
    assert "id-token" not in permissions
    assert "deploy-pages" not in workflow["jobs"]
    assert not any("configure-pages" in use for use in step_uses)
    assert not any("upload-pages-artifact" in use for use in step_uses)
    assert not any("deploy-pages" in use for use in step_uses)


def test_plugin_submission_guide_is_visible_with_or_without_plugins():
    links = []
    divs = []

    class PluginLinks(HTMLParser):
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "div":
                divs.append(attrs.get("id"))
            if tag == "a" and "href" in attrs and "plugins-section" in divs:
                links.append((attrs, tuple(divs)))

        def handle_endtag(self, tag):
            if tag == "div":
                divs.pop()

    page = PluginLinks()
    page.feed(read_repo_file("docs/index.html"))
    core = "https://github.com/majiayu000/claude-skill-registry-core"
    url = f"{core}/blob/main/docs/CONTRIBUTION_GUIDE.md#plugin-submissions"
    assert not any("/issues" in attrs["href"] for attrs, _ in links)
    [(link, parents)] = [(attrs, path) for attrs, path in links if attrs["href"] == url]
    assert {"plugins-empty", "plugins-list"}.isdisjoint(parents)
    assert {"noopener", "noreferrer"}.issubset(link["rel"].split())

    guide = read_repo_file("docs/CONTRIBUTION_GUIDE.md")
    section = guide.split("### Plugin submissions\n", 1)[1].split("\n#", 1)[0]
    assert f"({core}/issues/new?template=add-skill.yml)" in section
    assert "[Plugin]" in section
    assert "manual review" in section
