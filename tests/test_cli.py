from pathlib import Path

from aimm_core import cli

from aimm_configure import cli as configure_cli


def test_command_is_registered():
    args = cli.parser().parse_args(["configure", "--config", "alice.toml", "-v"])
    assert args.func is configure_cli.configure_command
    assert args.file == Path("alice.toml") and args.verbose and not hasattr(args, "base")


def test_command_runs_chat(tmp_path, monkeypatch):
    calls = []

    async def fake_chat(file, ui, *, base=None, logger=None, layer=False):
        calls.append((file, base))
        return True

    monkeypatch.setattr(configure_cli, "chat", fake_chat)
    monkeypatch.setattr(cli, "amm_home", tmp_path)
    base = tmp_path / "config.toml"
    tenant = tmp_path / "alice.toml"
    assert cli.main(["configure", "--config", str(tenant)]) == 0
    assert cli.main(["configure"]) in (0, 1)
    assert cli.main(["configure", "--config", str(base)]) in (0, 1)
    assert calls == [(tenant, base), (base, None), (base, None)]
