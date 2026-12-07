"""The users of a configuration: a plain [user], and [user.<name>] sections."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from aimm_configure import ConfigTools

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

TEXT = """\
[user]
max_retries = 3

# jen's
[user.jen]
remind = "1 day"
"""


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(TEXT)
    return path


async def change(tools: ConfigTools, section: str, values: dict) -> None:
    result = tools.update_section(section, values)
    assert result["ok"], result
    assert (await tools.save(confirmed=True))["saved"]


def test_each_user_is_a_section(file: Path) -> None:
    tools = ConfigTools(file)
    listed = [s["section"] for s in tools.list_sections()["sections"]]
    assert listed == ["user", "user.jen"]
    shown = tools.show_section("user")["in_this_file"]
    assert shown == {"max_retries": 3}
    assert tools.show_section("user.jen")["in_this_file"] == {"remind": "1 day"}


async def test_a_named_user_is_added_and_removed(file: Path) -> None:
    tools = ConfigTools(file)
    await change(tools, "user.bob", {"remind": "2 days"})
    data = tomllib.loads(file.read_text())
    assert data["user"]["bob"] == {"remind": "2 days"} and data["user"]["max_retries"] == 3
    assert "# jen's" in file.read_text()
    assert tools.remove_section("user.bob")["ok"]
    assert (await tools.save(confirmed=True))["saved"]
    assert "bob" not in tomllib.loads(file.read_text())["user"]


async def test_changing_the_plain_section_keeps_the_named_users(file: Path) -> None:
    await change(ConfigTools(file), "user", {"max_retries": 4})
    data = tomllib.loads(file.read_text())["user"]
    assert data == {"max_retries": 4, "jen": {"remind": "1 day"}}
    tools = ConfigTools(file)
    assert tools.remove_section("user")["ok"]
    assert (await tools.save(confirmed=True))["saved"]
    assert tomllib.loads(file.read_text())["user"] == {"jen": {"remind": "1 day"}}


def test_a_file_is_checked_as_its_own_account(tmp_path: Path) -> None:
    base = tmp_path / "config.toml"
    base.write_text('[marketplace.demo]\nsearch_city = "houston"\n')
    # tom.toml has a user tom without writing one
    tools = ConfigTools(tmp_path / "tom.toml", base, layer=True)
    result = tools.update_section("item.bike", {"search_phrases": "bike", "notify": ["tom"]})
    assert result["ok"], result
    assert ConfigTools(base).update_section(
        "item.bike", {"search_phrases": "bike", "notify": ["tom"]}
    )["errors"]
