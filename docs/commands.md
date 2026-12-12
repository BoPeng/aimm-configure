# Commands: aimm-configure

## Which file

- Without `--config`, the base config is edited. If it does not exist, the chat offers one
  to start from, with the installed marketplaces and AI services.
- With `--config FILE`, only `FILE` is edited: your own file, laid over `config.toml` as
  `aimm run --config FILE` lays it. `config.toml` is read, never written.
- Each `--config` file is its own account: `aimm run --config tom.toml` keeps `tom.db` and
  `tom.log`.
- A file that is not writable is read-only: it can be shown, not changed.

## The AI

The chat uses the first enabled `[ai.*]` section of the configuration, through aimm's own AI
plugins (e.g. aimm-unitysvc). The AI sees only what the tools return, with secrets hidden;
secrets are written only as `${VAR}` references. Without a working AI
section, a few questions add, change or remove items instead.

The tools enforce this, so it does not depend on what the AI is told or talked into:

- No result holds the value of an environment variable the configuration refers to, also when
  aimm's own error quotes it.
- A tool writes a `${VAR}` reference only for a key, password or login. Write other references
  in the file yourself.
- A plugin's tool is not run against an address changed in the chat and not saved, unless you
  agree. Over MCP, save the change first.

These guard the tools, not the file: whoever can edit it in another editor can refer to any
variable aimm's process has.
