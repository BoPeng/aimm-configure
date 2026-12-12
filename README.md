# aimm-configure

A chat that creates and edits an [AI Marketplace Monitor](https://github.com/BoPeng/aimm-core)
(aimm) configuration. It adds the `aimm configure` command.

```bash
pip install aimm-configure
aimm configure                      # edit ~/.aimm/config.toml
aimm configure --config mine.toml   # edit your own file over it; config.toml is only read
```

Say what you want ("watch for a used iPhone under $300"); the chat writes the sections. It
shows every change as a diff and writes nothing until you say yes. The file is backed up
(`backups/` beside it) before each change, and its comments and order are kept.

## Documentation

Setup and options: **[aimm-configure on the AI Marketplace Monitor documentation](https://ai-marketplace-monitor.readthedocs.io/en/latest/modular/aimm-configure/index.html)**.

## For developers

- `aimm_configure.chat(file, ui, base=None, logger=None)` runs one session; `ChatUI` is what
  it needs from a user interface (`say`, `ask`, `confirm`). aimm-webui implements it.
- `aimm_configure.ConfigTools` are the tools (list, show, guide, find a location, update,
  remove, check, save, finish), plain Python without any AI; aimm-mcp serves them over MCP.
  Without a ui, `save` returns the diff with `confirm_required` and writes only with
  `confirmed=True` (`call(tool, args, confirmed=True)`), once the user has agreed; so does a
  plugin's tool that has a `confirm` text.
- Plugins guide the chat with plain data: `option_help`, `playbook(name)`, `starter_config`,
  `find_location`, `location_from_url` and `strict_locations`. Any provider (a marketplace,
  AI service or notification channel) may define a `playbook(kind)` class method,
  which adds to the playbook of that kind of section.
- Plugins add tools with a `configure_tools(provider)` class method on their provider class:
  a list of `{"name", "help", "args", "run", "confirm"}` dicts. The chat offers each one as
  `<provider>.<name>` (e.g. `ollama.list_models`, `telegram.find_chat_id`) to the AI and over MCP
  (aimm-mcp). `run(section, **args)` gets the values in effect of the section it works for,
  with `${VAR}` references read, and returns plain data. It finds values, but the AI is the
  one that sets them, through `update_section`. aimm hides the secrets in what a tool returns,
  and asks the user first when the tool has a `confirm` text (e.g. before sending a test
  message). See `aimm_configure/plugin_tools.py`.
- Plugins may tell the chat what they know about the user, for the AI to use as hints (for
  example a place they gave, or what they want to buy), with a `configure_context(provider)`
  class method that returns text, or None. The chat asks once when it starts, within ten
  seconds, and puts the text (at most 4,000 characters) in the AI's first message with the
  secrets of the configuration hidden. A plugin that has nothing to say, fails or is slow adds nothing, and the chat goes
  on as before.

```bash
uv venv .venv
uv pip install -p .venv/bin/python --no-sources -e ../aimm-core -e . pytest pytest-asyncio mypy
.venv/bin/python -m pytest
```

License: AGPL-3.0-or-later.
