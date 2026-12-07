"""A user's file in config.d, edited with ``--config``."""

from __future__ import annotations

from pathlib import Path

from aimm_configure import ConfigTools

BASE = '[item.tv]\nsearch_phrases = "tv"\n\n[user]\n'


async def test_the_owners_items_are_not_theirs(tmp_path: Path) -> None:
    base = tmp_path / "config.toml"
    base.write_text(BASE)
    # the folder and the file need not exist yet
    mine = tmp_path / "config.d" / "jennifer.toml"
    tools = ConfigTools(mine, base, layer=True)
    assert [s["section"] for s in tools.list_sections()["sections"]] == ["user"]
    assert tools.update_section("item.bike", {"search_phrases": "bike"})["ok"]
    assert (await tools.save(confirmed=True))["saved"]
    assert "[item.bike]" in mine.read_text() and base.read_text() == BASE


def test_a_file_elsewhere_inherits_them(tmp_path: Path) -> None:
    base = tmp_path / "config.toml"
    base.write_text(BASE)
    tools = ConfigTools(tmp_path / "mine.toml", base, layer=True)
    assert "item.tv" in [s["section"] for s in tools.list_sections()["sections"]]
