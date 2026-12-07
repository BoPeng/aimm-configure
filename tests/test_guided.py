import sys

from aimm_configure import chat
from aimm_configure.guided import item_name

from .conftest import ScriptedUI

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

BASE = '[marketplace.demo]\nsearch_city = "houston"\n'


def test_item_name():
    assert item_name("Used iPhone 13!", []) == "used_iphone_13"
    assert item_name("bike", ["bike"]) == "bike_2"
    assert item_name("???", []) == "item"


async def test_guided_add_change_remove(tmp_path):
    base = tmp_path / "config.toml"
    base.write_text(BASE)
    tenant = tmp_path / "bob.toml"
    ui = ScriptedUI(
        replies=[
            "1",
            "used iphone, iphone 13",
            "300",
            "Good condition, no cracks",
            "2",
            "1",
            "",  # keep the phrases
            "250",
            "",  # keep the description
            "4",
            "3",
            "used_iphone",
            "5",
        ],
        confirms=[True, True, True],
    )
    assert await chat(tenant, ui, base=base) is True
    said = ui.text()
    assert "No AI service is configured" in said
    assert "used_iphone: searches ['used iphone', 'iphone 13'], max price 250" in said
    assert tomllib.loads(tenant.read_text()) == {}
    assert base.read_text() == BASE
    # each save was backed up
    assert len(list((tmp_path / "backups").iterdir())) == 2


async def test_guided_declined_and_invalid(tmp_path):
    base = tmp_path / "config.toml"
    base.write_text(BASE)
    ui = ScriptedUI(replies=["1", "bike", "cheap", "", "1", "bike", "", "", "9"], confirms=[False])
    assert await chat(base, ui) is False
    said = ui.text()
    assert "cannot be saved" in said and "max_price" in said
    assert "Not saved." in said
    assert "Please choose 1 to 5." in said
    assert base.read_text() == BASE


async def test_starter_config_for_a_new_base(tmp_path):
    base = tmp_path / "home" / "config.toml"
    ui = ScriptedUI(replies=[], confirms=[True])
    # the starter has [ai.scripted], whose script is empty: the AI fails, then the user leaves
    assert await chat(base, ui) is True
    data = tomllib.loads(base.read_text())
    assert "demo" in data["marketplace"] and "scripted" in data["ai"]
    assert "still needs fixing" in ui.text()
