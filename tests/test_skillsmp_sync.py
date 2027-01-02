"""Offline regressions for the public SkillsMP sync entry point."""

from unittest import TestCase
from unittest.mock import call, patch

from crawler.skillsmp_sync import SkillsMPSync


def row(name, path, stars, repo="example/tools"):
    return {
        "name": name,
        "path": path,
        "githubUrl": f"https://github.com/{repo}" if repo else "",
        "stars": stars,
    }


def page(*rows, total=1):
    return {"skills": list(rows), "pagination": {"totalPages": total}}


class SkillsMPSyncTests(TestCase):
    def setUp(self):
        self.syncer = SkillsMPSync()
        self.addCleanup(self.syncer.session.close)
        sleeper = patch("crawler.skillsmp_sync.time.sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_max_counts_unique_eligible_rows_across_pages(self):
        first = row("helper", "tools/one/SKILL.md", 5)
        # The same entry can reappear within a page or at a page boundary.
        pages = [
            page(first, row("too-small", "", 1), first, total=3),
            page(
                row("helper", "tools/one", 12),
                row("missing-repo", "", 8, repo=""),
                row("helper", "tools/two/SKILL.md", 9),
                total=3,
            ),
        ]
        with patch.object(self.syncer, "_request", side_effect=pages) as request:
            skills = self.syncer.sync(max_skills=2, min_stars=3)

        self.assertEqual(
            [(skill["path"], skill["stars"]) for skill in skills],
            [("tools/two", 9), ("tools/one", 5)],
        )
        self.assertEqual(request.call_args_list, [call(page=1, limit=100), call(page=2, limit=100)])

    def test_another_sync_does_not_reuse_prior_results_or_limit(self):
        pages = [page(row("old", "", 10)), page(row("new", "", 4))]
        with patch.object(self.syncer, "_request", side_effect=pages) as request:
            previous = self.syncer.sync(max_skills=1)
            current = self.syncer.sync(max_skills=1)

        self.assertEqual([item["name"] for item in previous], ["old"])
        self.assertEqual([item["name"] for item in current], ["new"])
        self.assertIs(current, self.syncer.skills)
        self.assertEqual(request.call_count, 2)

    def test_exhausted_pages_can_return_fewer_than_the_limit(self):
        duplicate = row("only", "SKILL.md", 3)
        with patch.object(self.syncer, "_request", return_value=page(duplicate, duplicate)) as request:
            skills = self.syncer.sync(max_skills=8)

        self.assertEqual([skill["name"] for skill in skills], ["only"])
        request.assert_called_once_with(page=1, limit=100)

    def test_failed_later_page_cannot_return_partial_catalog(self):
        for failed_page in (None, {}):
            with self.subTest(failed_page=failed_page):
                pages = [page(row("first", "", 10), total=3), failed_page]
                with patch.object(self.syncer, "_request", side_effect=pages) as request:
                    with self.assertRaisesRegex(RuntimeError, "incomplete at page 2 of 3"):
                        self.syncer.sync(max_skills=10)
                self.assertEqual(self.syncer.skills, [])
                self.assertEqual(
                    request.call_args_list, [call(page=1, limit=100), call(page=2, limit=100)]
                )

    def test_first_page_failure_still_returns_empty_for_legacy_fallback(self):
        with patch.object(self.syncer, "_request", return_value=None) as request:
            self.assertEqual(self.syncer.sync(max_skills=10), [])
        request.assert_called_once_with(page=1, limit=100)

    def test_valid_empty_later_page_can_complete_partial_limit(self):
        pages = [page(row("first", "", 10), total=2), page(total=2)]
        with patch.object(self.syncer, "_request", side_effect=pages) as request:
            skills = self.syncer.sync(max_skills=10)
        self.assertEqual([skill["name"] for skill in skills], ["first"])
        self.assertEqual(request.call_count, 2)

    def test_cli_does_not_save_incomplete_catalog(self):
        from crawler.skillsmp_sync import main

        pages = [page(row("first", "", 10), total=2), None]
        with (
            patch("crawler.skillsmp_sync.SkillsMPSync", return_value=self.syncer),
            patch("sys.argv", ["skillsmp_sync.py", "--output", "unused.json"]),
            patch.object(self.syncer, "_request", side_effect=pages),
            patch.object(self.syncer, "save") as save,
        ):
            with self.assertRaisesRegex(RuntimeError, "incomplete at page 2 of 2"):
                main()
            save.assert_not_called()
