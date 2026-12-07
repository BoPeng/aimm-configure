"""The tools and playbooks that installed plugins add to the configure chat."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping

import pytest
from ai_marketplace_monitor.ai import supported_ai_backends
from ai_marketplace_monitor.channels import supported_channels
from ai_marketplace_monitor.testing import DemoAI, DemoChannel

from aimm_configure import ConfigTools, chat
from aimm_configure.agent import system_prompt
from aimm_configure.files import HIDDEN

from .conftest import ScriptedAI, ScriptedUI

CALLS: List[Dict[str, Any]] = []


def list_models(section: Mapping[str, Any], match: str = "") -> Dict[str, Any]:
    CALLS.append(dict(section))
    models = ["gemma3", "llama3.2", "qwen3"]
    return {"models": [m for m in models if match in m], "api_key": section.get("api_key")}


def fail(section: Mapping[str, Any]) -> Dict[str, Any]:
    raise RuntimeError(f"401 Unauthorized for key {section.get('api_key')}")


class LookupAI(DemoAI):
    """An AI service with configure tools and a playbook."""

    @classmethod
    def configure_tools(cls, provider: str) -> List[Dict[str, Any]]:
        return [
            {
                "name": "list_models",
                "help": "The models of the server.",
                "args": {"match": "(optional) part of a name"},
                "run": list_models,
            },
            {"name": "fail", "help": "Always fails.", "run": fail},
        ]

    @classmethod
    def playbook(cls, kind: str) -> str:
        return "Pick a model with lookup.list_models." if kind == "ai" else ""


class PingChannel(DemoChannel):
    """A channel whose tool sends a message, so aimm asks the user first."""

    @classmethod
    def configure_tools(cls, provider: str) -> List[Dict[str, Any]]:
        return [
            {
                "name": "send_test",
                "help": "Send a test message.",
                "run": lambda section: {"sent_to": section.get("email")},
                "confirm": "Send a test message?",
            }
        ]


class BrokenAI(DemoAI):
    @classmethod
    def configure_tools(cls, provider: str) -> List[Dict[str, Any]]:
        raise RuntimeError("broken")


@pytest.fixture(autouse=True)
def plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(supported_ai_backends, "lookup", LookupAI)
    monkeypatch.setitem(supported_ai_backends, "broken", BrokenAI)
    monkeypatch.setitem(supported_channels, "ping", PingChannel)
    monkeypatch.setenv("LOOKUP_KEY", "lk-very-secret")
    CALLS.clear()


def write(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


@pytest.fixture
def config(tmp_path: Path) -> Path:
    return write(
        tmp_path / "config.toml",
        '[ai.local]\nprovider = "lookup"\napi_key = "${LOOKUP_KEY}"\nmodel = "x"\n'
        '[user]\nemail = "me@example.com"\n[notification.ping]\n',
    )


async def test_a_plugin_tool_gets_its_section_with_references_read(config: Path) -> None:
    tools = ConfigTools(config)
    assert {"lookup.list_models", "lookup.fail", "ping.send_test"} <= set(tools.plugin_tools)
    assert not any(n.startswith("broken.") for n in tools.plugin_tools)
    result = await tools.call("lookup.list_models", {"match": "ll"})
    assert result["models"] == ["llama3.2"]
    # the tool had the key; the AI does not see it
    assert CALLS[0]["api_key"] == "lk-very-secret" and CALLS[0]["model"] == "x"
    assert result["api_key"] == HIDDEN


async def test_errors_of_a_plugin_tool_hide_the_secrets(config: Path) -> None:
    result = await ConfigTools(config).call("lookup.fail", {})
    assert "401 Unauthorized" in result["error"] and "lk-very-secret" not in result["error"]
    result = await ConfigTools(config).call("lookup.list_models", {"model": "x"})
    assert "takes no model" in result["error"]


async def test_the_section_is_named_when_there_are_several(tmp_path: Path) -> None:
    path = write(
        tmp_path / "config.toml",
        '[ai.a]\nprovider = "lookup"\nmodel = "a"\n[ai.b]\nprovider = "lookup"\nmodel = "b"\n'
        '[ai.c]\nprovider = "demo"\n',
    )
    tools = ConfigTools(path)
    assert "ai.a, ai.b" in (await tools.call("lookup.list_models", {}))["error"]
    await tools.call("lookup.list_models", {"section": "ai.b"})
    assert CALLS[-1]["model"] == "b"
    assert (
        "not a lookup section"
        in (await tools.call("lookup.list_models", {"section": "ai.c"}))["error"]
    )
    # with no section yet, the tool works on its defaults
    empty = ConfigTools(write(tmp_path / "empty.toml", ""))
    assert (await empty.call("lookup.list_models", {}))["models"]
    assert CALLS[-1] == {}


async def test_a_tool_that_acts_asks_the_user_first(config: Path) -> None:
    ui = ScriptedUI(confirms=[False, True])
    tools = ConfigTools(config, ui=ui)
    assert (await tools.call("ping.send_test", {}))["declined"] is True
    # a channel's tool also gets the [user] values
    assert (await tools.call("ping.send_test", {}))["sent_to"] == "me@example.com"


def test_the_guide_has_the_plugins_tools_and_playbooks(config: Path) -> None:
    guide = ConfigTools(config).guide("ai")
    assert guide["tools"]["lookup.list_models"] == "The models of the server."
    assert "Pick a model with lookup.list_models." in guide["playbook"]
    assert "tools" not in ConfigTools(config).guide("item")


async def test_the_agent_is_told_of_the_tools_and_uses_them(tmp_path: Path, base: Path) -> None:
    tools = ConfigTools(base)
    prompt = system_prompt(tools.plugin_tools)
    assert "## Tools of the installed plugins" in prompt and "- lookup.list_models:" in prompt
    ScriptedAI.script.extend(
        [
            json.dumps({"tool": "lookup.list_models", "args": {}}),
            json.dumps({"tool": "finish", "args": {}}),
        ]
    )
    await chat(base, ScriptedUI(replies=["which models are there?"]))
    # the tool's result went back to the AI
    assert any("gemma3" in p for _, p in ScriptedAI.prompts)


class SharedAI(DemoAI):
    """An AI service that takes its key from a [shared] table it owns."""

    owned_sections = ("shared",)

    @classmethod
    def section_defaults(cls, name: str, owned: Mapping[str, Any]) -> Dict[str, Any]:
        return {"api_key": (owned.get("shared") or {}).get("api_key")}

    @classmethod
    def configure_tools(cls, provider: str) -> List[Dict[str, Any]]:
        return [{"name": "list_models", "help": "Models.", "run": list_models}]


class SharedChannel(DemoChannel):
    @classmethod
    def configure_tools(cls, provider: str) -> List[Dict[str, Any]]:
        return [{"name": "list_models", "help": "Clashes.", "run": list_models}]


async def test_a_tool_sees_what_the_section_takes_from_its_plugins_table(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(supported_ai_backends, "shared", SharedAI)
    monkeypatch.setitem(supported_channels, "shared", SharedChannel)
    path = write(
        tmp_path / "config.toml",
        '[shared]\napi_key = "${LOOKUP_KEY}"\n[ai.mine]\nprovider = "shared"\n',
    )
    tools = ConfigTools(path)
    # the channel's tool of the same name is left out, not mixed up with the AI's
    assert tools.plugin_tools["shared.list_models"].kind == "ai"
    await tools.call("shared.list_models", {})
    assert CALLS[-1]["api_key"] == "lk-very-secret"


def test_a_channel_adds_to_the_user_playbook(
    monkeypatch: pytest.MonkeyPatch, config: Path
) -> None:
    monkeypatch.setattr(
        PingChannel,
        "playbook",
        classmethod(lambda cls, kind: "ping_id is the recipient." if kind == "user" else ""),
        raising=False,
    )
    assert "ping_id is the recipient." in ConfigTools(config).guide("user")["playbook"]


async def test_without_a_ui_a_tool_that_acts_waits_for_confirmed(config: Path) -> None:
    tools = ConfigTools(config)
    result = await tools.call("ping.send_test", {})
    assert result["confirm_required"] and result["question"] == "Send a test message?"
    assert "sent_to" not in result
    assert (await tools.call("ping.send_test", {}, confirmed=True))["sent_to"] == "me@example.com"
    # a tool that only looks something up needs no confirmation
    assert (await tools.call("lookup.list_models", {}))["models"]
