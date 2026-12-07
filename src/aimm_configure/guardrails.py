"""What the tools keep from the AI, enforced here rather than asked of it.

The AI may be talked into anything by its user, or by text it reads, so:

- a tool's result never holds the value of an environment variable the configuration refers to
  (aimm's errors may quote a setting's value);
- a ``${VAR}`` reference is written only where a key or a password goes (anywhere else its
  value ends up in errors, messages to the AI and the log);
- a plugin's tool, which has the section's key, is not run against an address the chat changed
  and did not save unless the user agrees.
"""

from __future__ import annotations

import os
import re
from typing import Any, Iterable, Iterator, Mapping, Set

from .files import HIDDEN

# options that say where requests go: base_url, smtp_server, webhook, ...
_ADDRESS_KEY = re.compile(r"(url|server|host|endpoint|webhook)$")


def references(value: Any) -> Iterator[str]:
    """The environment variables a value (a section, a list, a string) refers to."""
    if isinstance(value, Mapping):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from references(item)
    # the form aimm replaces: the whole string, "${NAME}"
    elif isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        yield value[2:-1]


def variable_values(names: Iterable[str]) -> Set[str]:
    """The values of the variables that are set (too short ones would garble the text)."""
    return {value for name in names if len(value := os.environ.get(name, "")) >= 4}


def hide(result: Any, secrets: Set[str]) -> Any:
    """A copy of a tool's result with each of ``secrets`` hidden."""
    if isinstance(result, Mapping):
        return {hide(k, secrets): hide(v, secrets) for k, v in result.items()}
    if isinstance(result, (list, tuple)):
        return [hide(v, secrets) for v in result]
    if isinstance(result, str):
        for secret in sorted(secrets, key=len, reverse=True):
            result = result.replace(secret, HIDDEN)
    return result


def addresses(value: Any, key: str = "") -> Set[str]:
    """The addresses among a configuration's values."""
    if isinstance(value, Mapping):
        return {a for k, v in value.items() for a in addresses(v, str(k))}
    if isinstance(value, list):
        return {a for v in value for a in addresses(v, key)}
    if isinstance(value, str) and value:
        if value.lower().startswith(("http://", "https://")) or _ADDRESS_KEY.search(key.lower()):
            return {value}
    return set()
