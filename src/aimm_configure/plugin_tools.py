"""The tools the installed plugins add to the configure chat.

A provider class (a marketplace, AI service or notification channel) may define

.. code-block:: python

    @classmethod
    def configure_tools(cls, provider: str) -> list[dict]:
        return [
            {
                "name": "list_models",  # the tool is "<provider>.list_models"
                "help": "The models this Ollama server has, for the model option.",
                "args": {"filter": "(optional) part of a model name"},
                "run": list_models,  # run(section, **args) -> dict
                # optional: aimm asks the user this first, e.g. before sending a test message
                "confirm": "",
            }
        ]

where ``provider`` is the name it is registered under. Tool names are unique: a plugin with
an AI service and a channel registered under one name gives their tools different names. ``run`` gets the values in effect of the
section it works for (with the drafted change, what the section takes from its plugin's own
tables through ``section_defaults``, ``${VAR}`` references read from the environment, and for
a notification channel the ``[user]`` values under the section's own),
plus the AI's arguments, and returns plain data. It runs in a thread, so it may use the
network. It never changes the configuration: it finds values (a model, a chat ID, a category)
that the AI then sets with ``update_section``. Its result is shown to the AI with every secret
hidden; an error is returned to the AI with the section's secrets taken out.

A plugin needs no import of aimm-configure for this: the tools are plain dicts.

A provider class may also tell the chat what it knows about the user, for the AI to use as a
hint (e.g. a place and what they want to buy, read from their account):

.. code-block:: python

    @classmethod
    def configure_context(cls, provider: str) -> str | None:
        return 'The user reported a location of "Houston, TX".'

It runs once when the chat starts, off the event loop, so it may use the network; it returns
plain text, or None for nothing to say. A plugin with several providers (an AI service and a
channel) defines it on one of them, and the same text from two is given once. Like a tool's
result, the text never holds the value of a variable the configuration refers to.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from logging import Logger
from typing import Any, Callable, Dict, List, Mapping

from aimm_core.plugins import registries
from aimm_core.utils import is_sensitive_key

from .files import HIDDEN

__all__ = [
    "PluginTool",
    "expand_references",
    "plugin_context",
    "plugin_tools",
    "scrub",
    "tool_lines",
]

# the kinds of sections whose providers may add tools
TOOL_KINDS = ("marketplace", "ai", "notification", "email")


@dataclass
class PluginTool:
    """One tool of a plugin, as the chat offers it."""

    # "<provider>.<tool>", e.g. "ollama.list_models"
    name: str
    # the kind of section and the provider it works for
    kind: str
    provider: str
    help: str
    run: Callable[..., Any]
    args: Dict[str, str] = field(default_factory=dict)
    confirm: str = ""

    def described_args(self: "PluginTool") -> Dict[str, str]:
        """The arguments the AI may give: the tool's own, and the section it works for."""
        return {
            "section": (
                f"(optional) the [{self.kind}.*] section of provider {self.provider} it works "
                f"for; needed only when there are several"
            ),
            **self.args,
        }


def plugin_tools(logger: Logger | None = None) -> Dict[str, PluginTool]:
    """The tools of the installed providers, by name."""
    found: Dict[str, PluginTool] = {}
    for kind, reg in registries().items():
        if kind not in TOOL_KINDS:
            continue
        for provider, cls in reg.items():
            hook = getattr(cls, "configure_tools", None)
            if hook is None:
                continue
            try:
                specs = list(hook(provider) or [])
                for spec in specs:
                    name = f"{provider}.{spec['name']}"
                    if name in found:
                        # e.g. an AI service and a channel of one plugin, both named after it
                        if logger:
                            logger.warning(
                                f"Two configure tools are named {name} ({found[name].kind} "
                                f"and {kind}): the {kind} one is left out."
                            )
                        continue
                    found[name] = PluginTool(
                        name=name,
                        kind=kind,
                        provider=provider,
                        help=str(spec.get("help", "")),
                        run=spec["run"],
                        args={str(k): str(v) for k, v in (spec.get("args") or {}).items()},
                        confirm=str(spec.get("confirm") or ""),
                    )
            except Exception as e:  # a broken plugin loses its tools, not the chat
                if logger:
                    logger.debug(f"The configure tools of {provider} cannot be used: {e}")
    return found


def expand_references(value: Any) -> Any:
    """A copy of section values with each ``${VAR}`` read from the environment (None if unset)."""
    if isinstance(value, Mapping):
        return {k: expand_references(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_references(v) for v in value]
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        return os.environ.get(value[2:-1])
    return value


def scrub(text: str, values: Mapping[str, Any]) -> str:
    """A message without the secrets of a section (e.g. a key an HTTP error repeats)."""
    for key, value in values.items():
        if is_sensitive_key(key) and isinstance(value, str) and len(value) >= 4:
            text = text.replace(value, HIDDEN)
    return text


def tool_lines(tools: Mapping[str, PluginTool]) -> List[str]:
    """The tools as the system prompt lists them."""
    lines = []
    for tool in tools.values():
        params = ", ".join(f"{a}: {h}" for a, h in tool.described_args().items())
        lines.append(f"- {tool.name}: {tool.help} Args: {params}.")
    return lines


def plugin_context(logger: Logger | None = None) -> List[str]:
    """What the installed providers say about the user, each text once, in plugin order."""
    found: List[str] = []
    for kind, reg in registries().items():
        if kind not in TOOL_KINDS:
            continue
        for provider, cls in reg.items():
            hook = getattr(cls, "configure_context", None)
            if hook is None:
                continue
            try:
                text = hook(provider)
            except Exception as e:  # a broken plugin tells nothing, the chat goes on
                if logger:
                    logger.debug(f"The configure context of {provider} cannot be used: {e}")
                continue
            if isinstance(text, str) and text.strip() and text.strip() not in found:
                found.append(text.strip())
    return found
