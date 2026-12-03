# Claude Code Usage Monitor for Linux — JARVIS-style Conky HUD

**See your Claude Code and OpenAI Codex usage limits on your Linux desktop.** An animated, Iron Man JARVIS-inspired Conky widget that shows 5-hour and 7-day rate limits, reset times, context window usage and token counts. It reads only local files: no API keys, no network calls.

![Claude Code usage monitor — animated JARVIS HUD on the Linux desktop](docs/demo.gif)

Works on **Ubuntu, Debian, Linux Mint, Pop!_OS, Fedora and Arch Linux** with GNOME, KDE Plasma, XFCE, Cinnamon and other X11 desktops.

---

## Why

Claude Code and Codex enforce rolling usage limits (a 5-hour session window and a weekly window for Claude; a primary/secondary window for Codex). Hitting one mid-task is frustrating, and checking means switching to a terminal or a web dashboard. This widget keeps the numbers on your desktop, always up to date.

## Features

- **Live Claude Code rate limits** — 5-hour and 7-day usage percentages with reset times, taken from Claude Code's own status-line data
- **Live Codex rate limits** — primary/secondary windows (for example 30-day) with reset times, read from Codex rollout logs
- **Context window usage** for the current Claude Code and Codex session, with the model name
- **Token totals**: last 5 hours, last 7 days and today, plus request counts, parsed from local JSONL logs (cache tokens included)
- **JARVIS / Iron Man HUD design** — arc-reactor dials, rotating rings, a pulsing core, a scan line, cyan/amber/red alert colors
- **Keeps your existing status line** — forwards to claude-hud, ccstatusline or any other status-line command
- **Private by design** — local files only, no telemetry, no network, no API keys
- **Lightweight** — Conky + Lua/Cairo drawing; data refreshes every 60 s in the background

![Claude Code and Codex rate limits, context and token usage in a Linux Conky widget](docs/screenshot.png)

## What the HUD shows

| Element | Meaning |
|---|---|
| Outer ring(s) | Provider rate-limit windows (Claude: 5H and 7D; Codex: e.g. 30D) |
| Inner thin ring | Context window occupancy of the current session |
| Core number | The tightest limit right now (the one you'll hit first) |
| Bars on the right | Each limit with its reset time, plus context tokens / window size |
| TOKENS / TODAY | Tokens from local logs for 5h / 7d / today, and request counts |

Colors: **cyan** below 70%, **amber** at 70% and above, **red** at 90% and above.

## Requirements

- Linux with an X11 session (on Wayland, Conky runs through XWayland; see [Troubleshooting](#troubleshooting))
- Conky built with Lua and Cairo (`conky -v` must list `Cairo` under Lua bindings)
- Python 3.9+
- Claude Code and/or OpenAI Codex CLI

Install Conky:

```bash
# Ubuntu / Debian / Linux Mint / Pop!_OS
sudo apt install conky-all python3

# Fedora
sudo dnf install conky python3

# Arch Linux / Manjaro
sudo pacman -S conky python
```

## Installation

```bash
git clone https://github.com/khushaljethava/claude-code-usage-monitor.git
cd claude-code-usage-monitor
./install.sh
conky -c ~/.config/conky/conky-ai-usage/conky.conf
```

The installer copies the files to `~/.config/conky/conky-ai-usage/`, backs up any previous version as `.bak`, and runs a self-test.

### Show live Claude Code rate limits

Claude Code sends its rate limits and context usage only to a **status-line command**. Point that setting at the bundled bridge script by merging this block into `~/.claude/settings.json` (or `$CLAUDE_CONFIG_DIR/settings.json`):

```json
{
  "statusLine": {
    "type": "command",
    "command": "~/.config/conky/conky-ai-usage/claude_status.py",
    "padding": 0
  }
}
```

**Already using a status line** (claude-hud, ccstatusline, a custom script)? Claude Code allows only one, so keep yours by moving its command into a file. The bridge forwards the same data to it and prints its output, so your status line looks exactly the same:

```bash
# paste your current statusLine "command" value into this file
nano ~/.config/conky/conky-ai-usage/statusline-next
```

Codex needs no setup. Its limits are read from `~/.codex/sessions` (or `$CODEX_HOME`).

### Start on login

```bash
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/claude-code-usage-monitor.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Claude Code Usage Monitor
Exec=sh -c "sleep 10 && conky -c $HOME/.config/conky/conky-ai-usage/conky.conf"
X-GNOME-Autostart-enabled=true
EOF
```

## How it works

```
Claude Code ── status line JSON ──> claude_status.py ──> claude-status.json ─┐
~/.claude*/projects/**/*.jsonl ──────────────────────────────────────────────┤
~/.codex/sessions/**/rollout-*.jsonl ────────────────────────────────────────┼─> usage.py --kv ─> jarvis.lua (Conky/Cairo)
limits.json (optional manual limits) ────────────────────────────────────────┘
```

- **Rate limits and context** come from the providers' own CLI data, the same numbers Claude Code and Codex use.
- **Token totals** are parsed from local JSONL logs, deduplicated by request id (Claude) or cumulative session total (Codex). Files untouched for 7 days are skipped.
- Every `~/.claude*/projects` folder is scanned, so multiple Claude Code profiles (`CLAUDE_CONFIG_DIR`) are counted together.

Token totals are **local activity estimates**, not official billing numbers. The rate-limit percentages are the authoritative figures.

## Command-line usage

`usage.py` also works on its own:

```bash
~/.config/conky/conky-ai-usage/usage.py            # plain text summary
~/.config/conky/conky-ai-usage/usage.py --json     # JSON, for scripts and status bars
~/.config/conky/conky-ai-usage/usage.py --kv       # flat key=value lines
~/.config/conky/conky-ai-usage/usage.py --self-test
```

Optional manual token limits (for a local-log progress bar) go in `~/.config/conky/conky-ai-usage/limits.json`, or in environment variables like `CLAUDE_5H_LIMIT` and `CODEX_7D_LIMIT`.

## Customization

Edit `~/.config/conky/conky-ai-usage/`:

- **Position**: `alignment`, `gap_x` and `gap_y` in `conky.conf`
- **Colors and font**: constants at the top of `jarvis.lua` (`CYAN`, `AMBER`, `RED`, `FONT`)
- **Refresh rate**: `FETCH_EVERY` in `jarvis.lua` (data) and `update_interval` in `conky.conf` (animation)

## Troubleshooting

**The widget doesn't appear.** It sits *below* other windows, so show the desktop. On GNOME, Conky's `desktop` window type is hidden under the desktop-icons layer, which is why this config uses a `normal` undecorated window.

**"NO SIGNAL" on the Claude dial.** The status-line bridge isn't set up yet, or no Claude Code session has run since. Send a message in Claude Code and wait up to 60 s.

**Wayland.** Conky is an X11 program. On GNOME/KDE Wayland it runs through XWayland and draws, but "stay below other windows" may not be honored. Logging into an X11 session gives the best result.

**Lua errors / blank window.** Check `conky -v` for Cairo support, then run `conky -c ~/.config/conky/conky-ai-usage/conky.conf` in a terminal to see errors.

**Numbers differ from the Anthropic or OpenAI dashboard.** Token totals are local estimates; trust the rate-limit percentages.

## FAQ

**How do I check my Claude Code usage limit on Linux?**
Install this widget and point Claude Code's status line at `claude_status.py`. Your 5-hour and weekly limit percentages and reset times appear on the desktop.

**Does it need an Anthropic or OpenAI API key?**
No. It only reads files that Claude Code and Codex already write on your machine.

**Does it send my data anywhere?**
No. There are no network calls.

**Does it work with Claude Pro / Max and ChatGPT Plus / Pro plans?**
Yes. It shows whatever rate limits the CLIs report for your plan.

**Can I use it without Conky?**
Yes. `usage.py --json` prints everything for use in Polybar, Waybar, i3blocks or your own scripts.

## Credits

Inspired by [claude-hud](https://github.com/jarrodwatts/claude-hud) and [codex-hud](https://github.com/anhannin/codex-hud). JARVIS and Iron Man are trademarks of Marvel; this is an unaffiliated fan-style design. Not affiliated with Anthropic or OpenAI.

## License

[MIT](LICENSE)
