#!/usr/bin/env bash
set -euo pipefail

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
TARGET_DIR="$CONFIG_HOME/conky/conky-ai-usage"

command -v python3 >/dev/null 2>&1 || {
    echo "Error: python3 is required. Install python3 with your package manager" >&2
    exit 1
}
command -v conky >/dev/null 2>&1 || {
    echo "Error: Conky is not installed. Ubuntu/Debian: sudo apt install conky-all, Fedora: sudo dnf install conky, Arch: sudo pacman -S conky" >&2
    exit 1
}

mkdir -p "$TARGET_DIR"

for file in usage.py conky.conf claude_status.py jarvis.lua; do
    if [[ -f "$TARGET_DIR/$file" ]]; then
        cp -p "$TARGET_DIR/$file" "$TARGET_DIR/$file.bak"
    fi
done

install -m 755 "$SOURCE_DIR/usage.py" "$TARGET_DIR/usage.py"
install -m 755 "$SOURCE_DIR/claude_status.py" "$TARGET_DIR/claude_status.py"
install -m 644 "$SOURCE_DIR/conky.conf" "$TARGET_DIR/conky.conf"
install -m 644 "$SOURCE_DIR/jarvis.lua" "$TARGET_DIR/jarvis.lua"

if [[ ! -f "$TARGET_DIR/limits.json" ]]; then
    install -m 600 "$SOURCE_DIR/limits.example.json" "$TARGET_DIR/limits.json"
fi

python3 "$TARGET_DIR/usage.py" --self-test

echo
echo "Installed to: $TARGET_DIR"
echo "Start Conky with:"
echo "  conky -c \"$TARGET_DIR/conky.conf\""
echo
echo "Optional quota settings: edit $TARGET_DIR/limits.json"
