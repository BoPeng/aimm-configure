"""[email.*] sections in the configure tools."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, List

import pytest
from aimm_core.channels import supported_emails
from aimm_core.notification import CHANNEL, RECIPIENT, NotificationConfig, notification_field

from aimm_configure import ConfigTools, guide


@dataclass
class DemoMail(NotificationConfig):
    notify_method = "demomail"
    section_kind: ClassVar[str] = "email"
    display_name = "Demo Mail"
    required_fields: ClassVar[List[str]] = ["mail_host"]

    mail_host: str | None = notification_field(CHANNEL)
    mail_to: str | None = notification_field(RECIPIENT)

    @classmethod
    def playbook(cls: type, kind: str) -> str:
        return "Use demo mail." if kind == "email" else ""

    @classmethod
    def configure_tools(cls: type, provider: str) -> list:
        return [{"name": "peek", "help": "peek", "run": lambda section: dict(section)}]


@pytest.fixture(autouse=True)
def mail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(supported_emails, "demomail", DemoMail)  # type: ignore[arg-type]


def test_email_is_a_kind_the_chat_edits() -> None:
    assert "email" in guide.KINDS
    # an installed email plugin (aimm-email) may add its own
    assert guide.providers("email")["demomail"] == "Demo Mail"
    assert guide.starter_config("email", "demomail") == "[email.demomail]\n"
    assert "Use demo mail." in guide.playbook("email", {})
    assert "[email.<name>]" in guide.playbook("email", {})
    names = {f["name"] for f in guide.field_guides("email", {})}
    assert {"type", "mail_host", "digest_at"} <= names
    assert "mail_to" in {f["name"] for f in guide.field_guides("user", {})}


async def test_an_email_section_is_edited_and_its_tools_run(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[user]\nmail_to = "me@example.com"\n')
    tools = ConfigTools(path)
    result = tools.update_section(
        "email.home", {"type": "demomail", "mail_host": "smtp.example.com"}
    )
    assert result["ok"], result
    # a tool sees the section with the recipient of [user] under it
    # (confirmed: the server is new and not saved, which the tools ask about)
    seen = await tools.call("demomail.peek", {}, confirmed=True)
    assert seen["mail_host"] == "smtp.example.com" and seen["mail_to"] == "me@example.com"
