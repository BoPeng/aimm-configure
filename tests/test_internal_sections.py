"""Where aimm keeps its data is not a kind of section the chat offers, whatever is installed."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest
from ai_marketplace_monitor.store import supported_stores
from ai_marketplace_monitor.testing import MemoryStore

from aimm_configure import TOOLS, ConfigTools
from aimm_configure.agent import system_prompt
from aimm_configure.guide import KINDS, agent_playbook

from .conftest import ScriptedUI


class OtherStore(MemoryStore):
    """A store provider besides the built-in one, as another install may have."""


@pytest.fixture(params=[False, True], ids=["builtin-only", "another-store"])
def another_store(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    if request.param:
        monkeypatch.setitem(supported_stores, "other", OtherStore)
    return bool(request.param)


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text('[storage.local]\npath = "aimm.db"\n\n[item.bike]\nsearch_phrases = "bike"\n')
    return path


def _kind(value: object, kind: str) -> object:
    return value.format(kind) if isinstance(value, str) else value


async def test_storage_is_never_offered(another_store: bool, config: Path) -> None:
    assert "storage" not in KINDS
    assert "storage" not in TOOLS["guide"][1]["kind"]
    assert "storage" not in agent_playbook()
    tools = ConfigTools(config)
    assert "storage" not in system_prompt(tools.plugin_tools)
    assert not [t for t in tools.plugin_tools.values() if t.kind == "storage"]
    listed = tools.list_sections()
    assert [s["section"] for s in listed["sections"]] == ["item.bike"]
    assert "storage" not in str({k: v for k, v in listed.items() if k != "file"})
    # as an unknown kind: the same error, which says nothing more about it
    calls: List[Tuple[str, Dict[str, Any]]] = [
        ("guide", {"kind": "{}"}),
        ("show_section", {"section": "{}.local"}),
        ("update_section", {"section": "{}.local", "values": {"path": "x.db"}}),
        ("remove_section", {"section": "{}.local"}),
    ]
    for name, args in calls:
        error = await tools.call(name, {k: _kind(v, "storage") for k, v in args.items()})
        unknown = await tools.call(name, {k: _kind(v, "nosuch") for k, v in args.items()})
        assert error["error"] == unknown["error"].replace("nosuch", "storage"), name
        assert "There are no [storage] sections; the kinds are ai," in error["error"]
    assert tools.unsaved() is None


async def test_a_storage_section_survives_a_save(config: Path) -> None:
    tools = ConfigTools(config, ui=ScriptedUI(confirms=[True]))
    assert tools.update_section("item.bike", {"max_price": 300})["ok"]
    assert (await tools.save())["saved"]
    text = config.read_text()
    assert text.startswith('[storage.local]\npath = "aimm.db"\n')
    assert "max_price = 300" in text
