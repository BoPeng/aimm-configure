"""What the configure chat knows about each kind of section: its options, playbook, starters.

Everything comes from the installed core and plugins: options from the config dataclasses
(``option_names``), help from aimm-configure's own text and the providers' ``option_help``,
playbooks from aimm-configure's ``playbooks/<kind>.md`` and the providers' ``playbook``,
starter sections from the providers' ``starter_config``. The providers' tools are in
``plugin_tools``.
"""

from __future__ import annotations

import dataclasses
import typing
from importlib.resources import files
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from aimm_core.ai import supported_ai_backends
from aimm_core.channels import (
    channel_classes,
    channel_options,
    supported_channels,
    supported_emails,
)
from aimm_core.config import section_owners
from aimm_core.marketplaces import marketplace_type, supported_marketplaces
from aimm_core.marketplaces.base import option_names
from aimm_core.region import RegionConfig
from aimm_core.user import UserConfig, recipient_options
from aimm_core.utils import MonitorConfig, is_sensitive_key

__all__ = [
    "CORE_HELP",
    "KINDS",
    "FieldGuide",
    "agent_playbook",
    "field_guides",
    "owned_kinds",
    "playbook",
    "providers",
    "starter_config",
    "starter_sections",
]

# the kinds of sections the chat can edit, in the order a configuration lists them (where aimm
# keeps its data is not one: a section of another kind in a file is left as it is)
KINDS = ("ai", "marketplace", "notification", "email", "user", "region", "item", "monitor")


# the kinds of sections that send messages, and their providers
CHANNEL_KINDS: Dict[str, Any] = {"notification": supported_channels, "email": supported_emails}


@dataclasses.dataclass
class FieldGuide:
    """Guidance on one option, as a provider's ``option_help`` may give it."""

    name: str
    # how to work out the value
    determine: str = ""
    # accepted values, with examples
    format: str = ""
    # what happens when the option is unset
    default: str | None = None
    # whether the value is a secret: only ever a ${VAR} reference
    secret: bool = False


# aimm-configure's help on the core's options, by option name
CORE_HELP: Dict[str, str] = {
    "search_phrases": (
        "What the user would type in the marketplace's search box: a few short phrases for "
        'the same thing, e.g. ["iphone 13", "iphone 14"]. Required.'
    ),
    "description": (
        "What exactly the user wants, in plain words, for the AI that rates listings: model, "
        "condition, what to avoid. The most effective way to get good matches."
    ),
    "max_price": 'The most the user would pay: a number, or a number and currency ("300 USD").',
    "min_price": "The least the user would consider, as max_price.",
    "keywords": (
        "Hard filter: keep only listings whose title or description has one of these. Only "
        "product names every matching listing mentions; leave the rest to description."
    ),
    "antikeywords": (
        'Hard filter: drop listings that mention one of these, e.g. ["case only", "for parts"].'
    ),
    "title_keywords": "As keywords, for the title only.",
    "rating": (
        "How good a listing must be to notify: 4 good matches (the default), 5 great deals "
        "only, 3 also poor matches; a list gives one for each notification."
    ),
    "extra_prompt": (
        "Anything else about which listings are good, in the user's words; added to the "
        "AI's instructions."
    ),
    "prompt": "Replaces aimm's instructions for rating a listing; only if the user asks.",
    "rating_prompt": "Replaces aimm's rating scale; only if the user asks.",
    "marketplace": (
        "The marketplace sections the item is searched in (a name or a list); all of them "
        "if unset."
    ),
    "ai": "The [ai.*] sections that rate listings (a name or a list); all of them if unset.",
    "search_city": (
        "Where to search, in the marketplace's own form (a postal code, a city code); "
        "never guess one: use find_location, or a value the user gave."
    ),
    "radius": "How far around search_city to search, in the marketplace's unit.",
    "search_region": "[region.*] sections to search instead of search_city.",
    "search_interval": 'How often to search, e.g. "30m" or "2h".',
    "enabled": "false pauses the section; leave it unset otherwise.",
    "request": "What the user wants from this section, in their words; never used to search.",
    "notify": "The users told about the matches ([user.<name>] names); everyone if unset.",
    "notify_with": (
        "The sections the user receives, as email.<name> or notification.<name>; all of them "
        "if unset."
    ),
    "provider": "The AI plugin that serves this section; by default the one its name names.",
    "model": "The model to use; the provider's default if unset.",
    "type": "The plugin that serves this email or notification section.",
    "market_type": "The marketplace plugin that serves this section; by default its name's.",
    "tenant_sections": "The kinds of sections a tenant's file may set; all if unset.",
    "locked_keys": 'Options a tenant\'s file may not set, e.g. "marketplace.ebay.search_city".',
}


def _type_name(annotation: Any) -> str:
    text = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", "")
    text = text or str(annotation)
    return text.replace("typing.", "").replace("NoneType", "None")


def _default(f: "dataclasses.Field[Any]") -> Any:
    if f.default is not dataclasses.MISSING:
        value = f.default
    elif f.default_factory is not dataclasses.MISSING:
        value = f.default_factory()
    else:
        return None
    return value if isinstance(value, (str, int, float, bool, list)) and value != [] else None


def _help_text(value: Any) -> Tuple[str, bool]:
    """A provider's help on an option as text, and whether it says the option is secret."""
    if isinstance(value, str):
        return value, False
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)
    elif not isinstance(value, Mapping):
        value = {k: v for k, v in vars(value).items() if not k.startswith("_")}
    parts = [str(value.get(k)) for k in ("determine", "format") if value.get(k)]
    if value.get("default"):
        parts.append(f"Unset: {value['default']}.")
    return " ".join(parts), bool(value.get("secret"))


def _option_help(classes: Iterable[type]) -> Dict[str, List[Tuple[str, bool]]]:
    found: Dict[str, List[Tuple[str, bool]]] = {}
    for cls in classes:
        option_help = getattr(cls, "option_help", None)
        if option_help is None:
            continue
        for key, value in option_help().items():
            found.setdefault(key, []).append(_help_text(value))
    return found


def _fields(
    config_classes: Iterable[type], options: Iterable[str] | None = None
) -> Dict[str, Any]:
    """Each option of the config classes: its type and default, by name."""
    found: Dict[str, Any] = {}
    for cls in config_classes:
        hints: Mapping[str, Any] = {}
        try:
            hints = typing.get_type_hints(cls)
        except Exception:  # an annotation that cannot be resolved: use it as written
            hints = {}
        allowed = option_names(cls)
        for f in dataclasses.fields(cls):
            if f.name not in allowed or f.name.startswith("_") or f.name in found:
                continue
            found[f.name] = {
                "type": _type_name(hints.get(f.name, f.type)),
                "default": _default(f),
            }
    for name in options or ():
        found.setdefault(name, {"type": "", "default": None})
    return found


def _marketplace_classes(marketplaces: Mapping[str, Any]) -> List[Any]:
    """The classes of the marketplace sections given, else of every installed marketplace."""
    classes: Dict[Any, None] = {}
    for name, values in marketplaces.items():
        try:
            market_type = marketplace_type(name, values if isinstance(values, Mapping) else {})
        except ValueError:
            continue
        if market_type in supported_marketplaces:
            classes[supported_marketplaces[market_type]] = None
    return list(classes) or list(supported_marketplaces.values())


def _kind_classes(kind: str, config: Mapping[str, Any]) -> Tuple[List[Any], List[Any], List[str]]:
    """The provider classes of a kind, their config classes, and options of no class."""
    marketplaces = config.get("marketplace") or {}
    if kind == "item":
        providers = _marketplace_classes(marketplaces)
        return providers, [c.item_config_class for c in providers], []
    if kind == "marketplace":
        providers = _marketplace_classes(marketplaces)
        return providers, [c.config_class for c in providers], []
    if kind == "ai":
        providers = list(supported_ai_backends.values())
        return providers, [c.config_class for c in providers], []
    if kind in CHANNEL_KINDS:
        providers = list(CHANNEL_KINDS[kind].values())
        return providers, providers, ["type"]
    if kind == "user":
        own = sorted(option_names(UserConfig) - {"recipients", "digest_at"})
        return channel_classes(), [], [*own, *sorted(recipient_options())]
    if kind == "region":
        return [], [RegionConfig], []
    if kind == "monitor":
        return [], [MonitorConfig], []
    return [], [], []


def field_guides(kind: str, config: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The options of a kind of section, with their type, default and help.

    ``config`` is the layered configuration: an item's options are those of its marketplaces.
    """
    providers, config_classes, extra = _kind_classes(kind, config)
    options = _fields(config_classes, extra)
    if kind in CHANNEL_KINDS:
        for cls in providers:
            for name in channel_options(cls):
                options.setdefault(name, {"type": "", "default": None})
    plugin_help = _option_help(providers)
    # the options aimm-configure knows first, in the order it lists them
    order = {name: i for i, name in enumerate(CORE_HELP)}
    guides = []
    for name, info in sorted(options.items(), key=lambda x: order.get(x[0], len(order))):
        texts = [CORE_HELP[name]] if name in CORE_HELP else []
        texts += [text for text, _ in plugin_help.get(name, []) if text]
        secret = is_sensitive_key(name) or any(s for _, s in plugin_help.get(name, []))
        guide: Dict[str, Any] = {"name": name}
        if info["type"]:
            guide["type"] = info["type"]
        if info["default"] is not None:
            guide["default"] = info["default"]
        if texts:
            guide["help"] = " ".join(texts)
        if secret:
            guide["secret"] = True
        guides.append(guide)
    return guides


def playbook(kind: str, config: Mapping[str, Any]) -> str:
    """The playbook of a kind of section: aimm-configure's, then the plugins' additions.

    A provider adds to it with a ``playbook(kind)`` class method: the marketplaces of the
    configuration (for any kind, e.g. how to write an item for them), and every installed
    provider of the kind itself (e.g. how to set up an Ollama ``[ai]`` section), and every
    channel for ``[user]``, which holds the channels' recipients.
    """
    path = files("aimm_configure") / "playbooks" / f"{kind}.md"
    text = path.read_text("utf-8") if path.is_file() else ""
    classes: List[type] = list(_marketplace_classes(config.get("marketplace") or {}))
    reg: Any = {
        "marketplace": supported_marketplaces,
        "ai": supported_ai_backends,
        **CHANNEL_KINDS,
    }.get(kind)
    # the recipients of every channel are [user] options
    found = channel_classes() if kind == "user" else list(reg.values()) if reg is not None else []
    classes += [cls for cls in found if cls not in classes]
    for cls in classes:
        hook = getattr(cls, "playbook", None)
        if hook is None:
            continue
        try:
            extra = str(hook(kind) or "").strip()
        except Exception:  # a broken plugin loses its playbook, not the chat
            continue
        if extra:
            name = (
                getattr(cls, "display_name", "")
                or getattr(cls, "market_type", "")
                or getattr(cls, "__name__", "")
            )
            text += f"\n\n## {name}\n\n{extra}\n"
    return text.strip()


def agent_playbook() -> str:
    """How the AI works with the user and the tools: the start of its system prompt."""
    return (files("aimm_configure") / "playbooks" / "agent.md").read_text("utf-8").strip()


def providers(kind: str) -> Dict[str, str]:
    """The installed providers of a kind of section, with what each is."""
    reg: Any = {
        "marketplace": supported_marketplaces,
        "ai": supported_ai_backends,
        **CHANNEL_KINDS,
    }.get(kind)
    if reg is None:
        return {}
    return {
        name: getattr(cls, "type_description", "") or getattr(cls, "display_name", "") or name
        for name, cls in reg.items()
    }


def starter_config(kind: str, provider: str) -> str:
    """A provider's starter section (TOML), or '' if there is none."""
    if kind == "marketplace" and provider in supported_marketplaces:
        return supported_marketplaces[provider].starter_config()
    if kind == "ai" and provider in supported_ai_backends:
        return supported_ai_backends[provider].starter_config(provider)
    if kind in CHANNEL_KINDS and provider in CHANNEL_KINDS[kind]:
        return CHANNEL_KINDS[kind][provider].starter_config(provider)
    return ""


def starter_sections() -> str:
    """The starter of a new base config: each installed marketplace's and AI service's."""
    parts = [
        "# The configuration of AI Marketplace Monitor (aimm): edit it with `aimm configure`.\n"
    ]
    for name in supported_marketplaces:
        parts.append(starter_config("marketplace", name))
    for name in supported_ai_backends:
        parts.append(starter_config("ai", name))
    return "\n".join(p.strip() + "\n" for p in parts if p.strip())


def owned_kinds() -> List[str]:
    """The top-level tables that plugins own (e.g. [unitysvc]), each one table."""
    try:
        return sorted(section_owners())
    except ValueError:
        return []
