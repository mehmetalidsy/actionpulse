from textual.widgets import Static, DataTable, Log
from rich.text import Text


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


class WorkflowTable(DataTable):

    def on_mount(self) -> None:
        self.cursor_type = "row"
        self.zebra_stripes = True
        self.add_columns("ID", "Workflow", "Status", "Conclusion", "Branch", "Created")


class ActionLogView(Log):
    """Formatted, timestamp-free log view widget."""

    def write_status(self, message: str, level: str = "info") -> None:
        if level == "error":
            self.write_line(f"[bold red]ERR[/] {message}")
        elif level == "success":
            self.write_line(f"[bold green]OK [/] {message}")
        elif level == "info":
            self.write_line(f"[bold cyan]INF[/] {message}")
        else:
            self.write_line(f"[dim]{message}[/]")
