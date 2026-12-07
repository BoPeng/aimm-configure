"""``aimm configure``: edit config.toml, or your own file over it (``--config``), in a chat."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from aimm_core.cli import CONFIG_NAME, base_config, setup_logging
from aimm_core.utils import amm_home

from .chat import chat
from .ui import ConsoleUI

__all__ = ["add_command", "configure_command"]


def configure_command(args: argparse.Namespace) -> int:
    """Run the configure chat on the file of ``--config`` (by default the base config)."""
    base = base_config(args.base)
    file = args.file.expanduser().resolve() if args.file is not None else base
    logger = setup_logging(args.verbose, None)
    try:
        layer = file != base
        saved = asyncio.run(
            chat(file, ConsoleUI(), base=base if layer else None, logger=logger, layer=layer)
        )
    except KeyboardInterrupt:
        return 1
    return 0 if saved or file.exists() else 1


def add_command(commands: argparse._SubParsersAction) -> None:
    """Add ``aimm configure`` to aimm's command line (entry point ``aimm_core.commands``)."""
    sub = commands.add_parser(
        "configure",
        help="edit the configuration in a chat",
        description=(
            "Edit config.toml, or your own file laid over it (--config; config.toml is then "
            "only read), in a chat with the configured AI, or with a few questions without one. Nothing is written until "
            "you confirm the change."
        ),
    )
    sub.add_argument(
        "--config",
        "-r",
        dest="file",
        type=Path,
        metavar="FILE",
        help="your own file to edit, over config.toml (default: config.toml itself)",
    )
    sub.add_argument(
        "--base",
        type=Path,
        metavar="PATH",
        help=(
            f"the base config (read only when another file is edited), or a directory with "
            f"{CONFIG_NAME} (default: {amm_home / CONFIG_NAME})"
        ),
    )
    sub.add_argument("--verbose", "-v", action="store_true", help="show debug messages")
    sub.set_defaults(func=configure_command)
