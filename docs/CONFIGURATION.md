# Sifty configuration

Sifty reads `%APPDATA%\sifty\config.toml`. You only need to include settings
you want to change. For example, this adds a protected folder and raises the
low disk space warning to 10 GiB:

```toml
[safety]
extra_protected_paths = ['D:\Projects']

[watch]
threshold_gb = 10
```

Single quotes keep the backslashes in Windows paths literal.
`sifty config edit` opens the file and first creates a commented template if
there is none. If a section already exists, edit it rather than repeating its
header. `sifty config show` displays your settings merged with the
[defaults](../src/sifty/infra/config.py).

## `[junk]`

| Key | Type | Default | Effect |
|---|---|---|---|
| `include_downloads_installers` | boolean | `false` | Scans `.exe` and `.msi` files directly in Downloads. Cleanup only selects files whose names match an installed app. |
| `include_windows_old` | boolean | `false` | Adds the previous Windows installation (`Windows.old` on the system drive) to junk cleanup. Requires administrator rights. |

## `[purge]`

| Key | Type | Default | Effect |
|---|---|---|---|
| `extra_patterns` | array of strings | `[]` | Adds exact, case-sensitive directory names such as `".turbo"` to the built-in purge list. Paths and wildcards do not match. |

## `[safety]`

| Key | Type | Default | Effect |
|---|---|---|---|
| `extra_protected_paths` | array of strings | `[]` | Adds paths to the denylist for junk, purge, file cleanup, app leftovers and orphaned Git worktrees. |

Protected items can still appear in scans. Purge, file cleanup and worktree
pruning refuse to trash a listed path, anything inside it or any folder above it.

Treat this list as an extra safeguard, not a guarantee, and keep backups of
anything important. See the
[safety model](ARCHITECTURE.md#the-safety-model-the-heart-of-the-system).

## `[ai]`

| Key | Type | Default | Effect |
|---|---|---|---|
| `host` | string | `"http://localhost:11434"` | Sets the base URL for Ollama model and chat requests. |
| `model` | string | `"qwen2.5:3b"` | Selects the Ollama model for chat and tool calls. |
| `timeout_seconds` | integer or float | `60` | Sets the read timeout in seconds, including model loading. For streamed replies it applies between chunks, not to the whole reply. |
| `keep_alive` | string | `"10m"` | Tells Ollama how long to keep the model loaded after a request. |
| `autonomy` | string | `"ask"` | `"ask"` prompts before changes, `"low_risk_auto"` prompts only for high-risk changes, and `"full_auto"` runs even high-risk tools without asking. |

A level saved with `sifty ai autonomy` or in the TUI overrides `autonomy`.
Per-tool policies take priority over both. Run `sifty ai policy list` to see
what each tool will do.

## `[agent]`

`auto_fix` applies only to background runs (`sifty agent run --background`),
which is what the scheduled task uses. A foreground `sifty agent run` cleans
only with `--apply`. The other two settings apply to every agent cleanup,
including `--apply` and "Run agent" on the TUI Home screen.

| Key | Type | Default | Effect |
|---|---|---|---|
| `auto_fix` | boolean | `false` | Lets background runs move eligible junk to the Recycle Bin without prompting. By default they only notify. |
| `auto_fix_categories` | array of strings | Full list below | Restricts cleanup to a subset of the allowed categories. `[]` uses the full list, not an empty selection. |
| `auto_fix_min_bytes` | integer | `524288000` | Skips cleanup unless the eligible categories together reach this many bytes (500 MiB by default). |

These are the default categories. The agent ignores names outside this list
and always skips categories that require administrator rights.

```toml
[agent]
auto_fix_categories = [
    "user-temp", "thumbnail-cache", "browser-cache",
    "winget-cache", "onedrive-logs", "discord-cache", "crash-dumps",
]
```

## `[anomaly]`

| Key | Type | Default | Effect |
|---|---|---|---|
| `disk_drop_gb` | integer | `10` | Flags a volume that lost at least this many GiB of free space since its last snapshot. |
| `junk_growth_gb` | integer | `5` | Flags an increase of at least this many GiB in total junk since the last snapshot. |
| `flag_new_startup` | boolean | `true` | Flags enabled startup programs whose names Sifty has not seen before, once it has a baseline. |

Each agent run and each checkup from the TUI Home screen saves a snapshot.
`sifty checkup` neither saves one nor reports these changes.

## `[watch]`

| Key | Type | Default | Effect |
|---|---|---|---|
| `threshold_gb` | integer | `5` | `sifty checkup` and `sifty watch check` flag volumes with less than this many GiB free. |

`sifty watch check --threshold` overrides this setting. `sifty watch schedule`
saves an explicit threshold (5 GiB by default), so editing the file won't change
an existing task.

## `[tui]`

| Key | Type | Default | Effect |
|---|---|---|---|
| `theme` | string | `"sifty"` | Selects the theme for `sifty tui`. Unknown names fall back to `"sifty"`. Picking a theme in the command palette saves it here. |
