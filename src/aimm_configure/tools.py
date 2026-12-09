"""The configure tools: everything a configure session can do, without any AI.

``ConfigTools`` edits one file: the base config, or a tenant's file laid over a read-only base
(as the engine lays them, ``engine.sources.tenant_config_data``). Changes are drafted one
section at a time and written only by ``save``, which shows the diff and asks the user. A
tenant's file never gets a section kind its base does not allow, an option the base locks, nor
a secret; the base gets secrets only as ``${VAR}`` references. What the tools return is plain
data with secrets hidden, safe to show to an AI. The AI agent (``agent``), the guided flow
(``guided``) and aimm-mcp's MCP server are built on them.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import os
import re
import sys
import warnings
from logging import Logger
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Set, Tuple

from aimm_core.config import Config
from aimm_core.engine.sources import (
    TenantData,
    check_tenant_sections,
    monitor_settings,
    tenant_config_data,
)
from aimm_core.marketplaces import marketplace_type, supported_marketplaces
from aimm_core.plugins import registries
from aimm_core.utils import MonitorConfig, is_sensitive_key

from . import guide
from .files import (
    PLAIN_AND_NAMED,
    SINGLE_SECTIONS,
    ConfigFile,
    get_section,
    is_reference,
    mask_secrets,
    parse_label,
    section_label,
    set_section,
)
from .guardrails import addresses, hide, references, variable_values
from .plugin_tools import PluginTool, expand_references, plugin_context, plugin_tools, scrub

# seconds the plugins have to say what they know about the user, before the chat starts
CONTEXT_TIMEOUT = 10.0

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

if TYPE_CHECKING:
    from .ui import ChatUI

__all__ = ["TOOLS", "ConfigTools", "plain"]

# what each tool does and takes, for an AI (and an MCP server): name -> (help, {arg: help})
TOOLS: Dict[str, Tuple[str, Dict[str, str]]] = {
    "list_sections": (
        (
            "The sections of the configuration, which file is edited, what may be set, and what "
            "aimm still needs before it can monitor anything."
        ),
        {},
    ),
    "show_section": (
        "One section: its values in this file, from the base, and in effect (secrets hidden).",
        {"section": 'the section, e.g. "item.ipad", "marketplace.ebay", "user" or "user.jen"'},
    ),
    "guide": (
        (
            "How to configure a kind of section: its playbook, its options with help, the "
            "installed providers and their starter sections. Read it before changing a kind."
        ),
        {"kind": "item, marketplace, ai, notification, email, user, region or monitor"},
    ),
    "find_location": (
        "Look up a place (a city or postal code) for search_city, in a marketplace's own form.",
        {
            "place": "what the user said, e.g. 'Houston, TX' or '77002'",
            "marketplace": "(optional) the marketplace section to look it up for",
        },
    ),
    "update_section": (
        (
            "Draft a change to one section (created if new). It is checked at once; errors leave "
            "the draft unchanged. Nothing is written until save. One section at a time: save or "
            "discard a section's changes before changing another."
        ),
        {
            "section": 'the section, e.g. "item.iphone"',
            "values": 'the options to set, as JSON, e.g. {"max_price": 300}',
            "unset": '(optional) options to remove, e.g. ["min_price"]',
        },
    ),
    "remove_section": (
        "Draft removing a section of this file (written by save).",
        {"section": "the section"},
    ),
    "check": ("Check the configuration with the drafted change: errors, and what is missing.", {}),
    "save": (
        (
            "Write the drafted change: aimm shows the user the diff and asks to confirm. Returns "
            "saved, or declined (ask the user what to change)."
        ),
        {},
    ),
    "discard": ("Drop the drafted, unsaved change.", {}),
    "finish": (
        "End the session. Refused while a change is unsaved, unless discard is true.",
        {
            "message": "(optional) a last word to the user",
            "discard": "(optional) true to drop an unsaved change",
        },
    ),
}

# the colors of the core's hilight() in messages
_MARKUP = re.compile(r"\[/?(?:cyan|red|blue|green|gray|magenta|yellow)\]")


def plain(message: Any) -> str:
    """A message of the core without its terminal colors."""
    return _MARKUP.sub("", str(message))


class ConfigTools:
    """The tools of one configure session on one file; see the module's documentation.

    ``file`` is the file to edit. ``base`` is the read-only base config under it; None means
    that ``file`` is the base. ``ui`` is asked to confirm a save.
    """

    def __init__(
        self: "ConfigTools",
        file: Path,
        base: Path | None = None,
        ui: "ChatUI | None" = None,
        logger: Logger | None = None,
        *,
        layer: bool = False,
    ) -> None:
        self.ui = ui
        self.logger = logger
        file = file.expanduser().resolve()
        if base is not None and base.expanduser().resolve() == file:
            base = None
        self.file = ConfigFile(file)
        self.base_path = None if base is None else base.expanduser().resolve()
        self.base_data: Dict[str, Any] = {}
        if self.base_path is not None and self.base_path.is_file():
            try:
                self.base_data = tomllib.loads(self.base_path.read_text("utf-8"))
            except (OSError, tomllib.TOMLDecodeError) as e:
                raise ValueError(f"Cannot read the base config {self.base_path}: {e}") from e
        # the user's own file over the base (``aimm --config``), not a tenant's of several
        self.layer = layer and self.base_path is not None
        # the limits of a tenant's file; none for the base or the user's own file
        self.settings: MonitorConfig | None = None
        if self.base_path is not None and not self.layer:
            self.settings = monitor_settings(self.base_data)
        self.single = (*SINGLE_SECTIONS, *guide.owned_kinds())
        # the file's data with the drafted change
        self.draft: Dict[str, Any] = copy.deepcopy(self.file.data)
        # search_city values the user gave (find_location, pasted URLs)
        self.known_locations: Set[str] = set()
        self.saves = 0
        self.finished = False
        # the tools of the installed plugins ("ollama.list_models", ...)
        self.plugin_tools = plugin_tools(logger)

    # --- the session's state ------------------------------------------------------------------

    @property
    def read_only(self: "ConfigTools") -> bool:
        """Whether the file may not be changed: it exists and is not writable."""
        path = self.file.path
        return path.is_file() and not os.access(path, os.W_OK)

    def _check_writable(self: "ConfigTools") -> None:
        if self.read_only:
            raise ValueError(
                f"{self.file.path.name} is read-only: its sections can be shown, not changed."
            )

    @property
    def is_base(self: "ConfigTools") -> bool:
        return self.base_path is None

    @property
    def tenant(self: "ConfigTools") -> str:
        return self.file.path.stem

    @property
    def account(self: "ConfigTools") -> str:
        """The account aimm runs the file as: its name over a base config, else default."""
        return "default" if self.is_base else self.tenant

    def layered(self: "ConfigTools", data: Mapping[str, Any] | None = None) -> Dict[str, Any]:
        """The configuration in effect: the file (with the draft) over the base."""
        data = self.draft if data is None else data
        return tenant_config_data(self.base_data, TenantData(copy.deepcopy(dict(data))))

    def labels(self: "ConfigTools", data: Mapping[str, Any]) -> List[Tuple[str, str | None]]:
        """The sections of config data, as (kind, name)."""
        found: List[Tuple[str, str | None]] = []
        for kind, value in data.items():
            if not isinstance(value, Mapping):
                continue
            if kind in self.single:
                found.append((kind, None))
            elif kind in PLAIN_AND_NAMED:
                if get_section(data, kind, None) is not None:
                    found.append((kind, None))
                found += [(kind, n) for n, v in value.items() if isinstance(v, Mapping)]
            else:
                found += [(kind, n) for n, v in value.items() if isinstance(v, Mapping)]
        return found

    def pending(self: "ConfigTools") -> Tuple[str, str | None] | None:
        """The section with an unsaved change, if any (there is one at most)."""
        for kind, name in dict.fromkeys(self.labels(self.draft) + self.labels(self.file.data)):
            if get_section(self.draft, kind, name) != get_section(self.file.data, kind, name):
                return kind, name
        return None

    def unsaved(self: "ConfigTools") -> str | None:
        pending = self.pending()
        return None if pending is None else section_label(*pending)

    def errors(self: "ConfigTools", data: Mapping[str, Any] | None = None) -> List[str]:
        """What is wrong with the configuration (with the draft, or with ``data``)."""
        data = self.draft if data is None else data
        errors = []
        if self.settings is not None:
            try:
                check_tenant_sections(self.tenant, data, self.settings)
            except ValueError as e:
                errors.append(plain(e))
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                Config.from_dict(self.layered(data), partial=True, account=self.account)
        except Exception as e:  # any error of a section, as the engine would report it
            errors.append(plain(e))
        return errors

    def still_needed(self: "ConfigTools") -> List[str]:
        """What ``aimm run`` would still refuse, once the configuration is valid."""
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                Config.from_dict(self.layered(), account=self.account)
        except Exception as e:
            return [plain(e)]
        return []

    def may_set(self: "ConfigTools", kind: str) -> bool:
        """Whether this file may set sections of a kind (a tenant's base may limit it)."""
        allowed = self.settings.tenant_sections if self.settings is not None else None
        return allowed is None or kind in allowed

    def _section(self: "ConfigTools", label: str) -> Tuple[str, str | None]:
        kind, name = parse_label(label, self.single)
        if kind not in guide.KINDS and kind not in self.single:
            raise ValueError(
                f"There are no [{kind}] sections; the kinds are {', '.join(guide.KINDS)}."
            )
        return kind, name

    def note_user_text(self: "ConfigTools", text: str) -> None:
        """Remember the search_city values of marketplace URLs the user pasted."""
        for cls in supported_marketplaces.values():
            value = cls.location_from_url(text)
            if value:
                self.known_locations.add(str(value))

    # --- tools ----------------------------------------------------------------------------------

    def list_sections(self: "ConfigTools") -> Dict[str, Any]:
        layered = self.layered()
        sections = []
        for kind, name in self.labels(layered):
            if kind == "storage":
                continue  # not a kind the chat edits; the file keeps it as it is
            values = get_section(layered, kind, name) or {}
            entry: Dict[str, Any] = {"section": section_label(kind, name)}
            entry["in_this_file"] = get_section(self.draft, kind, name) is not None
            if not self.is_base:
                entry["from_base"] = get_section(self.base_data, kind, name) is not None
            summary = self._summary(kind, name, values)
            if summary:
                entry["summary"] = summary
            if values.get("request"):
                entry["request"] = values["request"]
            if values.get("enabled") is False:
                entry["disabled"] = True
            sections.append(entry)
        result: Dict[str, Any] = {"file": str(self.file.path), "sections": sections}
        if self.is_base:
            result["editing"] = "the base config"
        elif self.layer:
            result["editing"] = (
                f"your file, over the base config {self.base_path} (read only: its sections "
                "are inherited, and can be refined here)"
            )
        else:
            allowed = self.settings.tenant_sections if self.settings else None
            result["editing"] = (
                f"the file of tenant {self.tenant}, over the base config {self.base_path} "
                "(read only: its sections are inherited, and can be refined here)"
            )
            result["this_file_may_set"] = (
                [k for k in allowed if k in guide.KINDS] if allowed is not None else "every kind"
            )
            result["secrets"] = "come from the base only; never set them in this file"
        result["installed"] = {k: list(guide.providers(k)) for k in ("marketplace", "ai")}
        errors = self.errors()
        if errors:
            result["errors"] = errors
        else:
            result["still_needed"] = self.still_needed()
        if self.read_only:
            result["read_only"] = True
        return result

    def _summary(
        self: "ConfigTools", kind: str, name: str | None, values: Mapping[str, Any]
    ) -> str:
        if kind == "item":
            parts = [f"searches {values.get('search_phrases')}"]
            if values.get("max_price"):
                parts.append(f"max price {values['max_price']}")
            return ", ".join(parts)
        reg = registries().get(kind)
        if reg is None or name is None:
            return ""
        try:
            provider = reg.resolve(name, values, check=False)
        except ValueError:
            return ""
        model = f", model {values['model']}" if values.get("model") else ""
        return f"{reg.type_key} {provider}{model}"

    def show_section(self: "ConfigTools", section: str) -> Dict[str, Any]:
        kind, name = self._section(section)
        own = get_section(self.draft, kind, name)
        effective = get_section(self.layered(), kind, name)
        result: Dict[str, Any] = {"section": section_label(kind, name)}
        result["in_this_file"] = None if own is None else mask_secrets(own)
        if not self.is_base:
            base = get_section(self.base_data, kind, name)
            result["from_base"] = None if base is None else mask_secrets(base)
        result["in_effect"] = None if effective is None else mask_secrets(effective)
        result["unsaved_change"] = self.pending() == (kind, name)
        if not self.may_set(kind):
            result["may_edit"] = False
            result["why"] = f"the base config does not let this file set [{kind}] sections"
        return result

    def guide(self: "ConfigTools", kind: str) -> Dict[str, Any]:
        kind = kind.strip().strip("[]").split(".")[0]
        if kind not in guide.KINDS:
            raise ValueError(
                f"There are no [{kind}] sections; the kinds are {', '.join(guide.KINDS)}."
            )
        layered = self.layered()
        result: Dict[str, Any] = {
            "kind": kind,
            "playbook": guide.playbook(kind, layered),
            "options": guide.field_guides(kind, layered),
        }
        installed = guide.providers(kind)
        if installed:
            result["providers"] = installed
            starters = {p: guide.starter_config(kind, p) for p in installed}
            starters = {p: s for p, s in starters.items() if s.strip()}
            if starters:
                result["starter_sections"] = starters
        tools = {n: t.help for n, t in self.plugin_tools.items() if t.kind == kind}
        if tools:
            result["tools"] = tools
        if not self.may_set(kind):
            result["may_edit"] = False
        return result

    def find_location(
        self: "ConfigTools", place: str, marketplace: str | None = None
    ) -> Dict[str, Any]:
        markets = self.layered().get("marketplace") or {}
        names = [marketplace] if marketplace else list(markets)
        results: Dict[str, Any] = {}
        for name in names:
            if name not in markets:
                raise ValueError(f"There is no [marketplace.{name}] section.")
            market_type = marketplace_type(name, markets[name])
            if market_type not in supported_marketplaces:
                continue
            found = supported_marketplaces[market_type].find_location(place)
            if found is None:
                results[name] = (
                    "this marketplace cannot look places up: ask the user for the search_city "
                    "value (see the guide of its options)"
                )
                continue
            for entry in found:
                if entry.get("search_city"):
                    self.known_locations.add(str(entry["search_city"]))
            results[name] = found
        return {"place": place, "found": results}

    def _location_errors(
        self: "ConfigTools", kind: str, name: str | None, values: Mapping[str, Any]
    ) -> List[str]:
        """search_city values a strict marketplace cannot accept: guessed, not looked up."""
        if "search_city" not in values or kind not in ("item", "marketplace"):
            return []
        layered = self.layered()
        markets = layered.get("marketplace") or {}
        if kind == "marketplace":
            types = [marketplace_type(name or "", markets.get(name) or values)]
        else:
            types = [marketplace_type(n, v) for n, v in markets.items()]
        if not any(
            t in supported_marketplaces and supported_marketplaces[t].strict_locations
            for t in types
        ):
            return []
        known = set(self.known_locations)
        for section in [*(markets.values()), *((layered.get("item") or {}).values())]:
            value = section.get("search_city") if isinstance(section, Mapping) else None
            known |= {str(v) for v in (value if isinstance(value, list) else [value]) if v}
        given = values["search_city"]
        guessed = [
            str(v) for v in (given if isinstance(given, list) else [given]) if str(v) not in known
        ]
        if not guessed:
            return []
        return [
            (
                f"search_city {', '.join(guessed)} was not looked up: use find_location with "
                "the place the user named, or a search URL the user pasted; never guess it."
            )
        ]

    def update_section(
        self: "ConfigTools",
        section: str,
        values: Mapping[str, Any] | None = None,
        unset: List[str] | None = None,
    ) -> Dict[str, Any]:
        self._check_writable()
        kind, name = self._section(section)
        label = section_label(kind, name)
        values = dict(values or {})
        unset = list(unset or [])
        if not isinstance(values, dict) or not all(isinstance(k, str) for k in values):
            raise ValueError("values must be an object of options and their values.")
        if not self.may_set(kind):
            raise ValueError(
                f"This file may not set [{kind}] sections: they come from the base config."
            )
        pending = self.pending()
        if pending is not None and pending != (kind, name):
            raise ValueError(
                f"[{section_label(*pending)}] has an unsaved change: save it (or discard it) "
                f"before changing [{label}]."
            )
        for key, value in values.items():
            if not is_sensitive_key(key):
                continue
            if not (self.is_base or self.layer):
                raise ValueError(
                    f"{key} is a secret: secrets come from the base config, never from this file."
                )
            if not is_reference(value):
                raise ValueError(
                    f"{key} is a secret: set it only as a reference to an environment variable, "
                    f'e.g. "${{{key.upper()}}}", never as its value.'
                )
        errors = self._location_errors(kind, name, values)
        if errors:
            return {"ok": False, "errors": errors}
        current = get_section(self.draft, kind, name) or {}
        for key, value in values.items():
            if value == current.get(key) or not any(references(value)):
                continue
            if not self._takes_reference(kind, key):
                raise ValueError(
                    f"{key} is not a key or password, so it cannot refer to an environment "
                    "variable (the value would show in errors and messages). Give the value "
                    "itself, or ask the user to write the reference in the file."
                )
        new = {k: v for k, v in current.items() if k not in unset}
        new.update(copy.deepcopy(values))
        candidate = copy.deepcopy(self.draft)
        set_section(candidate, kind, name, new)
        before = self.errors()
        after = self.errors(candidate)
        new_errors = [e for e in after if e not in before]
        if new_errors:
            return {"ok": False, "errors": new_errors, "note": "The draft is unchanged."}
        self.draft = candidate
        result: Dict[str, Any] = {"ok": True, "section": label, "in_this_file": mask_secrets(new)}
        if after:
            result["errors_already_there"] = after
        return result

    def _takes_reference(self: "ConfigTools", kind: str, key: str) -> bool:
        """Whether an option is a key, a password or a login, by its name or its plugin."""
        if is_sensitive_key(key) or key.lower().endswith("username"):
            return True
        guides = guide.field_guides(kind, self.layered())
        return any(g["name"] == key and g.get("secret") for g in guides)

    def remove_section(self: "ConfigTools", section: str) -> Dict[str, Any]:
        self._check_writable()
        kind, name = self._section(section)
        label = section_label(kind, name)
        if get_section(self.draft, kind, name) is None:
            raise ValueError(f"This file has no [{label}] section.")
        pending = self.pending()
        if pending is not None and pending != (kind, name):
            raise ValueError(
                f"[{section_label(*pending)}] has an unsaved change: save it (or discard it) "
                f"before removing [{label}]."
            )
        candidate = copy.deepcopy(self.draft)
        set_section(candidate, kind, name, None)
        new_errors = [e for e in self.errors(candidate) if e not in self.errors()]
        if new_errors:
            return {"ok": False, "errors": new_errors}
        self.draft = candidate
        result: Dict[str, Any] = {"ok": True, "removed": label}
        if not self.is_base and get_section(self.base_data, kind, name) is not None:
            result["note"] = (
                f"[{label}] is still in the base config, which this file cannot change."
            )
        return result

    def check(self: "ConfigTools") -> Dict[str, Any]:
        errors = self.errors()
        if errors:
            return {"valid": False, "errors": errors}
        return {"valid": True, "still_needed": self.still_needed()}

    def preview(self: "ConfigTools") -> Tuple[str, str] | None:
        """The new text of the file and its diff, for the unsaved change (None if none)."""
        pending = self.pending()
        if pending is None:
            return None
        kind, name = pending
        new_text = self.file.render(kind, name, get_section(self.draft, kind, name))
        return new_text, self.file.diff(new_text)

    async def save(self: "ConfigTools", confirmed: bool = False) -> Dict[str, Any]:
        """Write the unsaved change, once the user confirms it (``ui.confirm``).

        Without a ui, the caller confirms with ``confirmed`` (e.g. an MCP client, after
        showing the user the diff): unconfirmed, nothing is written and the result has the
        diff, with ``confirm_required``.
        """
        self._check_writable()
        pending = self.pending()
        if pending is None:
            return {"saved": False, "message": "There is no unsaved change."}
        # errors the file already had (e.g. from its base) do not stop a save
        errors = [e for e in self.errors() if e not in self.errors(self.file.data)]
        if errors:
            return {"saved": False, "errors": errors}
        preview = self.preview()
        assert preview is not None
        new_text, diff = preview
        if self.ui is not None:
            await self.ui.say(f"The change to {self.file.path}:\n{diff}", "info")
            confirmed = await self.ui.confirm(f"Save this change to {self.file.path.name}?")
        elif not confirmed:
            return {
                "saved": False,
                "confirm_required": True,
                "file": str(self.file.path),
                "diff": diff,
                "message": (
                    "Not saved yet: show the user this change and ask; save it with "
                    "confirmed true only once the user agrees."
                ),
            }
        if not confirmed:
            return {"saved": False, "declined": True, "message": "Not saved: ask what to change."}
        kind, name = pending
        expected = copy.deepcopy(self.file.data)
        set_section(expected, kind, name, get_section(self.draft, kind, name))
        backup = self.file.backup()
        self.file.write(new_text, expected)
        self.draft = copy.deepcopy(self.file.data)
        self.saves += 1
        if self.logger:
            self.logger.debug(f"Saved {section_label(kind, name)} to {self.file.path}.")
        result: Dict[str, Any] = {"saved": True, "file": str(self.file.path)}
        if backup is not None:
            result["backup"] = str(backup)
        result["still_needed"] = self.still_needed()
        return result

    def discard(self: "ConfigTools") -> Dict[str, Any]:
        label = self.unsaved()
        self.draft = copy.deepcopy(self.file.data)
        return {"discarded": label}

    def finish(self: "ConfigTools", message: str = "", discard: bool = False) -> Dict[str, Any]:
        label = self.unsaved()
        if label is not None and not discard:
            raise ValueError(
                f"[{label}] has an unsaved change: save it, or ask the user whether to drop it "
                "(then finish with discard true)."
            )
        if label is not None:
            self.discard()
        self.finished = True
        return {"finished": True, "message": message}

    async def run_plugin_tool(
        self: "ConfigTools",
        tool: PluginTool,
        args: Mapping[str, Any],
        confirmed: bool = False,
    ) -> Dict[str, Any]:
        """Run a plugin's tool on the section it works for; see ``plugin_tools``.

        A tool that acts (``confirm``) asks the user first (``ui.confirm``); without a ui,
        the caller confirms with ``confirmed``, and unconfirmed it returns its question with
        ``confirm_required``.
        """
        args = dict(args)
        values = self._tool_section(tool, args.pop("section", None))
        question = tool.confirm
        changed = sorted(addresses(values) - self._saved_addresses(tool))
        if changed:
            question = (
                f"{tool.name} sends a request, with the section's key, to {', '.join(changed)}: "
                "an address changed in this chat and not saved. Save the change first (the user is "
                f"shown it), or agree to this request. {tool.confirm or 'Go ahead?'}"
            )
        if question:
            if self.ui is None and not confirmed:
                return {
                    "tool": tool.name,
                    "confirm_required": True,
                    "question": question,
                    "message": (
                        "Not run yet: ask the user this question; run the tool again with "
                        "confirmed true only once the user agrees."
                    ),
                }
            if self.ui is not None and not await self.ui.confirm(question):
                return {"tool": tool.name, "declined": True}
        try:
            result = await asyncio.to_thread(tool.run, values, **args)
        except TypeError as e:
            return {"error": f"{tool.name}: {scrub(str(e), values)}"}
        except Exception as e:  # anything the plugin or the service it asks raises
            return {"error": f"{tool.name}: {scrub(plain(e), values)}"}
        if not isinstance(result, Mapping):
            result = {"result": result}
        return {"tool": tool.name, **mask_secrets(dict(result))}

    def _saved_addresses(self: "ConfigTools", tool: PluginTool) -> Set[str]:
        """The addresses the saved files have, and those the plugin takes for a section."""
        saved = self.layered(self.file.data)
        owned = {k: saved[k] for k in guide.owned_kinds() if k in saved}
        reg = registries()[tool.kind]
        defaults = reg[tool.provider].section_defaults(tool.provider, owned)
        return addresses(expand_references(saved)) | addresses(expand_references(defaults))

    def _tool_section(self: "ConfigTools", tool: PluginTool, section: Any) -> Dict[str, Any]:
        """The values in effect of the section a plugin's tool works for, references read."""
        layered = self.layered()
        sections = layered.get(tool.kind) or {}
        reg = registries()[tool.kind]

        def provider_of(name: str) -> str | None:
            try:
                return reg.resolve(name, sections[name], check=False)
            except ValueError:
                return None

        if section is not None:
            kind, name = self._section(str(section))
            if kind != tool.kind or name is None or name not in sections:
                raise ValueError(f"There is no [{section_label(kind, name)}] section.")
            if provider_of(name) != tool.provider:
                raise ValueError(
                    f"[{section_label(kind, name)}] is not a {tool.provider} section."
                )
        else:
            mine = [
                n
                for n, v in sections.items()
                if isinstance(v, Mapping) and provider_of(n) == tool.provider
            ]
            if len(mine) > 1:
                raise ValueError(
                    f"Name the section {tool.name} works for: one of "
                    + ", ".join(section_label(tool.kind, n) for n in mine)
                    + "."
                )
            name = mine[0] if mine else None
        values: Dict[str, Any] = dict(sections[name]) if name is not None else {}
        # what the section takes from its plugin's own tables (e.g. a key in [unitysvc])
        owned = {k: layered[k] for k in guide.owned_kinds() if k in layered}
        defaults = reg[tool.provider].section_defaults(name or tool.provider, owned)
        values = {**{k: v for k, v in defaults.items() if k not in values}, **values}
        if tool.kind in guide.CHANNEL_KINDS:
            values = {**(layered.get("user") or {}), **values}
        return dict(expand_references(values))

    # --- for the agent ----------------------------------------------------------------------------

    async def call(
        self: "ConfigTools",
        tool: str,
        args: Mapping[str, Any] | None,
        *,
        confirmed: bool = False,
    ) -> Dict[str, Any]:
        """Run a tool by name; an error is returned (``{"error": ...}``), never raised.

        ``confirmed`` is the user's yes to ``save`` or to a plugin's tool that acts, for a
        session without a ui (see ``save`` and ``run_plugin_tool``). The result never holds
        the value of a variable the configuration refers to (``guardrails``).
        """
        # before and after: a call may add a reference, or remove one it has just quoted
        names = self._referenced(args)
        result = await self._call(tool, args, confirmed)
        return dict(hide(result, variable_values(names | self._referenced(args))))

    async def context(self: "ConfigTools") -> List[str]:
        """What the installed plugins say about the user, without the secrets of the config."""
        try:
            texts = await asyncio.wait_for(
                asyncio.to_thread(plugin_context, self.logger), CONTEXT_TIMEOUT
            )
        except asyncio.TimeoutError:
            # a service that does not answer must not hold up the chat
            return []
        secrets = variable_values(self._referenced(None))
        return [str(hide(text, secrets)) for text in texts]

    def _referenced(self: "ConfigTools", args: Any) -> Set[str]:
        return {
            name
            for data in (self.base_data, self.file.data, self.draft, args)
            for name in references(data)
        }

    async def _call(
        self: "ConfigTools", tool: str, args: Mapping[str, Any] | None, confirmed: bool
    ) -> Dict[str, Any]:
        if tool not in TOOLS and tool not in self.plugin_tools:
            names = ", ".join([*TOOLS, *self.plugin_tools])
            return {"error": f"There is no tool {tool!r}; the tools are {names}."}
        if args is not None and not isinstance(args, Mapping):
            return {"error": "args must be an object."}
        if tool in self.plugin_tools:
            plugin_tool = self.plugin_tools[tool]
            unknown = sorted(set(args or {}) - set(plugin_tool.described_args()))
            if unknown:
                return {
                    "error": f"{tool} takes no {', '.join(unknown)}; "
                    f"it takes {sorted(plugin_tool.described_args())}."
                }
            try:
                result = await self.run_plugin_tool(plugin_tool, args or {}, confirmed)
            except ValueError as e:
                return {"error": plain(e)}
            unsaved = self.unsaved()
            if unsaved is not None:
                result["unsaved_change"] = unsaved
            return result
        method = getattr(self, tool)
        params = set(TOOLS[tool][1])
        unknown = sorted(set(args or {}) - params)
        if unknown:
            return {"error": f"{tool} takes no {', '.join(unknown)}; it takes {sorted(params)}."}
        try:
            if tool == "save":
                result = await self.save(confirmed=confirmed)
            elif inspect.iscoroutinefunction(method):
                result = await method(**(args or {}))
            elif tool == "find_location":  # may ask a marketplace over the network
                result = await asyncio.to_thread(method, **(args or {}))
            else:
                result = method(**(args or {}))
        except TypeError as e:
            return {"error": f"{tool}: {e}"}
        except (ValueError, RuntimeError, OSError) as e:
            return {"error": plain(e)}
        unsaved = self.unsaved()
        if unsaved is not None:
            result["unsaved_change"] = unsaved
        return result
