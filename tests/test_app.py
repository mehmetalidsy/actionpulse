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
)
from actionpulse.widgets import RunDetails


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
                "name": "build",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-08T10:00:00Z",
                "completed_at": "2026-12-08T10:01:00Z",
                "steps": [
                    {"number": 1, "name": "Checkout", "conclusion": "success"}
                ],
            }
        ]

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


if __name__ == "__main__":
    unittest.main()
