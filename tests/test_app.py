import asyncio
import configparser
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from actionpulse.api import GitHubAPIError
from actionpulse.app import (
    ActionPulseApp,
    bundled_config_path,
    default_config_path,
    resolve_repository,
    resolve_repositories,
)
from actionpulse.widgets import MAX_LOG_DISPLAY_LINES, ActionLogView, RunDetails


class FakeGitHubService:
    has_token = True

    def __init__(self, status="completed", rerun_error=None):
        self.rerun_calls = []
        self.status = status
        self.rerun_error = rerun_error

    async def get_workflow_runs(self, owner, repo):
        return [
            {
                "id": 123,
                "name": "CI",
                "status": self.status,
                "conclusion": "success" if self.status == "completed" else None,
                "event": "push",
                "actor": {"login": "octocat"},
                "head_sha": "abcdef012345",
                "head_branch": "main",
                "run_started_at": "2026-12-08T10:00:00Z",
                "updated_at": "2026-12-08T10:01:00Z",
                "created_at": "2026-12-08T10:00:00Z",
                "html_url": "https://github.com/owner/repo/actions/runs/123",
            },
            {
                "id": 124,
                "name": "Lint",
                "status": "completed",
                "conclusion": "success",
                "event": "pull_request",
                "actor": {"login": "contributor"},
                "head_sha": "123456abcdef",
                "head_branch": "feature",
                "run_started_at": "2026-12-08T10:00:00Z",
                "updated_at": "2026-12-08T10:02:00Z",
                "created_at": "2026-12-08T10:00:00Z",
                "html_url": "https://github.com/owner/repo/actions/runs/124",
            },
        ]

    async def get_workflow_jobs(self, owner, repo, run_id):
        return [
            {
                "id": 99,
                "name": "build",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-08T10:00:00Z",
                "completed_at": "2026-12-08T10:01:00Z",
                "steps": [
                    {
                        "number": 1,
                        "name": "Checkout",
                        "status": "completed",
                        "conclusion": "success",
                        "started_at": "2026-12-08T10:00:00Z",
                        "completed_at": "2026-12-08T10:00:05Z",
                    }
                ],
            }
        ]

    async def get_job_logs(self, owner, repo, job_id):
        return "2026-12-08 build started\n2026-12-08 build failed\n"

    async def rerun_workflow(self, owner, repo, run_id):
        self.rerun_calls.append(run_id)
        if self.rerun_error:
            raise self.rerun_error
        return True


class RepositoryConfigTests(unittest.TestCase):
    def test_cli_repository_takes_precedence(self):
        self.assertEqual(
            resolve_repository("cli/repo", Path("missing.ini")), "cli/repo"
        )

    def test_repository_is_read_from_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.ini"
            path.write_text("[github]\nrepository = configured/repo\n", encoding="utf-8")
            self.assertEqual(resolve_repository(None, path), "configured/repo")

    def test_bundled_default_config_repository_is_used(self):
        config = configparser.ConfigParser()
        config.read(bundled_config_path(), encoding="utf-8")
        expected_repository = config["github"]["repository"]
        with tempfile.TemporaryDirectory() as directory:
            user_config = Path(directory) / "missing.ini"
            with patch("actionpulse.app.default_config_path", return_value=user_config):
                self.assertEqual(
                    resolve_repository(None, user_config),
                    expected_repository,
                )
        self.assertTrue(bundled_config_path().is_file())

    def test_missing_repository_requires_explicit_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "No repository configured"):
                resolve_repository(None, Path(directory) / "missing.ini")

    def test_invalid_repository_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "OWNER/REPO"):
            resolve_repository("invalid", Path("unused.ini"))

    def test_multiple_repositories_are_read_from_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.ini"
            path.write_text(
                "[github]\n"
                "repository = owner/primary\n"
                "repositories = owner/primary, owner/secondary\n",
                encoding="utf-8",
            )
            self.assertEqual(
                resolve_repositories(None, path),
                ["owner/primary", "owner/secondary"],
            )

    def test_invalid_repository_in_repository_list_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.ini"
            path.write_text(
                "[github]\nrepository = owner/primary\nrepositories = invalid\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "Invalid repository"):
                resolve_repositories(None, path)

    def test_malformed_config_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.ini"
            path.write_text("[github\nrepository = broken\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Could not read config file"):
                resolve_repository(None, path)


class ActionPulseAppTests(unittest.IsolatedAsyncioTestCase):
    async def run_app(self, service):
        app = ActionPulseApp("owner", "repo")
        app.api = service
        return app

    async def test_selected_run_shows_metadata_and_jobs(self):
        app = await self.run_app(FakeGitHubService())
        async with app.run_test() as pilot:
            await pilot.pause()
            rendered = app.query_one(RunDetails).render().plain
            self.assertIn("Trigger: push", rendered)
            self.assertIn("Actor: octocat", rendered)
            self.assertIn("Commit: abcdef012345", rendered)
            self.assertIn("Duration: 1m 0s", rendered)
            self.assertIn("build — success", rendered)
            self.assertIn("Checkout — success", rendered)

    async def test_highlighting_another_run_updates_details(self):
        app = await self.run_app(FakeGitHubService())
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("down")
            await pilot.pause()
            rendered = app.query_one(RunDetails).render().plain
            self.assertIn("Run: 124", rendered)
            self.assertIn("Actor: contributor", rendered)
            self.assertIn("Trigger: pull_request", rendered)

    async def test_stale_row_highlight_is_ignored(self):
        app = await self.run_app(FakeGitHubService())
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.query_one("#runs_table")
            await app.on_data_table_row_highlighted(
                SimpleNamespace(data_table=table, cursor_row=table.row_count + 5)
            )

    async def test_rerun_requires_confirmation(self):
        service = FakeGitHubService()
        app = await self.run_app(service)
        async with app.run_test() as pilot:
            await pilot.pause()
            task = asyncio.create_task(app.action_rerun())
            await pilot.pause()
            await pilot.click("#cancel")
            await task
            self.assertEqual(service.rerun_calls, [])

    async def test_confirmed_rerun_is_sent_once(self):
        service = FakeGitHubService()
        app = await self.run_app(service)
        async with app.run_test() as pilot:
            await pilot.pause()
            task = asyncio.create_task(app.action_rerun())
            await pilot.pause()
            await pilot.click("#confirm")
            await task
            self.assertEqual(service.rerun_calls, [123])

    async def test_active_run_cannot_be_rerun(self):
        service = FakeGitHubService(status="in_progress")
        app = await self.run_app(service)
        async with app.run_test() as pilot:
            await pilot.pause()
            await app.action_rerun()
            self.assertEqual(service.rerun_calls, [])
            self.assertFalse(app._rerun_confirmation_open)

    async def test_rerun_api_error_is_reported_without_retry(self):
        service = FakeGitHubService(
            rerun_error=GitHubAPIError("GitHub denied access.")
        )
        app = await self.run_app(service)
        async with app.run_test() as pilot:
            await pilot.pause()
            task = asyncio.create_task(app.action_rerun())
            await pilot.pause()
            await pilot.click("#confirm")
            await task
            self.assertEqual(service.rerun_calls, [123])
            self.assertFalse(app._rerun_in_progress)

    async def test_job_logs_can_be_loaded_and_filtered(self):
        app = await self.run_app(FakeGitHubService())
        async with app.run_test() as pilot:
            await pilot.pause()
            await app.action_load_logs()
            log_view = app.query_one("#log_view")
            log_view.set_filter("failed")
            await pilot.pause()
            self.assertTrue(
                any("build failed" in line.lower() for line in log_view.lines)
            )
            self.assertFalse(
                any("build started" in line.lower() for line in log_view.lines)
            )

    async def test_log_view_caps_retained_lines(self):
        app = await self.run_app(FakeGitHubService())
        async with app.run_test() as pilot:
            await pilot.pause()
            log_view = app.query_one(ActionLogView)
            log_view.set_log_lines([str(index) for index in range(MAX_LOG_DISPLAY_LINES + 5)])
            self.assertEqual(len(log_view._log_lines), MAX_LOG_DISPLAY_LINES)
            self.assertIn("display truncated", log_view._log_lines[-1])
            with patch("actionpulse.widgets.MAX_LOG_DISPLAY_CHARS", 8):
                log_view.set_log_lines(["12345678", "more"])
            self.assertEqual(
                log_view._log_lines[-1],
                "[ActionPulse: log display truncated by size limit]",
            )

    async def test_run_filter_matches_workflow_and_branch(self):
        app = await self.run_app(FakeGitHubService())
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("f", "l", "i", "n", "t")
            await pilot.pause()
            table = app.query_one("#runs_table")
            self.assertEqual(table.row_count, 1)
            self.assertEqual(table.get_row_at(0)[0], "124")

    async def test_sort_runs_orders_by_workflow_name(self):
        app = await self.run_app(FakeGitHubService())
        async with app.run_test() as pilot:
            await pilot.pause()
            app._runs_by_id = {
                "124": {"id": 124, "name": "Zulu", "status": "completed"},
                "123": {"id": 123, "name": "Alpha", "status": "completed"},
            }
            app._sort_mode = "created"
            await app.action_sort_runs()
            table = app.query_one("#runs_table")
            self.assertEqual(table.get_row_at(0)[0], "123")

    async def test_home_and_end_navigate_run_table(self):
        app = await self.run_app(FakeGitHubService())
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.query_one("#runs_table")
            await pilot.press("ctrl+end")
            await pilot.pause()
            self.assertEqual(table.cursor_row, 1)
            await pilot.press("ctrl+home")
            await pilot.pause()
            self.assertEqual(table.cursor_row, 0)

    async def test_polling_merges_recent_runs_with_loaded_history(self):
        service = FakeGitHubService()
        app = await self.run_app(service)
        async with app.run_test() as pilot:
            await pilot.pause()

            async def recent_runs(owner, repo):
                return [
                    {"id": 125, "name": "New", "status": "queued"},
                    {"id": 123, "name": "CI", "status": "in_progress"},
                ]

            service.get_recent_workflow_runs = recent_runs
            with patch.object(service, "get_workflow_runs") as full_load:
                await app.poll_runs()
            full_load.assert_not_called()
            self.assertEqual(list(app._runs_by_id), ["125", "123", "124"])
            self.assertEqual(app._runs_by_id["123"]["status"], "in_progress")
            self.assertEqual(app.query_one("#runs_table").row_count, 3)

            await app.action_refresh()
            self.assertEqual(list(app._runs_by_id), ["123", "124"])

    async def test_polling_does_a_full_load_until_runs_are_available(self):
        service = FakeGitHubService()
        app = await self.run_app(service)
        async with app.run_test() as pilot:
            await pilot.pause()
            app._runs_by_id.clear()
            await app.poll_runs()
            self.assertEqual(list(app._runs_by_id), ["123", "124"])

    async def test_poll_finishing_after_repository_switch_is_ignored(self):
        service = FakeGitHubService()
        app = ActionPulseApp(
            "owner", "primary", repositories=["owner/primary", "owner/secondary"]
        )
        app.api = service
        async with app.run_test() as pilot:
            await pilot.pause()
            started, release = asyncio.Event(), asyncio.Event()

            async def recent_runs(owner, repo):
                started.set()
                await release.wait()
                return [{"id": 999, "name": "Primary only", "status": "queued"}]

            service.get_recent_workflow_runs = recent_runs
            poll = asyncio.create_task(app.poll_runs())
            await started.wait()
            await app.action_next_repository()
            release.set()
            await poll
            self.assertEqual(app.repo, "secondary")
            self.assertNotIn("999", app._runs_by_id)

    async def test_next_repository_switches_context(self):
        app = ActionPulseApp(
            "owner",
            "primary",
            repositories=["owner/primary", "owner/secondary"],
        )
        app.api = FakeGitHubService()
        async with app.run_test() as pilot:
            await pilot.pause()
            await app.action_next_repository()
            await pilot.pause()
            self.assertEqual(app.owner, "owner")
            self.assertEqual(app.repo, "secondary")


if __name__ == "__main__":
    unittest.main()
