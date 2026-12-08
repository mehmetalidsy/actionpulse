from datetime import datetime, timezone

from textual.widgets import Static, DataTable, Log
from rich.text import Text

MAX_LOG_DISPLAY_LINES = 10_000
MAX_LOG_DISPLAY_CHARS = 5 * 1024 * 1024


def _format_duration(start: str | None, end: str | None) -> str:
    if not start:
        return "-"
    try:
        started = datetime.fromisoformat(start.replace("Z", "+00:00"))
        finished = (
            datetime.fromisoformat(end.replace("Z", "+00:00"))
            if end
            else datetime.now(timezone.utc)
        )
        if started.tzinfo is None and finished.tzinfo is not None:
            started = started.replace(tzinfo=timezone.utc)
        elif finished.tzinfo is None and started.tzinfo is not None:
            finished = finished.replace(tzinfo=timezone.utc)
        seconds = max(0, int((finished - started).total_seconds()))
    except (TypeError, ValueError):
        return "-"

    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


class WorkflowStatusBadge(Static):

    def __init__(self, status: str, conclusion: str | None = None, **kwargs):
        super().__init__(**kwargs)
        self.status = status
        self.conclusion = conclusion

    def render(self) -> Text:
        if self.status == "in_progress":
            return Text(" 🔄 RUNNING ", style="bold yellow on black")
        elif self.status == "queued":
            return Text(" ⏳ QUEUED ", style="bold blue on black")
        elif self.conclusion == "success":
            return Text(" ✔ SUCCESS ", style="bold green on black")
        elif self.conclusion == "failure":
            return Text(" ✖ FAILED ", style="bold red on black")
        elif self.conclusion == "cancelled":
            return Text(" 🚫 CANCELLED ", style="bold magenta on black")
        return Text(f" {self.status.upper()} ", style="dim")


class SummaryCard(Static):

    def update_stats(self, total: int, success: int, failed: int) -> None:
        content = (
            f"[bold]Total Runs:[/] {total} | "
            f"[bold green]Passed:[/] {success} | "
            f"[bold red]Failed:[/] {failed}"
        )
        self.update(content)


class RunDetails(Static):
    def show_run(
        self, run: dict, jobs: list[dict] | None = None, error: str | None = None
    ) -> None:
        details = Text()

        def add(label: str, value: str, style: str = "white") -> None:
            details.append(f"{label}: ", style="bold")
            details.append(f"{value}\n", style=style)

        add("Workflow", str(run.get("name") or "workflow"))
        add("Run", str(run.get("id", "-")))
        add("Trigger", str(run.get("event") or "-"))
        add("Actor", str((run.get("actor") or {}).get("login") or "-"))
        add("Commit", str(run.get("head_sha") or "-"))
        add(
            "Duration",
            _format_duration(
                run.get("run_started_at"),
                run.get("updated_at")
                if run.get("status") == "completed"
                else None,
            ),
        )
        add("Branch", str(run.get("head_branch") or "-"))
        add("URL", str(run.get("html_url") or "-"), "cyan")

        if error:
            details.append(f"\nJobs unavailable: {error}", style="bold red")
        elif jobs is not None:
            details.append("\nJobs\n", style="bold")
            if not jobs:
                details.append("No jobs found.\n", style="dim")
            for job in jobs:
                conclusion = job.get("conclusion") or job.get("status") or "unknown"
                duration = _format_duration(
                    job.get("started_at"),
                    job.get("completed_at")
                    if job.get("status") == "completed"
                    else None,
                )
                details.append(
                    f"• {job.get('name') or 'Job'} — {conclusion} ({duration})\n"
                )
                for step in job.get("steps") or []:
                    step_status = step.get("conclusion") or step.get("status") or "unknown"
                    step_duration = _format_duration(
                        step.get("started_at"),
                        step.get("completed_at")
                        if step.get("status") == "completed"
                        else None,
                    )
                    details.append(
                        f"  {step.get('number', '-')}. {step.get('name', 'Step')} "
                        f"— {step_status} ({step_duration})\n",
                        style="dim",
                    )

        self.update(details)

    def clear_details(self) -> None:
        self.update("Select a workflow run to see its details.")


class WorkflowTable(DataTable):

    def on_mount(self) -> None:
        self.cursor_type = "row"
        self.zebra_stripes = True
        self.add_columns("ID", "Workflow", "Status", "Conclusion", "Branch", "Created")


class ActionLogView(Log):
    """Formatted, timestamp-free log view widget."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._log_lines: list[str] = []
        self._filter_text = ""

    def set_log_lines(self, lines: list[str]) -> None:
        retained: list[str] = []
        total_characters = 0
        truncated = False
        for line in lines:
            if (
                len(retained) >= MAX_LOG_DISPLAY_LINES - 1
                or total_characters + len(line) > MAX_LOG_DISPLAY_CHARS
            ):
                truncated = True
                break
            retained.append(line)
            total_characters += len(line)
        if truncated:
            retained.append("[ActionPulse: log display truncated by size limit]")
        self._log_lines = retained
        self.apply_filter()

    def set_filter(self, text: str) -> None:
        self._filter_text = text.lower()
        self.apply_filter()

    @property
    def filtered_lines(self) -> list[str]:
        if not self._filter_text:
            return self._log_lines.copy()
        return [
            line for line in self._log_lines if self._filter_text in line.lower()
        ]

    def apply_filter(self) -> None:
        self.clear()
        lines = self.filtered_lines
        if lines:
            self.write("\n".join(lines))

    def write_status(self, message: str, level: str = "info") -> None:
        if level == "error":
            self.write_line(f"[bold red]ERR[/] {message}")
        elif level == "success":
            self.write_line(f"[bold green]OK [/] {message}")
        elif level == "info":
            self.write_line(f"[bold cyan]INF[/] {message}")
        else:
            self.write_line(f"[dim]{message}[/]")
