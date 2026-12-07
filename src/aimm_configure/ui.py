"""How a configure session talks to the user: the ``ChatUI`` protocol, and a console for it.

aimm-webui implements the same protocol for its chat page.
"""

from __future__ import annotations

import asyncio
from typing import Protocol

from rich.console import Console
from rich.markup import escape
from rich.syntax import Syntax

__all__ = ["ChatUI", "ConsoleUI"]


class ChatUI(Protocol):
    """What a configure session needs from its user interface."""

    async def say(self: "ChatUI", text: str, kind: str = "info") -> None:
        """Show a message; ``kind`` is info, assistant, warning, error or success."""
        ...

    async def ask(self: "ChatUI", prompt: str) -> str:
        """The user's reply. Raises EOFError when the user leaves."""
        ...

    async def confirm(self: "ChatUI", prompt: str) -> bool:
        """A yes or no from the user."""
        ...


# how each kind of message looks in a terminal
STYLES = {
    "info": "",
    "assistant": "cyan",
    "warning": "yellow",
    "error": "bold red",
    "success": "green",
}


class ConsoleUI:
    """A ChatUI in the terminal, with rich."""

    def __init__(self: "ConsoleUI", console: Console | None = None) -> None:
        self.console = console or Console()

    async def say(self: "ConsoleUI", text: str, kind: str = "info") -> None:
        # a diff is shown as one
        head, _, rest = text.partition("\n")
        if rest.lstrip().startswith(("---", "@@")):
            self.console.print(escape(head))
            self.console.print(Syntax(rest, "diff", theme="ansi_dark", word_wrap=True))
            return
        style = STYLES.get(kind, "")
        self.console.print(f"[{style}]{escape(text)}[/{style}]" if style else escape(text))

    async def _input(self: "ConsoleUI", prompt: str) -> str:
        try:
            return await asyncio.to_thread(self.console.input, f"[bold]{escape(prompt)}[/bold] ")
        except KeyboardInterrupt:
            raise EOFError from None

    async def ask(self: "ConsoleUI", prompt: str) -> str:
        return await self._input(prompt)

    async def confirm(self: "ConsoleUI", prompt: str) -> bool:
        while True:
            answer = (await self._input(f"{prompt} [y/n]")).strip().lower()
            if answer in ("y", "yes"):
                return True
            if answer in ("n", "no"):
                return False
            self.console.print("Please answer y or n.")
