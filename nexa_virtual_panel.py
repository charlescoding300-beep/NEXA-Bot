import math
import time
from datetime import datetime

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, Grid
from textual.widgets import Header, Footer, Static


class NexaVirtualPanel(App):
    TITLE = "NEXA VIRTUAL CONTROL"
    SUB_TITLE = "Independent visual simulator"

    CSS = """
    Screen {
        background: #050914;
        color: #d8e7ff;
    }

    #hero {
        height: 9;
        border: round #168cff;
        background: #071426;
        content-align: center middle;
        text-align: center;
        color: #50c8ff;
        margin: 0 1;
    }

    #stats {
        height: 7;
        grid-size: 2 2;
        grid-gutter: 1;
        margin: 0 1;
    }

    .stat {
        border: round #17436c;
        background: #091525;
        content-align: center middle;
        text-align: center;
    }

    #sessions {
        height: 7;
        margin: 0 1;
    }

    .session {
        width: 1fr;
        border: round #176b79;
        background: #071820;
        content-align: center middle;
        text-align: center;
        margin-right: 1;
    }

    #activity {
        height: 1fr;
        min-height: 5;
        border: round #17436c;
        background: #07111e;
        margin: 0 1;
        padding: 1;
    }

    #clock {
        height: 1;
        text-align: center;
        color: #56baff;
    }
    """

    FRAMES = [
        "       .-========-.       \n"
        "    .-'   N E X A  '-.    \n"
        "   /   .-----------.  \\   \n"
        "  |   /   .---.     \\  |  \n"
        "  |  |   /  +  \\     | |  \n"
        "  |  |   \\     /     | |  \n"
        "   \\  '---'---'     /   \n"
        "    '-._________.-'     ",

        "       .-========-.       \n"
        "    .-'   N E X A  '-.    \n"
        "   /   .----------.   \\   \n"
        "  |   /  .------.  \\   |  \n"
        "  |  |  /   +    \\  |  |  \n"
        "  |  |  \\        /  |  |  \n"
        "   \\  '---'------'  /   \n"
        "    '-._________.-'     ",

        "       .-========-.       \n"
        "    .-'   N E X A  '-.    \n"
        "   /   .-----------.  \\   \n"
        "  |   /    .---.    \\  |  \n"
        "  |  |    /  +  \\    | |  \n"
        "  |  |    \\     /    | |  \n"
        "   \\  '-----------' /   \n"
        "    '-._________.-'     ",
    ]

    def compose(self) -> ComposeResult:
        yield Header()

        with Vertical():
            yield Static("", id="hero")

            with Grid(id="stats"):
                yield Static("MESSAGES\n0000", classes="stat", id="messages")
                yield Static("COMMANDS\n0000", classes="stat", id="commands")
                yield Static("NETWORK\nSIMULATED", classes="stat", id="network")
                yield Static("SYSTEM\nVIRTUAL", classes="stat", id="system")

            with Horizontal(id="sessions"):
                yield Static(
                    "SESSION 01\n\n● VISUAL DEMO\nActivity: 000",
                    classes="session", id="s1"
                )
                yield Static(
                    "SESSION 02\n\n● VISUAL DEMO\nActivity: 000",
                    classes="session", id="s2"
                )

            yield Static(
                "NEXA VIRTUAL ACTIVITY\n\n"
                "Waiting for animation...",
                id="activity"
            )
            yield Static("", id="clock")

        yield Footer()

    def on_mount(self):
        self.tick = 0
        self.messages = 0
        self.commands = 0
        self.set_interval(0.35, self.animate)

    def animate(self):
        self.tick += 1

        frame = self.FRAMES[self.tick % len(self.FRAMES)]
        pulse = ["·", "•", "●", "•"][self.tick % 4]

        self.query_one("#hero", Static).update(
            f"[bold cyan]N E X A[/bold cyan]\n"
            f"{frame}\n"
            f"[bold bright_blue]{pulse} VIRTUAL NETWORK SIMULATOR {pulse}[/bold bright_blue]"
        )

        self.messages += 1 if self.tick % 3 == 0 else 0
        self.commands += 1 if self.tick % 7 == 0 else 0

        self.query_one("#messages", Static).update(
            f"[cyan]MESSAGES[/cyan]\n[bold white]{self.messages:04}[/bold white]"
        )
        self.query_one("#commands", Static).update(
            f"[cyan]COMMANDS[/cyan]\n[bold white]{self.commands:04}[/bold white]"
        )

        wave = " ".join(
            "●" if math.sin(self.tick / 3 + i) > 0.3 else "·"
            for i in range(24)
        )

        self.query_one("#network", Static).update(
            f"[cyan]NETWORK[/cyan]\n[bold green]SIMULATED[/bold green]"
        )

        self.query_one("#s1", Static).update(
            f"[bold cyan]SESSION 01[/bold cyan]\n\n"
            f"[green]● VISUAL DEMO[/green]\n"
            f"Activity: {self.messages // 2:03}\n{wave[:18]}"
        )

        self.query_one("#s2", Static).update(
            f"[bold cyan]SESSION 02[/bold cyan]\n\n"
            f"[green]● VISUAL DEMO[/green]\n"
            f"Activity: {self.commands:03}\n{wave[6:24]}"
        )

        self.query_one("#activity", Static).update(
            "[bold cyan]NEXA VIRTUAL ACTIVITY[/bold cyan]\n\n"
            f"[bright_blue]{wave}[/bright_blue]\n\n"
            f"[green]●[/green] Animation engine running\n"
            f"[green]●[/green] Independent session visualisation\n"
            f"[green]●[/green] Network effects active\n"
            f"[yellow]●[/yellow] DEMO DATA ONLY - NOT PRODUCTION TELEMETRY"
        )

        self.query_one("#clock", Static).update(
            datetime.now().strftime("VIRTUAL PANEL  |  %H:%M:%S")
            + f"  |  FRAME {self.tick}"
        )


if __name__ == "__main__":
    NexaVirtualPanel().run()
