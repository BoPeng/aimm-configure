"""The config file being edited: read it, change one section, show the diff, back up, write.

The file is changed with tomlkit, so that its comments, the order of its sections and the
order of their options are kept. A new file is written readable by its owner only, since a
base config may hold passwords.
"""

from __future__ import annotations

import copy
import difflib
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Tuple

import tomlkit
from aimm_core.utils import is_sensitive_key

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

__all__ = [
    "SINGLE_SECTIONS",
    "ConfigFile",
    "is_reference",
    "mask_secrets",
    "parse_label",
    "section_label",
]

# kinds of sections that are one table ([monitor]) rather than named ones ([item.<name>])
SINGLE_SECTIONS = ("monitor",)
# a kind that is both: a plain [user], and [user.<name>] sections under it
PLAIN_AND_NAMED = ("user",)
# what a secret looks like to the AI and in diffs
HIDDEN = "<secret, hidden>"
# a "key = value" line of a TOML file
_KEY_LINE = re.compile(r"""^(\s*["']?)([A-Za-z0-9_-]+)(["']?\s*=\s*)(.*)$""")


def is_reference(value: Any) -> bool:
    """Whether a value is a whole ``${VAR}`` reference to an environment variable."""
    return (
        isinstance(value, str) and re.fullmatch(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}", value) is not None
    )


def mask_secrets(value: Any, key: str = "") -> Any:
    """A copy of a value with every secret (but ``${VAR}`` references) hidden."""
    if isinstance(value, Mapping):
        return {k: mask_secrets(v, k) for k, v in value.items()}
    if key and is_sensitive_key(key) and not is_reference(value) and value not in (None, ""):
        return HIDDEN
    if isinstance(value, list):
        return [mask_secrets(v) for v in value]
    return value


def section_label(kind: str, name: str | None) -> str:
    """How a section is named to the user and the AI: ``item.ipad``, or ``user``."""
    return kind if name is None else f"{kind}.{name}"


def parse_label(label: str, single: Iterable[str] = SINGLE_SECTIONS) -> Tuple[str, str | None]:
    """The kind and name of a section label: "item.ipad" -> ("item", "ipad").

    Brackets are allowed ("[item.ipad]"). Raises ValueError for a label without a name where
    the kind has named sections, or with one where it has not.
    """
    text = label.strip().strip("[]").strip()
    kind, dot, name = text.partition(".")
    kind, name = kind.strip(), name.strip().strip('"').strip("'")
    if not kind:
        raise ValueError("Name a section, e.g. item.ipad or user.")
    if kind in PLAIN_AND_NAMED and not name:
        return kind, None
    if kind in single:
        if dot:
            raise ValueError(f"[{kind}] is one section: write {kind}, not {text}.")
        return kind, None
    if not name:
        raise ValueError(f"Name the section: {kind}.<name>, e.g. {kind}.main.")
    return kind, name


def get_section(data: Mapping[str, Any], kind: str, name: str | None) -> Dict[str, Any] | None:
    """A section of config data, or None if it has none."""
    value = data.get(kind)
    if name is not None:
        value = value.get(name) if isinstance(value, Mapping) else None
    elif kind in PLAIN_AND_NAMED and isinstance(value, Mapping):
        # the plain section's own options, not the named ones under it
        plain = {k: v for k, v in value.items() if not isinstance(v, Mapping)}
        value = plain if plain or not value else None
    return copy.deepcopy(dict(value)) if isinstance(value, Mapping) else None


def set_section(
    data: Dict[str, Any], kind: str, name: str | None, values: Dict[str, Any] | None
) -> None:
    """Set (or, with None, remove) a section of config data in place."""
    if name is None and kind in PLAIN_AND_NAMED:
        old = data.get(kind) or {}
        named = {k: v for k, v in old.items() if isinstance(v, Mapping)}
        if values is None and not named:
            data.pop(kind, None)
        else:
            data[kind] = {**copy.deepcopy(values or {}), **named}
        return
    if name is None:
        if values is None:
            data.pop(kind, None)
        else:
            data[kind] = copy.deepcopy(values)
        return
    tables = data.setdefault(kind, {})
    if values is None:
        tables.pop(name, None)
        if not tables:
            data.pop(kind)
    else:
        tables[name] = copy.deepcopy(values)


def mask_diff_lines(lines: Iterable[str]) -> List[str]:
    """Diff lines with the values of secrets hidden (but ``${VAR}`` references)."""
    masked = []
    for line in lines:
        sign, body = (line[:1], line[1:]) if line[:1] in "+- " else ("", line)
        matched = _KEY_LINE.match(body)
        if matched and is_sensitive_key(matched.group(2)):
            value = matched.group(4).strip()
            if not is_reference(value.strip("\"'")):
                body = f'{matched.group(1)}{matched.group(2)}{matched.group(3)}"{HIDDEN}"'
        masked.append(sign + body)
    return masked


class ConfigFile:
    """A TOML config file: its text and data as on disk, and how to change one section."""

    def __init__(self: "ConfigFile", path: Path) -> None:
        self.path = path
        self.text = ""
        self.data: Dict[str, Any] = {}
        self.reload()

    @property
    def exists(self: "ConfigFile") -> bool:
        return self.path.is_file()

    def reload(self: "ConfigFile") -> None:
        """Read the file again. Raises ValueError if it cannot be read or parsed."""
        if not self.path.is_file():
            self.text, self.data = "", {}
            return
        try:
            text = self.path.read_text("utf-8")
            data = tomllib.loads(text)
        except (OSError, tomllib.TOMLDecodeError) as e:
            raise ValueError(f"Cannot read {self.path}: {e}") from e
        self.text, self.data = text, data

    def render(
        self: "ConfigFile", kind: str, name: str | None, values: Dict[str, Any] | None
    ) -> str:
        """The text of the file with one section set to ``values`` (None: removed).

        Options that stay the same keep their place and comments; new ones are added at the
        end of the section, and a new section at the end of its kind (or of the file).
        """
        doc = tomlkit.parse(self.text) if self.text.strip() else tomlkit.document()
        if name is None:
            parent: Any = doc
            key = kind
        else:
            if kind not in doc:
                if values is None:
                    return tomlkit.dumps(doc)
                doc.add(kind, tomlkit.table(is_super_table=True))
            parent = doc[kind]
            key = name
        if values is None and name is None and kind in PLAIN_AND_NAMED and key in parent:
            # the plain section's options go; the named sections under it stay
            table = parent[key]
            for option in [k for k in table if not isinstance(table[k], Mapping)]:
                del table[option]
            if not table:
                del parent[key]
            return tomlkit.dumps(doc)
        if values is None:
            if key in parent:
                del parent[key]
            if name is not None and kind in doc and not doc[kind]:
                del doc[kind]
            return tomlkit.dumps(doc)
        old: Any = parent.get(key)
        if not isinstance(old, MutableMapping):
            table = tomlkit.table()
            for option, value in values.items():
                table[option] = value
            parent[key] = table
            return tomlkit.dumps(doc)
        for option in [k for k in old if k not in values]:
            if name is None and kind in PLAIN_AND_NAMED and isinstance(old[option], Mapping):
                continue
            del old[option]
        for option, value in values.items():
            if option not in old or old[option] != value:
                old[option] = value
        return tomlkit.dumps(doc)

    def diff(self: "ConfigFile", new_text: str) -> str:
        """The change from the file to ``new_text``, as a unified diff with secrets hidden."""
        lines = difflib.unified_diff(
            self.text.splitlines(),
            new_text.splitlines(),
            fromfile=str(self.path) if self.exists else "/dev/null",
            tofile=str(self.path),
            lineterm="",
        )
        return "\n".join(mask_diff_lines(lines))

    def backup(self: "ConfigFile") -> Path | None:
        """Copy the file to ``backups/<name>.<time>`` beside it; None if there is no file."""
        if not self.exists:
            return None
        folder = self.path.parent / "backups"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        stem = f"{self.path.name}.{datetime.now():%Y%m%d-%H%M%S}"
        dest = folder / stem
        counter = 1
        while dest.exists():
            counter += 1
            dest = folder / f"{stem}-{counter}"
        shutil.copy2(self.path, dest)
        os.chmod(dest, 0o600)
        return dest

    def write(self: "ConfigFile", new_text: str, expected: Mapping[str, Any]) -> None:
        """Write ``new_text``, which must parse to ``expected``; then read the file again.

        Raises ValueError (and writes nothing) if the text does not say what was meant.
        """
        try:
            written = tomllib.loads(new_text)
        except tomllib.TOMLDecodeError as e:
            raise ValueError(f"The new text of {self.path} is not valid TOML: {e}") from e
        if written != expected:
            raise ValueError(
                f"The change could not be written to {self.path} as intended (its layout is "
                "unusual); edit the file by hand."
            )
        new = not self.exists
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(new_text, encoding="utf-8")
        if new:
            os.chmod(self.path, 0o600)
        self.reload()
