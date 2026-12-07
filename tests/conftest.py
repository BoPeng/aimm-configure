"""Fixtures: demo providers, temp config files, a scripted UI and a scripted AI."""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar, List, Tuple

import pytest
from ai_marketplace_monitor.ai import AIConfig, supported_ai_backends
from ai_marketplace_monitor.testing import DemoAI, install_demo_providers

from aimm_configure import agent

BASE = """\
# the base config
[monitor]
tenant_sections = ["item", "user", "marketplace"]
locked_keys = ["marketplace.demo.category"]

[marketplace.demo]
# where to search
search_city = "houston"

[ai.scripted]
api_key = "sk-very-secret"
"""


class ScriptedUI:
    """A ChatUI that replies from lists, and records what it was told."""

    def __init__(self, replies: List[str] | None = None, confirms: List[bool] | None = None):
        self.replies = list(replies or [])
        self.confirms = list(confirms or [])
        self.said: List[Tuple[str, str]] = []
        self.asked: List[str] = []

    async def say(self, text: str, kind: str = "info") -> None:
        self.said.append((kind, text))

    async def ask(self, prompt: str) -> str:
        self.asked.append(prompt)
        if not self.replies:
            raise EOFError
        return self.replies.pop(0)

    async def confirm(self, prompt: str) -> bool:
        self.asked.append(prompt)
        if not self.confirms:
            raise EOFError
        return self.confirms.pop(0)

    def text(self) -> str:
        return "\n".join(text for _, text in self.said)


class ScriptedAI(DemoAI):
    """An AI service that answers the configure chat from ``script`` (class-wide)."""

    script: ClassVar[List[Any]] = []
    prompts: ClassVar[List[Tuple[str, str]]] = []

    def __init__(self, config: AIConfig, logger: Any = None) -> None:
        super().__init__(config, logger)
        self.answers = ScriptedAI.script

    def complete(self, system: str, prompt: str, image: Any = None, timeout: Any = None) -> str:
        ScriptedAI.prompts.append((system, prompt))
        if not self.answers:
            raise RuntimeError("the script is over")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture(autouse=True)
def providers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    install_demo_providers(monkeypatch)
    monkeypatch.setitem(supported_ai_backends, "scripted", ScriptedAI)
    monkeypatch.setattr(ScriptedAI, "script", [])
    monkeypatch.setattr(ScriptedAI, "prompts", [])
    monkeypatch.setenv("AIMM_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(agent, "RETRY_DELAY", 0)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(BASE)
    return path


@pytest.fixture
def tenant(tmp_path: Path) -> Path:
    return tmp_path / "alice.toml"
