"""The configure chat without an AI: a few questions to add, change or remove an item.

It edits the file through the same tools as the AI (``ConfigTools``), so the same checks, the
diff and the confirmation apply.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from .files import get_section
from .tools import ConfigTools
from .ui import ChatUI

__all__ = ["guided_chat", "item_name"]

MENU = (
    "What would you like to do?\n"
    "  1. add an item to watch for\n"
    "  2. change an item\n"
    "  3. remove an item\n"
    "  4. show the configuration\n"
    "  5. quit"
)


def item_name(phrase: str, taken: List[str]) -> str:
    """A section name for an item searched with a phrase: "used iPhone 13" -> "used_iphone_13"."""
    base = re.sub(r"[^a-z0-9]+", "_", phrase.lower()).strip("_")[:30].strip("_") or "item"
    name, counter = base, 1
    while name in taken:
        counter += 1
        name = f"{base}_{counter}"
    return name


def _phrases(text: str) -> List[str]:
    return [p.strip() for p in text.split(",") if p.strip()]


async def _ask(ui: ChatUI, prompt: str, current: Any = None) -> str:
    """The user's answer; Enter keeps ``current`` (shown in the prompt)."""
    shown = f" [{current}]" if current not in (None, "", []) else ""
    return (await ui.ask(f"{prompt}{shown}:")).strip()


async def _edit_item(tools: ConfigTools, ui: ChatUI, name: str | None) -> None:
    """Ask for an item's phrases, price and description, and save it."""
    items = list((tools.layered().get("item") or {}))
    current = get_section(tools.layered(), "item", name) if name else None
    current = current or {}
    phrases_now = current.get("search_phrases")
    if isinstance(phrases_now, list):
        phrases_now = ", ".join(phrases_now)
    text = await _ask(
        ui, "What should aimm search for? (phrases, separated by commas)", phrases_now
    )
    phrases = _phrases(text) if text else current.get("search_phrases")
    if not phrases:
        await ui.say("An item needs something to search for; nothing was changed.", "warning")
        return
    values: Dict[str, Any] = {"search_phrases": phrases}
    unset: List[str] = []
    price = await _ask(
        ui, "The most you would pay (a number; Enter for no limit)", current.get("max_price")
    )
    if price:
        if price.lower() in ("none", "-"):
            unset.append("max_price")
        else:
            values["max_price"] = int(price) if price.isdigit() else price
    description = await _ask(
        ui,
        "What exactly do you want, and what to avoid? (Enter to skip)",
        current.get("description"),
    )
    if description:
        values["description"] = description
    name = name or item_name(phrases[0], items)
    result = await tools.call(
        "update_section", {"section": f"item.{name}", "values": values, "unset": unset}
    )
    if not result.get("ok"):
        errors = result.get("errors") or [result.get("error")]
        await ui.say("This item cannot be saved: " + "; ".join(map(str, errors)), "error")
        tools.discard()
        return
    await _save(tools, ui)


async def _save(tools: ConfigTools, ui: ChatUI) -> None:
    result = await tools.call("save", {})
    if result.get("saved"):
        await ui.say(f"Saved to {result['file']}.", "success")
        for needed in result.get("still_needed") or []:
            await ui.say(f"Before aimm can run: {needed}", "warning")
    elif result.get("declined"):
        tools.discard()
        await ui.say("Not saved.", "info")
    else:
        await ui.say("Not saved: " + "; ".join(result.get("errors") or [str(result)]), "error")
        tools.discard()


async def _choose_item(tools: ConfigTools, ui: ChatUI) -> str | None:
    """An item of this file, chosen by number or name; None if there is none."""
    items = list((tools.draft.get("item") or {}))
    if not items:
        await ui.say("This file has no items.", "info")
        return None
    listing = "\n".join(f"  {i}. {name}" for i, name in enumerate(items, 1))
    answer = (await ui.ask(f"Which item?\n{listing}\nNumber or name:")).strip()
    if answer.isdigit() and 1 <= int(answer) <= len(items):
        return items[int(answer) - 1]
    if answer in items:
        return answer
    await ui.say(f"There is no item {answer!r}.", "warning")
    return None


async def _show(tools: ConfigTools, ui: ChatUI) -> None:
    listed = tools.list_sections()
    lines = [f"{s['section']}: {s.get('summary', '')}".rstrip(": ") for s in listed["sections"]]
    await ui.say("\n".join(lines) or "The configuration is empty.", "info")
    for problem in listed.get("errors") or listed.get("still_needed") or []:
        await ui.say(problem, "warning")


async def guided_chat(tools: ConfigTools, ui: ChatUI) -> None:
    """Ask what to do until the user quits (or leaves: EOFError from ``ui.ask``)."""
    if not tools.may_set("item"):
        await ui.say("This file may not set items; there is nothing to configure here.", "warning")
        return
    await _show(tools, ui)
    while True:
        answer = (await ui.ask(f"{MENU}\nChoose 1-5:")).strip().lower()
        if answer in ("1", "add"):
            await _edit_item(tools, ui, None)
        elif answer in ("2", "change"):
            name = await _choose_item(tools, ui)
            if name is not None:
                await _edit_item(tools, ui, name)
        elif answer in ("3", "remove"):
            name = await _choose_item(tools, ui)
            if name is not None:
                result = await tools.call("remove_section", {"section": f"item.{name}"})
                if result.get("ok"):
                    await _save(tools, ui)
                else:
                    await ui.say(str(result.get("error") or result.get("errors")), "error")
        elif answer in ("4", "show"):
            await _show(tools, ui)
        elif answer in ("5", "quit", "q", "/quit", "exit"):
            return
        else:
            await ui.say("Please choose 1 to 5.", "warning")
