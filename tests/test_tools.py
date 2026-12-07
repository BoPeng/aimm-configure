from typing import Any, Dict, List

import pytest
from ai_marketplace_monitor.marketplaces import supported_marketplaces
from ai_marketplace_monitor.testing import DemoMarketplace

from aimm_configure import ConfigTools
from aimm_configure.guide import starter_sections

from .conftest import BASE, ScriptedUI


async def test_tenant_layered_over_read_only_base(base, tenant):
    tools = ConfigTools(tenant, base)
    assert not tools.is_base
    listed = tools.list_sections()
    assert {"section": "marketplace.demo", "in_this_file": False, "from_base": True}.items() <= (
        listed["sections"][1].items()
    )
    assert listed["this_file_may_set"] == ["item", "user", "marketplace"]
    # refine the base's marketplace in the tenant's file
    result = tools.update_section("marketplace.demo", {"search_city": "austin"})
    assert result["ok"], result
    shown = tools.show_section("marketplace.demo")
    assert shown["from_base"] == {"search_city": "houston"}
    assert shown["in_this_file"] == {"search_city": "austin"}
    assert shown["in_effect"] == {"search_city": "austin"}
    ui = ScriptedUI(confirms=[True])
    tools.ui = ui
    saved = await tools.save()
    assert saved["saved"], saved
    assert tenant.read_text() == '[marketplace.demo]\nsearch_city = "austin"\n'
    assert base.read_text() == BASE  # never written
    assert "backup" not in saved  # a new file has nothing to back up


def test_tenant_limits(base, tenant):
    tools = ConfigTools(tenant, base)
    # a kind the base does not allow
    with pytest.raises(ValueError, match="may not set"):
        tools.update_section("ai.mine", {"provider": "scripted"})
    # a secret
    with pytest.raises(ValueError, match="secret"):
        tools.update_section("item.phone", {"search_phrases": ["iphone"], "api_key": "${KEY}"})
    # a locked key
    result = tools.update_section("marketplace.demo", {"category": "phones"})
    assert not result["ok"] and "locks" in result["errors"][0]
    assert tools.unsaved() is None


def test_secrets_in_the_base(base):
    tools = ConfigTools(base)
    assert tools.is_base
    shown = tools.show_section("ai.scripted")
    assert shown["in_this_file"] == {"api_key": "<secret, hidden>"}
    assert "sk-very-secret" not in str(tools.list_sections())
    with pytest.raises(ValueError, match="reference"):
        tools.update_section("ai.scripted", {"api_key": "sk-other"})
    assert tools.update_section("ai.scripted", {"api_key": "${SCRIPTED_KEY}"})["ok"]


async def test_save_shows_diff_backs_up_and_keeps_comments(base):
    tools = ConfigTools(base, ui=ScriptedUI(confirms=[True]))
    result = tools.update_section(
        "item.phone", {"search_phrases": ["iphone 13"], "max_price": 300}
    )
    assert result["ok"], result
    saved = await tools.save()
    assert saved["saved"], saved
    text = base.read_text()
    assert text.startswith(BASE)  # comments and sections kept, the item added
    assert '[item.phone]\nsearch_phrases = ["iphone 13"]\nmax_price = 300\n' in text
    assert open(saved["backup"]).read() == BASE
    diff = tools.ui.said[0][1]
    assert '+search_phrases = ["iphone 13"]' in diff
    assert "sk-very-secret" not in diff
    assert saved["still_needed"] == ["Config file does not contain a user section."]


async def test_declined_save_writes_nothing(base):
    tools = ConfigTools(base, ui=ScriptedUI(confirms=[False]))
    tools.update_section("item.phone", {"search_phrases": ["iphone"]})
    result = await tools.save()
    assert result["declined"] and not result["saved"]
    assert base.read_text() == BASE
    assert tools.unsaved() == "item.phone"
    assert tools.discard() == {"discarded": "item.phone"}
    assert tools.unsaved() is None


def test_invalid_change_leaves_the_draft(base):
    tools = ConfigTools(base)
    result = tools.update_section(
        "item.phone", {"search_phrases": ["iphone"], "max_price": "cheap"}
    )
    assert not result["ok"] and "max_price" in result["errors"][0]
    assert tools.unsaved() is None
    result = tools.update_section("item.phone", {"search_phrases": ["iphone"], "colour": "red"})
    assert not result["ok"] and "colour" in result["errors"][0]


def test_one_section_at_a_time(base):
    tools = ConfigTools(base)
    assert tools.update_section("item.phone", {"search_phrases": ["iphone"]})["ok"]
    assert tools.update_section("item.phone", {"max_price": 200})["ok"]
    with pytest.raises(ValueError, match="unsaved change"):
        tools.update_section("item.bike", {"search_phrases": ["bike"]})
    with pytest.raises(ValueError, match="unsaved change"):
        tools.finish()
    assert tools.finish(discard=True)["finished"]
    assert tools.unsaved() is None


def test_unset_and_remove(base, tmp_path):
    tools = ConfigTools(base)
    tools.update_section("item.phone", {"search_phrases": ["iphone"], "max_price": 200})
    result = tools.update_section("item.phone", {}, unset=["max_price"])
    assert result["in_this_file"] == {"search_phrases": ["iphone"]}
    tools.discard()
    assert tools.remove_section("ai.scripted")["ok"]
    assert tools.unsaved() == "ai.scripted"
    with pytest.raises(ValueError, match=r"no \[item\.nothing\]"):
        tools.remove_section("item.nothing")


def test_check(base):
    tools = ConfigTools(base)
    assert tools.check() == {
        "valid": True,
        "still_needed": ["Config file does not contain a user section."],
    }


async def test_call_returns_errors(base):
    tools = ConfigTools(base)
    assert "no tool" in (await tools.call("nope", {}))["error"]
    assert "takes no" in (await tools.call("check", {"x": 1}))["error"]
    assert "Name the section" in (await tools.call("show_section", {"section": "item"}))["error"]
    result = await tools.call(
        "update_section", {"section": "item.phone", "values": {"search_phrases": ["x"]}}
    )
    assert result["ok"] and result["unsaved_change"] == "item.phone"


def test_guide(base, monkeypatch):
    monkeypatch.setattr(
        DemoMarketplace, "option_help", classmethod(lambda cls: {"category": "The demo shelf."})
    )
    monkeypatch.setattr(
        DemoMarketplace,
        "playbook",
        classmethod(lambda cls, name: "Demo items need a category." if name == "item" else ""),
    )
    tools = ConfigTools(base)
    found = tools.guide("item")
    options: Dict[str, Any] = {o["name"]: o for o in found["options"]}
    assert options["search_phrases"]["help"].startswith("What the user would type")
    assert options["category"]["help"] == "The demo shelf."
    assert "Demo items need a category." in found["playbook"]
    assert found["playbook"].startswith("# Items")
    ai = tools.guide("ai")
    assert "scripted" in ai["providers"]
    assert {o["name"]: o for o in ai["options"]}["api_key"]["secret"] is True
    assert "[marketplace.demo]" in tools.guide("marketplace")["starter_sections"]["demo"]
    with pytest.raises(ValueError):
        tools.guide("nothing")


def test_starter_sections():
    text = starter_sections()
    assert "[marketplace.demo]" in text and "[ai.scripted]" in text


class StrictMarketplace(DemoMarketplace):
    market_type = "strict"
    strict_locations = True

    @classmethod
    def find_location(cls, place: str) -> List[Dict[str, Any]]:
        return [{"place": "Austin, TX", "detail": "", "search_city": "austin-code"}]

    @classmethod
    def location_from_url(cls, text: str) -> str | None:
        return "pasted-code" if "strict.example/" in text else None


def test_strict_locations(tmp_path, monkeypatch):
    monkeypatch.setitem(supported_marketplaces, "strict", StrictMarketplace)
    path = tmp_path / "config.toml"
    path.write_text('[marketplace.strict]\nsearch_city = "houston"\n')
    tools = ConfigTools(path)
    result = tools.update_section("marketplace.strict", {"search_city": "guessed"})
    assert not result["ok"] and "never guess" in result["errors"][0]
    assert tools.find_location("Austin")["found"]["strict"][0]["search_city"] == "austin-code"
    assert tools.update_section("marketplace.strict", {"search_city": "austin-code"})["ok"]
    tools.discard()
    tools.note_user_text("see https://strict.example/search?q=x")
    assert tools.update_section("marketplace.strict", {"search_city": ["pasted-code", "houston"]})[
        "ok"
    ]


def test_find_location_without_lookup(base):
    tools = ConfigTools(base)
    assert "cannot look places up" in tools.find_location("Austin")["found"]["demo"]


async def test_without_a_ui_save_returns_the_diff_until_confirmed(base):
    tools = ConfigTools(base)
    tools.update_section("item.phone", {"search_phrases": ["iphone"]})
    result = await tools.call("save", {})
    assert result["confirm_required"] and not result["saved"]
    assert '+search_phrases = ["iphone"]' in result["diff"]
    assert "sk-very-secret" not in result["diff"]
    assert base.read_text() == BASE and tools.unsaved() == "item.phone"
    saved = await tools.call("save", {}, confirmed=True)
    assert saved["saved"], saved
    assert '[item.phone]\nsearch_phrases = ["iphone"]\n' in base.read_text()
    assert tools.unsaved() is None


async def test_confirmed_does_not_bypass_a_ui(base):
    tools = ConfigTools(base, ui=ScriptedUI(confirms=[False]))
    tools.update_section("item.phone", {"search_phrases": ["iphone"]})
    result = await tools.call("save", {}, confirmed=True)
    assert result["declined"] and base.read_text() == BASE
