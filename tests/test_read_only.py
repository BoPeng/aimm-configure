"""A config file that is not writable is read-only: shown, never changed."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterator

import pytest

from aimm_configure import ConfigTools

if os.geteuid() == 0:  # root writes any file
    pytest.skip("permissions do not stop root", allow_module_level=True)


@pytest.fixture
def base(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "config.toml"
    path.write_text('[item.bike]\nsearch_phrases = "bike"\n')
    path.chmod(0o444)
    yield path
    path.chmod(0o644)


async def test_a_read_only_file_is_not_changed(base: Path) -> None:
    tools = ConfigTools(base)
    assert tools.read_only and tools.list_sections()["read_only"] is True
    with pytest.raises(ValueError, match=r"config\.toml is read-only"):
        tools.update_section("item.tv", {"search_phrases": "tv"})
    with pytest.raises(ValueError, match="read-only"):
        tools.remove_section("item.bike")
    result = await tools.call("update_section", {"section": "item.tv", "values": {}})
    assert "read-only" in result["error"]
    assert "item.tv" not in base.read_text()


async def test_a_file_over_a_read_only_base_is_edited(base: Path, tmp_path: Path) -> None:
    mine = tmp_path / "default.toml"
    mine.write_text("")
    tools = ConfigTools(mine, base=base)
    assert not tools.read_only and "read_only" not in tools.list_sections()
    assert tools.update_section("item.tv", {"search_phrases": "tv"})["ok"]
    assert (await tools.save(confirmed=True))["saved"]
    assert "[item.tv]" in mine.read_text()


def test_a_file_that_does_not_exist_yet_can_be_made(tmp_path: Path) -> None:
    assert not ConfigTools(tmp_path / "new.toml").read_only
