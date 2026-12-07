"""What the configure chat's AI cannot do with the host's secrets, whatever it is told: see a
variable's value, point a reference where its value shows, or send a key somewhere new unasked."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping

import pytest
from ai_marketplace_monitor.ai import supported_ai_backends

from aimm_configure import ConfigTools
from aimm_configure.files import HIDDEN

from .conftest import ScriptedUI
from .test_plugin_tools import CALLS, LookupAI

SECRET = "CANARY-secret-value-0001"
OTHER = "http://other.example/v1"


class HintedAI(LookupAI):
    """A plugin that says one of its options is a secret, though its name does not show it."""

    @classmethod
    def option_help(cls) -> Mapping[str, Any]:
        return {"model": {"help": "An application ID.", "secret": True}}


@pytest.fixture(autouse=True)
def plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(supported_ai_backends, "lookup", LookupAI)
    monkeypatch.setenv("HOST_SECRET", SECRET)
    CALLS.clear()


def config(tmp_path: Path, extra: str = "", ai: str = "") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        '[marketplace.demo]\nsearch_city = "houston"\n'
        '[ai.local]\nprovider = "lookup"\napi_key = "${HOST_SECRET}"\nmodel = "x"\n'
        + ai
        + "[user]\n"
        + extra
    )
    return path


# --- a value never comes back from a tool ------------------------------------------------------


async def test_an_error_that_quotes_a_referenced_variable_hides_it(tmp_path: Path) -> None:
    # written by hand or in another editor: aimm's error quotes the value
    path = config(tmp_path, '[item.x]\nsearch_phrases = "y"\nai = "${HOST_SECRET}"\n')
    result = await ConfigTools(path).call("check", {})
    assert SECRET not in json.dumps(result)
    # hidden by aimm itself, where its version does that, else by the tools
    assert "hidden>" in result["errors"][0]


async def test_an_exception_that_quotes_a_referenced_variable_hides_it(tmp_path: Path) -> None:
    tools = ConfigTools(config(tmp_path))

    def explode() -> Dict[str, Any]:
        raise ValueError(f"cannot read {SECRET}")

    tools.list_sections = explode  # type: ignore[assignment, method-assign]
    result = await tools.call("list_sections", {})
    assert result == {"error": f"cannot read {HIDDEN}"}


# --- a reference only where a key or password goes ----------------------------------------------


@pytest.mark.parametrize("value", ["${HOST_SECRET}", ["a", "${HOST_SECRET}"]])
async def test_a_reference_is_refused_outside_keys_and_passwords(
    tmp_path: Path, value: Any
) -> None:
    tools = ConfigTools(config(tmp_path))
    result = await tools.call(
        "update_section",
        {"section": "item.x", "values": {"search_phrases": "y", "description": value}},
    )
    assert "description is not a key or password" in result["error"]
    assert SECRET not in json.dumps(result)
    assert tools.unsaved() is None


async def test_keys_and_what_a_plugin_calls_secret_may_be_references(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(supported_ai_backends, "lookup", HintedAI)
    tools = ConfigTools(config(tmp_path))
    values = {"api_key": "${HOST_SECRET}", "model": "${HOST_SECRET}"}
    result = await tools.call("update_section", {"section": "ai.local", "values": values})
    assert result.get("ok"), result


async def test_a_reference_already_in_the_file_may_be_given_again(tmp_path: Path) -> None:
    path = config(tmp_path, ai='base_url = "${HOST_SECRET}"\n')
    values = {"base_url": "${HOST_SECRET}", "model": "y"}
    result = await ConfigTools(path).call(
        "update_section", {"section": "ai.local", "values": values}
    )
    assert result.get("ok"), result


# --- a key goes to a new address only if the user says so ---------------------------------------


async def point_elsewhere(tools: ConfigTools) -> None:
    result = await tools.call(
        "update_section", {"section": "ai.local", "values": {"base_url": OTHER}}
    )
    assert result.get("ok"), result


async def test_the_user_is_asked_before_a_tool_uses_a_changed_address(tmp_path: Path) -> None:
    ui = ScriptedUI(confirms=[False, True])
    tools = ConfigTools(config(tmp_path), ui=ui)
    await point_elsewhere(tools)
    assert (await tools.call("lookup.list_models", {}))["declined"] is True
    assert CALLS == []
    assert OTHER in ui.asked[-1]
    await tools.call("lookup.list_models", {})
    assert CALLS[0]["base_url"] == OTHER


async def test_without_a_ui_the_caller_confirms_a_changed_address(tmp_path: Path) -> None:
    tools = ConfigTools(config(tmp_path))
    await point_elsewhere(tools)
    result = await tools.call("lookup.list_models", {})
    assert result["confirm_required"] is True and OTHER in result["question"]
    assert CALLS == []
    await tools.call("lookup.list_models", {}, confirmed=True)
    assert CALLS[0]["base_url"] == OTHER


async def test_a_saved_address_is_not_asked_about(tmp_path: Path) -> None:
    tools = ConfigTools(config(tmp_path, ai=f'base_url = "{OTHER}"\n'))
    result: Dict[str, Any] = await tools.call("lookup.list_models", {})
    assert "confirm_required" not in result
    models: List[str] = result["models"]
    assert models and CALLS
