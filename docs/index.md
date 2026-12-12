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

## What it provides

- [Command `aimm configure`](commands.md): which file it edits, and how it uses the AI
