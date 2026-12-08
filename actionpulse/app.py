import argparse
import sys
from datetime import datetime

from textual.app import App, ComposeResult
from textual.widgets import Header, Footer, DataTable, Log
from textual.containers import Horizontal

from actionpulse import __version__
from actionpulse.api import GitHubService
from actionpulse.widgets import SummaryCard, WorkflowTable, ActionLogView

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
    ]

    def __init__(self, owner: str, repo: str):
        super().__init__()
        self.owner = owner
        self.repo = repo
        self.title = "ActionPulse"
        self.sub_title = f"{owner}/{repo}"
        self.api = GitHubService()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield SummaryCard(id="summary_bar")
        with Horizontal(id="runs_layout"):
            yield WorkflowTable(id="runs_table")
            yield ActionLogView(id="log_view", highlight=True)
        yield Footer()

    async def on_mount(self) -> None:
        self.query_one(DataTable).cursor_type = "row"
        if not self.api.has_token:
            self.query_one(ActionLogView).write_status(
                "No GitHub token found - running in read-only mode "
                "(set GITHUB_TOKEN or run `gh auth login`).",
                level="error",
            )
        await self.load_runs()
        self.set_interval(5, self.load_runs)

    async def load_runs(self) -> None:
        table = self.query_one(DataTable)
        summary = self.query_one(SummaryCard)
        log_view = self.query_one(ActionLogView)

        try:
            runs = await self.api.get_workflow_runs(self.owner, self.repo)
        except Exception as exc:
            log_view.write_status(str(exc), level="error")
            return

        selected_id = None
        row_index = table.cursor_row
        if row_index is not None and 0 <= row_index < table.row_count:
            selected_id = table.get_row_at(row_index)[0]

        success = sum(1 for r in runs if r.get("conclusion") == "success")
        failed = sum(1 for r in runs if r.get("conclusion") == "failure")
        summary.update_stats(len(runs), success, failed)

        table.clear()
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

        if selected_id is not None:
            for index, row_key in enumerate(table.rows.keys()):
                if table.get_row(row_key)[0] == selected_id:
                    table.move_cursor(row=index)
                    break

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

    async def action_rerun(self) -> None:
        table = self.query_one(DataTable)
        log_view = self.query_one(ActionLogView)

        row_index = table.cursor_row
        if row_index is None or not 0 <= row_index < table.row_count:
            log_view.write_status("No run selected.", level="error")
            return

        run_id = int(table.get_row_at(row_index)[0])
        log_view.write_status(f"Rerunning {run_id}...", level="info")
        success = await self.api.rerun_workflow(self.owner, self.repo, run_id)
        if success:
            log_view.write_status(f"Run {run_id} triggered.", level="success")
            await self.load_runs()
        else:
            log_view.write_status(
                f"Could not rerun {run_id} (check token permissions).",
                level="error",
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="actionpulse",
        description="Real-time GitHub Actions workflow monitor (TUI).",
    )
    parser.add_argument(
        "--repo",
        type=str,
        default="textualize/textual",
        help="repository to monitor in owner/repo format (default: textualize/textual)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"actionpulse {__version__}",
    )
    args = parser.parse_args()

    parts = args.repo.split("/")
    if len(parts) != 2 or not all(parts):
        print("Error: --repo must be in 'owner/repo' format.", file=sys.stderr)
        sys.exit(2)

    ActionPulseApp(owner=parts[0], repo=parts[1]).run()


if __name__ == "__main__":
    main()
