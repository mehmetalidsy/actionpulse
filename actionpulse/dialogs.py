from textual.containers import Horizontal, Vertical
from textual.app import ComposeResult
from textual.screen import ModalScreen
from textual.widgets import Button, Label


class ConfirmRerun(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmRerun {
        align: center middle;
    }

    #rerun_dialog {
        width: 60;
        height: auto;
        padding: 1 2;
        border: thick $accent;
        background: $panel;
    }

    #rerun_actions {
        height: auto;
        align-horizontal: right;
        margin-top: 1;
    }

    #rerun_actions Button {
        margin-left: 1;
    }
    """

    def __init__(self, run_id: int):
        super().__init__()
        self.run_id = run_id

    def compose(self) -> ComposeResult:
        with Vertical(id="rerun_dialog"):
            yield Label(
                f"Rerun workflow run {self.run_id}? This starts a new GitHub Actions run."
            )
            with Horizontal(id="rerun_actions"):
                yield Button("Cancel", id="cancel")
                yield Button("Rerun", variant="error", id="confirm")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")

    def action_cancel(self) -> None:
        self.dismiss(False)

    BINDINGS = [("escape", "cancel", "Cancel")]
