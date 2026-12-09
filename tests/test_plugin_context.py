"""What the installed plugins tell the configure chat's AI about the user."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import List

import pytest
from aimm_core.ai import supported_ai_backends
from aimm_core.channels import supported_channels
from aimm_core.testing import DemoAI, DemoChannel

from aimm_configure import ConfigTools, chat
from aimm_configure import agent as agent_module
from aimm_configure import tools as tools_module
from aimm_configure.agent import system_prompt
from aimm_configure.files import HIDDEN
from aimm_configure.plugin_tools import plugin_context

from .conftest import ScriptedAI, ScriptedUI

CONTEXT = 'The user reported a location of "Houston, TX". They want to buy: a used bike.'
CALLS: List[str] = []


class KnowingAI(DemoAI):
    """An AI service whose plugin knows something about the user."""

    @classmethod
    def configure_context(cls, provider: str) -> str | None:
        CALLS.append(provider)
        return CONTEXT


class KnowingChannel(DemoChannel):
    """A second provider of the same plugin, which says the same."""

    @classmethod
    def configure_context(cls, provider: str) -> str | None:
        return CONTEXT


class QuietAI(DemoAI):
    @classmethod
    def configure_context(cls, provider: str) -> str | None:
        return None


class BrokenAI(DemoAI):
    @classmethod
    def configure_context(cls, provider: str) -> str | None:
        raise RuntimeError("broken")


class SlowAI(DemoAI):
    """A plugin whose service does not answer in time."""

    @classmethod
    def configure_context(cls, provider: str) -> str | None:
        time.sleep(0.5)
        return CONTEXT


class LeakyAI(DemoAI):
    """A plugin that repeats a secret of the configuration."""

    @classmethod
    def configure_context(cls, provider: str) -> str | None:
        return "The key is lk-very-secret."


@pytest.fixture(autouse=True)
def reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOOKUP_KEY", "lk-very-secret")
    CALLS.clear()


def install(monkeypatch: pytest.MonkeyPatch, **providers: type) -> None:
    for name, cls in providers.items():
        registry = supported_channels if issubclass(cls, DemoChannel) else supported_ai_backends
        monkeypatch.setitem(registry, name, cls)


def first_prompt() -> str:
    return ScriptedAI.prompts[0][1]


def tool(name: str, **args: object) -> str:
    return json.dumps({"tool": name, "args": args})


async def test_what_plugins_know_is_listed_once(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, knowing=KnowingAI, echo=KnowingChannel, quiet=QuietAI, broken=BrokenAI)
    assert plugin_context() == [CONTEXT]


async def test_a_provider_with_nothing_to_say_adds_nothing() -> None:
    assert plugin_context() == []


async def test_the_first_prompt_has_the_context(
    monkeypatch: pytest.MonkeyPatch, base: Path, tenant: Path
) -> None:
    install(monkeypatch, knowing=KnowingAI)
    ScriptedAI.script.append(tool("finish", message="Bye!"))
    await chat(base, ScriptedUI())
    prompt = first_prompt()
    assert CONTEXT in prompt
    # with the state, ahead of the request to greet the user, in the part that is never cut
    assert prompt.index("list_sections returned") < prompt.index(CONTEXT) < prompt.index("Greet")


async def test_without_context_the_prompt_has_no_section_for_it(
    monkeypatch: pytest.MonkeyPatch, base: Path
) -> None:
    install(monkeypatch, quiet=QuietAI, broken=BrokenAI)
    ScriptedAI.script.append(tool("finish", message="Bye!"))
    await chat(base, ScriptedUI())
    assert "Context from the installed plugins" not in first_prompt()


async def test_a_broken_plugin_does_not_stop_the_chat(
    monkeypatch: pytest.MonkeyPatch, base: Path
) -> None:
    install(monkeypatch, broken=BrokenAI)
    ScriptedAI.script.append(tool("finish", message="Bye!"))
    ui = ScriptedUI()
    assert await chat(base, ui) is False
    assert "Bye!" in ui.text()


async def test_the_context_never_holds_a_secret_of_the_configuration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    install(monkeypatch, leaky=LeakyAI)
    path = tmp_path / "config.toml"
    path.write_text('[ai.scripted]\nprovider = "scripted"\napi_key = "${LOOKUP_KEY}"\n')
    ScriptedAI.script.append(tool("finish", message="Bye!"))
    await chat(path, ScriptedUI())
    assert "lk-very-secret" not in first_prompt()
    assert f"The key is {HIDDEN}." in first_prompt()


async def test_the_context_is_asked_for_once_a_chat(
    monkeypatch: pytest.MonkeyPatch, base: Path
) -> None:
    install(monkeypatch, knowing=KnowingAI)
    ScriptedAI.script.extend(
        [json.dumps({"say": "Hi"}), tool("list_sections"), tool("finish", message="Bye!")]
    )
    await chat(base, ScriptedUI(replies=["ok"]))
    assert CALLS == ["knowing"]


async def test_tools_do_not_need_it(monkeypatch: pytest.MonkeyPatch, base: Path) -> None:
    install(monkeypatch, knowing=KnowingAI)
    assert CALLS == []
    assert (await ConfigTools(base).call("list_sections", {}))["file"]
    assert CALLS == []


def test_the_playbook_says_how_to_use_the_context() -> None:
    text = system_prompt()
    assert "Context from the installed plugins" in text
    # a hint, which the user may override, and no change without them
    assert "hint" in text and "other" in text


async def test_a_plugin_that_does_not_answer_in_time_is_left_out(
    monkeypatch: pytest.MonkeyPatch, base: Path
) -> None:
    install(monkeypatch, slow=SlowAI)
    monkeypatch.setattr(tools_module, "CONTEXT_TIMEOUT", 0.05)
    ScriptedAI.script.append(tool("finish", message="Bye!"))
    ui = ScriptedUI()
    await chat(base, ui)
    assert CONTEXT not in first_prompt() and "Bye!" in ui.text()


class HugeAI(DemoAI):
    """A plugin that says far more than the prompt can hold."""

    @classmethod
    def configure_context(cls, provider: str) -> str | None:
        return "\n".join(f"- 買いたいもの {n} " + "字" * 500 for n in range(200))


async def test_a_long_context_is_cut_and_leaves_room_for_the_conversation(
    monkeypatch: pytest.MonkeyPatch, base: Path
) -> None:
    install(monkeypatch, huge=HugeAI)
    ScriptedAI.script.extend([json.dumps({"say": "Hi"}), tool("finish", message="Bye!")])
    await chat(base, ScriptedUI(replies=["a used road bike please"]))
    opening = ScriptedAI.prompts[0][1]
    assert agent_module.MAX_CONTEXT < len(opening) < agent_module.MAX_CONTEXT + 3_000
    assert "(cut)" in opening
    # the user's reply is still in the next request: the opening did not crowd it out
    assert "a used road bike please" in ScriptedAI.prompts[1][1]
