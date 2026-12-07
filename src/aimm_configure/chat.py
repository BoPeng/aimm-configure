"""``chat``: one configure session on one file, with the AI if there is one."""

from __future__ import annotations

import copy
import logging
import sys
from pathlib import Path

from .agent import Agent, AIError, find_ai
from .guide import starter_sections
from .guided import guided_chat
from .tools import ConfigTools, plain
from .ui import ChatUI

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

__all__ = ["chat"]


async def _offer_starter(tools: ConfigTools, ui: ChatUI) -> None:
    """Offer to create a missing base config from the installed providers' starters."""
    text = starter_sections()
    await ui.say(
        f"{tools.file.path} does not exist yet. A configuration to start from, with the "
        f"installed marketplaces and AI services:\n\n{text}",
        "info",
    )
    if await ui.confirm(f"Create {tools.file.path} with it?"):
        tools.file.write(text, tomllib.loads(text))
        tools.draft = copy.deepcopy(tools.file.data)
        tools.saves += 1
        await ui.say(f"Created {tools.file.path}.", "success")


async def _leave(tools: ConfigTools, ui: ChatUI, ask: bool) -> None:
    """At the end: save or drop an unsaved change (asked unless the user left)."""
    label = tools.unsaved()
    if label is None:
        return
    if ask:
        result = await tools.save()
        if result.get("saved"):
            await ui.say(f"Saved to {result['file']}.", "success")
            return
    tools.discard()
    await ui.say(f"The unsaved change to [{label}] was dropped.", "warning")


def _how_to_run(tools: ConfigTools) -> str:
    """What to do next: what aimm still needs, or how to start it."""
    needed = tools.still_needed()
    if needed:
        return f"Saved; before aimm can run, the configuration still needs fixing: {needed[0]}"
    if tools.is_base:
        command = "aimm run"
    elif tools.layer:
        command = f"aimm run --config {tools.file.path}"
    else:
        command = f"aimm run {tools.file.path}"
    return f"Run `{command}` to start monitoring (a running aimm picks up the change)."


async def chat(
    file: Path,
    ui: ChatUI,
    *,
    base: Path | None = None,
    logger: logging.Logger | None = None,
    layer: bool = False,
) -> bool:
    """Edit ``file`` with the user; True if something was saved.

    ``base`` is the read-only base config under ``file``, which is the user's own file
    (``layer``, as ``--config``) or a tenant's; None means that ``file`` is the
    base, created from the providers' starters (if the user agrees) when it is missing. The
    chat runs on the first enabled ``[ai.*]`` section of the configuration; without one that
    works, a few questions edit the items instead.
    """
    try:
        tools = ConfigTools(file, base, ui, logger, layer=layer)
    except ValueError as e:
        await ui.say(plain(e), "error")
        return False
    try:
        if tools.is_base and not tools.file.exists:
            await _offer_starter(tools, ui)
        backend = find_ai(tools.layered(), logger)
        agent = None
        if backend is None:
            await ui.say(
                "No AI service is configured, so this is a simple guided setup. Add an [ai.*] "
                "section to the base config to chat with an AI instead.",
                "warning",
            )
        else:
            agent = Agent(backend, tools, ui, logger)
            await ui.say(
                f"Chatting with {backend.config.name} about {tools.file.path} (type /quit to "
                "leave).",
                "info",
            )
            try:
                await agent.run()
            except AIError as e:
                await ui.say(f"The AI service failed: {e}", "error")
                if tools.unsaved() is not None:
                    await _leave(tools, ui, ask=True)
                await ui.say("Continuing with a simple guided setup.", "warning")
                agent = None
        if agent is None:
            await guided_chat(tools, ui)
            await _leave(tools, ui, ask=True)
        else:
            await _leave(tools, ui, ask=not agent.left or agent.quit)
    except EOFError:
        if tools.unsaved() is not None:
            await _leave(tools, ui, ask=False)
    if tools.saves:
        await ui.say(_how_to_run(tools), "warning" if tools.still_needed() else "success")
    return tools.saves > 0
