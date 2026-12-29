import argparse
import configparser
import io
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from textual.app import App, ComposeResult
from textual.widgets import Header, Footer, DataTable, Input
from textual.containers import Horizontal, Vertical

from actionpulse import __version__
from actionpulse.api import GitHubAPIError, GitHubService
from actionpulse.dialogs import ConfirmRerun
from actionpulse.widgets import (
    MAX_LOG_DISPLAY_CHARS,
    MAX_LOG_DISPLAY_LINES,
    ActionLogView,
    RunDetails,
    SummaryCard,
    WorkflowTable,
)

CONCLUSION_COLORS = {
    "success": "green",
    "failure": "red",
    "cancelled": "magenta",
    "skipped": "dim",
    "timed_out": "red",
}


class ActionPulseApp(App):
    CSS_PATH = "styles.tcss"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "refresh", "Refresh"),
        ("r,e", "rerun", "Rerun"),
        ("l", "load_logs", "Load logs"),
        ("n", "next_repository", "Next repository"),
        ("/", "focus_log_filter", "Filter logs"),
        ("f", "focus_run_filter", "Filter runs"),
        ("s", "sort_runs", "Sort runs"),
    ]

    def __init__(self, owner: str, repo: str, repositories: list[str] | None = None):
        super().__init__()
        self.owner = owner
        self.repo = repo
        self.repositories = repositories or [f"{owner}/{repo}"]
        self._repository_index = max(
            0,
            next(
                (
                    index
                    for index, repository in enumerate(self.repositories)
                    if repository == f"{owner}/{repo}"
                ),
                0,
            ),
        )
        self.title = "ActionPulse"
        self.sub_title = f"{owner}/{repo}"
        self.api = GitHubService()
        self._runs_by_id: dict[str, dict] = {}
        self._jobs_by_run_id: dict[str, list[dict]] = {}
        self._run_filter_text = ""
        self._sort_mode = "created"
        self._details_request_id = 0
        self._rerun_confirmation_open = False
        self._rerun_in_progress = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield SummaryCard(id="summary_bar")
        with Horizontal(id="runs_layout"):
            with Vertical(id="left_panel"):
                yield Input(placeholder="Filter runs...", id="run_filter")
                yield WorkflowTable(id="runs_table")
            with Vertical(id="right_panel"):
                yield RunDetails(id="run_details")
                yield ActionLogView(id="log_view", highlight=True)
                yield Input(placeholder="Filter logs...", id="log_filter")
        yield Footer()

    async def on_mount(self) -> None:
        table = self.query_one(WorkflowTable)
        table.cursor_type = "row"
        table.focus()
        if not self.api.has_token:
            self.query_one(ActionLogView).write_status(
                "No GitHub token found - running in read-only mode "
                "(set GITHUB_TOKEN or run `gh auth login`).",
                level="info",
            )
        await self.load_runs()
        self.set_interval(5, self.poll_runs)

    async def poll_runs(self) -> None:
        """Refresh the newest runs; older ones are kept from the last full load."""
        await self.load_runs(recent_only=bool(self._runs_by_id))

    async def load_runs(self, *, recent_only: bool = False) -> None:
        table = self.query_one(WorkflowTable)
        summary = self.query_one(SummaryCard)
        log_view = self.query_one(ActionLogView)

        repository = (self.owner, self.repo)
        fetch = (
            self.api.get_recent_workflow_runs
            if recent_only
            else self.api.get_workflow_runs
        )
        try:
            runs = await fetch(*repository)
        except GitHubAPIError as exc:
            log_view.write_status(str(exc), level="error")
            return
        if repository != (self.owner, self.repo):
            return

        if recent_only:
            recent_ids = {str(run.get("id")) for run in runs}
            runs = runs + [
                run
                for run_id, run in self._runs_by_id.items()
                if run_id not in recent_ids
            ]

        selected_id: str | None = None
        row_index = table.cursor_row
        if row_index is not None and 0 <= row_index < table.row_count:
            selected_id = table.get_row_at(row_index)[0]

        success = sum(1 for r in runs if r.get("conclusion") == "success")
        failed = sum(1 for r in runs if r.get("conclusion") == "failure")
        summary.update_stats(len(runs), success, failed)

        latest_runs = {str(run["id"]): run for run in runs if "id" in run}
        for run_id, previous in self._runs_by_id.items():
            latest = latest_runs.get(run_id)
            if latest is None or any(
                previous.get(field) != latest.get(field)
                for field in ("status", "updated_at")
            ):
                self._jobs_by_run_id.pop(run_id, None)
        self._runs_by_id = latest_runs
        await self._render_runs(selected_id)

    def _matching_runs(self) -> list[dict]:
        filter_text = self._run_filter_text.strip().casefold()
        runs = list(self._runs_by_id.values())
        if filter_text:
            def matches(run: dict) -> bool:
                actor = run.get("actor")
                actor_login = actor.get("login", "") if isinstance(actor, dict) else ""
                searchable = " ".join(
                    (
                        str(run.get("id", "")),
                        str(run.get("name", "")),
                        str(run.get("status", "")),
                        str(run.get("conclusion", "")),
                        str(run.get("head_branch", "")),
                        str(run.get("event", "")),
                        str(actor_login),
                    )
                )
                return filter_text in searchable.casefold()

            runs = [run for run in runs if matches(run)]
        if self._sort_mode == "workflow":
            runs.sort(key=lambda run: str(run.get("name", "")).casefold())
        elif self._sort_mode == "status":
            runs.sort(
                key=lambda run: (
                    str(run.get("conclusion") or run.get("status") or "").casefold(),
                    str(run.get("name", "")).casefold(),
                )
            )
        return runs

    async def _render_runs(self, selected_id: str | None = None) -> None:
        table = self.query_one(WorkflowTable)
        table.clear()
        runs = self._matching_runs()
        for run in runs:
            conclusion = run.get("conclusion")
            status = run.get("status", "")
            state = conclusion or status
            color = CONCLUSION_COLORS.get(state, "yellow")
            created = self._format_time(run.get("created_at"))
            table.add_row(
                str(run["id"]),
                (run.get("name") or "workflow")[:30],
                status,
                f"[{color}]{state}[/]",
                run.get("head_branch") or "-",
                created,
            )

        selected_index = 0 if table.row_count else None
        if selected_id is not None:
            for index, row_key in enumerate(table.rows.keys()):
                if table.get_row(row_key)[0] == selected_id:
                    selected_index = index
                    break
        if selected_index is not None:
            table.move_cursor(row=selected_index)
            selected_run_id = str(table.get_row_at(selected_index)[0])
            await self.show_run_details(selected_run_id)
        else:
            self._details_request_id += 1
            self.query_one(RunDetails).clear_details()

    async def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        table = event.data_table
        if not 0 <= event.cursor_row < table.row_count:
            return
        run_id = str(table.get_row_at(event.cursor_row)[0])
        await self.show_run_details(run_id)

    async def show_run_details(self, run_id: str) -> None:
        run = self._runs_by_id.get(run_id)
        if run is None:
            return

        self._details_request_id += 1
        request_id = self._details_request_id
        details = self.query_one(RunDetails)
        jobs = self._jobs_by_run_id.get(run_id)
        if jobs is not None:
            details.show_run(run, jobs)
            return

        details.show_run(run)
        try:
            jobs = await self.api.get_workflow_jobs(self.owner, self.repo, int(run_id))
        except GitHubAPIError as exc:
            if request_id == self._details_request_id:
                details.show_run(run, error=str(exc))
            return

        if request_id == self._details_request_id:
            self._jobs_by_run_id[run_id] = jobs
            details.show_run(run, jobs)

    @staticmethod
    def _format_time(iso: str | None) -> str:
        if not iso:
            return "-"
        try:
            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            return dt.strftime("%m-%d %H:%M")
        except ValueError:
            return iso

    async def action_refresh(self) -> None:
        await self.load_runs()

    async def action_load_logs(self) -> None:
        table = self.query_one(WorkflowTable)
        log_view = self.query_one(ActionLogView)
        row_index = table.cursor_row
        if row_index is None or not 0 <= row_index < table.row_count:
            log_view.write_status("No run selected.", level="error")
            return

        run_id = str(table.get_row_at(row_index)[0])
        jobs = self._jobs_by_run_id.get(run_id)
        if jobs is None:
            try:
                jobs = await self.api.get_workflow_jobs(
                    self.owner, self.repo, int(run_id)
                )
                self._jobs_by_run_id[run_id] = jobs
            except GitHubAPIError as exc:
                log_view.write_status(str(exc), level="error")
                return

        if not jobs:
            log_view.write_status("No jobs found for this run.", level="info")
            log_view.set_log_lines([])
            return

        log_view.write_status("Loading job logs...", level="info")
        lines: list[str] = []
        total_characters = 0
        truncated = False
        for job in jobs:
            if len(lines) >= MAX_LOG_DISPLAY_LINES - 1:
                lines.append("[ActionPulse: display truncated at 10,000 lines]")
                break
            job_id = job.get("id")
            if job_id is None:
                continue
            try:
                log_text = await self.api.get_job_logs(
                    self.owner, self.repo, int(job_id)
                )
            except GitHubAPIError as exc:
                lines.append(f"ERROR [{job.get('name') or 'Job'}]: {exc}")
                continue
            job_heading = f"===== {job.get('name') or 'Job'} ====="
            lines.append(job_heading)
            total_characters += len(job_heading)
            for line in io.StringIO(log_text):
                line = line.rstrip("\r\n")
                if (
                    len(lines) >= MAX_LOG_DISPLAY_LINES - 1
                    or total_characters + len(line) > MAX_LOG_DISPLAY_CHARS
                ):
                    lines.append("[ActionPulse: display truncated by size limit]")
                    truncated = True
                    break
                lines.append(line)
                total_characters += len(line)
            if truncated:
                break
        log_view.set_log_lines(lines)
        log_view.write_status(
            f"Loaded logs for {len(lines)} output lines.",
            level="success",
        )

    async def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "log_filter":
            self.query_one(ActionLogView).set_filter(event.value)
        elif event.input.id == "run_filter":
            self._run_filter_text = event.value
            table = self.query_one(WorkflowTable)
            row_index = table.cursor_row
            selected_id = (
                str(table.get_row_at(row_index)[0])
                if row_index is not None and 0 <= row_index < table.row_count
                else None
            )
            await self._render_runs(selected_id)

    async def action_focus_log_filter(self) -> None:
        self.query_one("#log_filter", Input).focus()

    async def action_focus_run_filter(self) -> None:
        self.query_one("#run_filter", Input).focus()

    async def action_sort_runs(self) -> None:
        modes = ("created", "workflow", "status")
        self._sort_mode = modes[(modes.index(self._sort_mode) + 1) % len(modes)]
        table = self.query_one(WorkflowTable)
        row_index = table.cursor_row
        selected_id = (
            str(table.get_row_at(row_index)[0])
            if row_index is not None and 0 <= row_index < table.row_count
            else None
        )
        await self._render_runs(selected_id)
        self.query_one(ActionLogView).write_status(
            "Runs sorted by "
            f"{'recent' if self._sort_mode == 'created' else self._sort_mode}.",
            level="info",
        )

    async def action_next_repository(self) -> None:
        if len(self.repositories) < 2:
            self.query_one(ActionLogView).write_status(
                "Only one repository is configured.", level="info"
            )
            return
        self._repository_index = (self._repository_index + 1) % len(
            self.repositories
        )
        repository = self.repositories[self._repository_index]
        if "/" not in repository:
            return
        self.owner, self.repo = repository.split("/", 1)
        self.sub_title = repository
        self._runs_by_id.clear()
        self._jobs_by_run_id.clear()
        self.query_one(ActionLogView).write_status(
            f"Switched to {repository}.", level="info"
        )
        await self.load_runs()

    async def action_rerun(self) -> None:
        table = self.query_one(WorkflowTable)
        log_view = self.query_one(ActionLogView)

        if self._rerun_confirmation_open or self._rerun_in_progress:
            log_view.write_status("A rerun request is already in progress.", level="info")
            return

        row_index = table.cursor_row
        if row_index is None or not 0 <= row_index < table.row_count:
            log_view.write_status("No run selected.", level="error")
            return

        run_id = str(table.get_row_at(row_index)[0])
        run = self._runs_by_id.get(run_id)
        if run is None or run.get("status") != "completed":
            log_view.write_status(
                "Only completed workflow runs can be rerun.", level="error"
            )
            return

        self._rerun_confirmation_open = True
        self.push_screen(
            ConfirmRerun(int(run_id)),
            callback=lambda confirmed: self._on_rerun_confirmation(
                confirmed, int(run_id)
            ),
        )

    def _on_rerun_confirmation(self, confirmed: bool | None, run_id: int) -> None:
        self._rerun_confirmation_open = False
        log_view = self.query_one(ActionLogView)
        if not confirmed:
            log_view.write_status("Rerun cancelled.", level="info")
            return
        if self._rerun_in_progress:
            log_view.write_status("A rerun request is already in progress.", level="info")
            return
        current_run = self._runs_by_id.get(str(run_id))
        if current_run is None or current_run.get("status") != "completed":
            log_view.write_status(
                "The selected run changed state and is no longer eligible for rerun.",
                level="error",
            )
            return
        self._rerun_in_progress = True
        log_view.write_status(f"Rerunning {run_id}...", level="info")
        self.run_worker(self._rerun_workflow(run_id), name=f"rerun-{run_id}")

    async def _rerun_workflow(self, run_id: int) -> None:
        log_view = self.query_one(ActionLogView)
        try:
            await self.api.rerun_workflow(self.owner, self.repo, run_id)
        except GitHubAPIError as exc:
            log_view.write_status(str(exc), level="error")
        else:
            log_view.write_status(f"Run {run_id} triggered.", level="success")
            await self.load_runs()
        finally:
            self._rerun_in_progress = False


def default_config_path() -> Path:
    config_root = (
        Path(os.environ["APPDATA"])
        if os.name == "nt" and os.getenv("APPDATA")
        else Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    )
    return config_root / "actionpulse" / "config.ini"


def bundled_config_path() -> Path:
    return Path(__file__).parent.parent / "config.ini"


def resolve_repository(repo_arg: str | None, config_path: Path) -> str:
    repository = repo_arg
    if repository is None:
        source_path = config_path
        if not source_path.is_file() and config_path == default_config_path():
            source_path = bundled_config_path()
        if not source_path.is_file():
            raise ValueError(
                f"No repository configured. Pass --repo OWNER/REPO or create "
                f"{config_path} with a [github] repository setting."
            )
        config = configparser.ConfigParser()
        try:
            with source_path.open(encoding="utf-8") as file:
                config.read_file(file)
        except (OSError, configparser.Error) as exc:
            raise ValueError(f"Could not read config file {source_path}: {exc}") from exc
        repository = config.get("github", "repository", fallback=None)

    if not repository or not re.fullmatch(
        r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository
    ):
        raise ValueError("Repository must use the OWNER/REPO format.")
    return repository


def resolve_repositories(repo_arg: str | None, config_path: Path) -> list[str]:
    primary = resolve_repository(repo_arg, config_path)
    if repo_arg:
        return [primary]

    source_path = config_path
    if not source_path.is_file() and config_path == default_config_path():
        source_path = bundled_config_path()
    if not source_path.is_file():
        return [primary]

    config = configparser.ConfigParser()
    try:
        with source_path.open(encoding="utf-8") as file:
            config.read_file(file)
    except (OSError, configparser.Error) as exc:
        raise ValueError(f"Could not read config file {source_path}: {exc}") from exc

    raw_repositories = config.get("github", "repositories", fallback="")
    repositories = [
        repository.strip()
        for repository in re.split(r"[,\n]", raw_repositories)
        if repository.strip()
    ]
    if not repositories:
        repositories = [primary]

    valid_repositories: list[str] = []
    for repository in repositories:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError(
                f"Invalid repository {repository!r}; expected OWNER/REPO format."
            )
        if repository not in valid_repositories:
            valid_repositories.append(repository)
    if primary not in valid_repositories:
        valid_repositories.insert(0, primary)
    return valid_repositories


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="actionpulse",
        description="Real-time GitHub Actions workflow monitor (TUI).",
    )
    parser.add_argument(
        "--repo",
        type=str,
        help="repository to monitor in OWNER/REPO format (overrides config)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=default_config_path(),
        help="path to config.ini (default: user config directory)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"actionpulse {__version__}",
    )
    args = parser.parse_args()

    try:
        repositories = resolve_repositories(args.repo, args.config)
        owner, repo = repositories[0].split("/", 1)
    except ValueError as exc:
        parser.error(str(exc))

    ActionPulseApp(owner=owner, repo=repo, repositories=repositories).run()


if __name__ == "__main__":
    main()
