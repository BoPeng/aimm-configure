from pathlib import Path

from aimm_core import cli

from aimm_configure import cli as configure_cli


def test_command_is_registered():
    args = cli.parser().parse_args(
        ["configure", "--config", "alice.toml", "--base", "b.toml", "-v"]
    )
    assert args.func is configure_cli.configure_command
    assert args.file == Path("alice.toml") and args.base == Path("b.toml") and args.verbose


def test_command_runs_chat(tmp_path, monkeypatch):
    calls = []

    async def fake_chat(file, ui, *, base=None, logger=None, layer=False):
        calls.append((file, base))
        return True

    monkeypatch.setattr(configure_cli, "chat", fake_chat)
    base = tmp_path / "config.toml"
    tenant = tmp_path / "alice.toml"
    assert cli.main(["configure", "--config", str(tenant), "--base", str(base)]) == 0
    assert cli.main(["configure", "--base", str(tmp_path)]) == 0
    assert cli.main(["configure", "--config", str(base), "--base", str(base)]) == 0
    assert calls == [(tenant, base), (base, None), (base, None)]
