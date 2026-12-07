"""``aimm configure``: edit the base config, or a tenant's file over it, in a chat."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from ai_marketplace_monitor.cli import CONFIG_NAME, base_config, setup_logging
from ai_marketplace_monitor.utils import amm_home

from .chat import chat
from .ui import ConsoleUI

__all__ = ["add_command", "configure_command"]


def configure_command(args: argparse.Namespace) -> int:
    """Run the configure chat on the file of ``--config`` (by default the base config)."""
    base = base_config(args.base)
    file = args.file.expanduser().resolve() if args.file is not None else base
    logger = setup_logging(args.verbose, None)
    try:
        saved = asyncio.run(
            chat(file, ConsoleUI(), base=None if file == base else base, logger=logger)
        )
    except KeyboardInterrupt:
        return 1
    return 0 if saved or file.exists() else 1


def add_command(commands: argparse._SubParsersAction) -> None:
    """Add ``aimm configure`` to aimm's command line (entry point ``ai_marketplace_monitor.commands``)."""
    sub = commands.add_parser(
        "configure",
        help="edit the configuration in a chat",
        description=(
            "Edit the base config, or a tenant's file laid over it (--config), in a chat with "
            "the configured AI, or with a few questions without one. Nothing is written until "
            "you confirm the change."
        ),
    )
    sub.add_argument(
        "--config",
        "-r",
        dest="file",
        type=Path,
        metavar="FILE",
        help="the file to edit: a tenant's file over the base config (default: the base config)",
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
