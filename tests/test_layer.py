"""``aimm configure --config FILE``: your own file over config.toml, which is only read."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import pytest

from aimm_configure import ConfigTools, cli

BASE = '[monitor]\ntenant_sections = ["item"]\n\n[user]\n'


@pytest.fixture
def base(tmp_path: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(BASE)
    return path


async def test_your_file_has_none_of_a_tenants_limits(base: Path, tmp_path: Path) -> None:
    mine = tmp_path / "mine.toml"
    tools = ConfigTools(mine, base, layer=True)
    listed = tools.list_sections()
    assert "over the base config" in listed["editing"]
    assert "this_file_may_set" not in listed and "secrets" not in listed
    # a kind the base keeps from tenants, and a secret as a reference
    result = tools.update_section("region.here", {"search_city": "houston", "radius": 10})
    assert result["ok"], result
    assert (await tools.save(confirmed=True))["saved"]
    assert "[region.here]" in mine.read_text() and base.read_text() == BASE
    with pytest.raises(ValueError, match="reference to an environment variable"):
        tools.update_section("user", {"demo_password": "literal"})


def test_a_tenants_file_keeps_its_limits(base: Path, tmp_path: Path) -> None:
    tools = ConfigTools(tmp_path / "alice.toml", base)
    with pytest.raises(ValueError, match="may not set"):
        tools.update_section("region.here", {"search_city": "houston"})


def test_config_edits_your_file_and_leaves_the_base(
    base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: Dict[str, object] = {}

    async def chat(file: Path, ui: object, **options: object) -> bool:
        seen.update(file=file, **options)
        return True

    monkeypatch.setattr(cli, "chat", chat)
    import aimm_core.cli
    from aimm_core.cli import parser

    monkeypatch.setattr(aimm_core.cli, "amm_home", base.parent)

    args = parser().parse_args(["configure", "--config", str(tmp_path / "m.toml")])
    assert args.func(args) == 0
    assert (seen["file"], seen["base"], seen["layer"]) == (tmp_path / "m.toml", base, True)
    # without --config it is config.toml itself
    seen.clear()
    args = parser().parse_args(["configure"])
    assert args.func(args) in (0, 1)
    assert (seen["file"], seen["base"], seen["layer"]) == (base, None, False)
