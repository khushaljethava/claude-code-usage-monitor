#!/usr/bin/env python3
"""Local Claude Code and Codex usage summary for Conky.

Reads local JSONL logs only. It does not query provider quota APIs.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

HOME = Path.home()
LOCAL_TZ = dt.datetime.now().astimezone().tzinfo
NOW = dt.datetime.now(LOCAL_TZ)
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "conky" / "conky-ai-usage"
LIMITS_FILE = CONFIG_DIR / "limits.json"


def as_int(value: Any) -> int:
    """Convert numeric log values safely; reject booleans and malformed values."""
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError, OverflowError):
        return 0


def parse_time(value: Any) -> dt.datetime | None:
    """Parse ISO timestamps and Unix timestamps. Missing timestamps stay unknown."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return dt.datetime.fromtimestamp(value, tz=dt.timezone.utc).astimezone(LOCAL_TZ)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=LOCAL_TZ)
            return parsed.astimezone(LOCAL_TZ)
        except ValueError:
            return None
    return None


def token_total(usage: dict[str, Any]) -> int:
    """Prefer an explicit total; otherwise sum input, output and cache tokens.

    Claude logs keep cache tokens separate from input_tokens, and they are
    usually most of the volume (same accounting as ccusage's total).
    """
    total = as_int(usage.get("total_tokens", usage.get("totalTokens")))
    if total:
        return total
    return sum(as_int(usage.get(key)) for key in (
        "input_tokens", "output_tokens",
        "cache_creation_input_tokens", "cache_read_input_tokens",
    )) or as_int(usage.get("inputTokens")) + as_int(usage.get("outputTokens"))


def nested_usage(obj: dict[str, Any]) -> dict[str, Any] | None:
    for value in (obj.get("usage"), obj.get("token_usage")):
        if isinstance(value, dict):
            return value
    message = obj.get("message")
    if isinstance(message, dict) and isinstance(message.get("usage"), dict):
        return message["usage"]
    return None


def codex_sample(obj: dict[str, Any]) -> tuple[int, str] | None:
    # Only token_count events: newer rollouts also write token_usage_record
    # lines for the same responses, so counting both would double the total.
    payload = obj.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    info = payload.get("info")
    if not isinstance(info, dict) or not isinstance(info.get("last_token_usage"), dict):
        return None
    # Codex re-emits identical token_count events (e.g. on rate-limit updates).
    # The cumulative session total only moves when a new response lands, so it
    # identifies the increment regardless of the repeat's timestamp.
    cumulative = info.get("total_token_usage")
    cumulative = as_int(cumulative.get("total_tokens")) if isinstance(cumulative, dict) else 0
    identity = f"cum:{cumulative}" if cumulative else str(obj.get("timestamp") or "")
    return token_total(info["last_token_usage"]), identity


def claude_sample(obj: dict[str, Any]) -> tuple[int, str] | None:
    usage = nested_usage(obj)
    if not usage:
        return None
    message = obj.get("message")
    event_id = (
        obj.get("requestId")
        or obj.get("request_id")
        or obj.get("uuid")
        or obj.get("id")
    )
    if not event_id and isinstance(message, dict):
        event_id = message.get("id")
    return token_total(usage), str(event_id or "")



def bounded_percent(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 0 <= float(value) <= 100:
        return None
    return round(float(value), 1)


def parse_epoch(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    try:
        return dt.datetime.fromtimestamp(value, tz=dt.timezone.utc).astimezone().isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def claude_live_sample(obj: dict[str, Any]) -> dict[str, Any] | None:
    context = obj.get("context_window")
    if not isinstance(context, dict):
        return None
    current = context.get("current_usage")
    current = current if isinstance(current, dict) else {}
    input_tokens = as_int(current.get("input_tokens"))
    output_tokens = as_int(current.get("output_tokens"))
    cache_creation = as_int(current.get("cache_creation_input_tokens"))
    cache_read = as_int(current.get("cache_read_input_tokens"))
    tokens = input_tokens + cache_creation + cache_read

    rates = obj.get("rate_limits")
    rates = rates if isinstance(rates, dict) else {}

    def rate_window(key: str) -> dict[str, Any] | None:
        value = rates.get(key)
        if not isinstance(value, dict):
            return None
        pct = bounded_percent(value.get("used_percentage"))
        if pct is None:
            return None
        return {
            "used_percent": pct,
            "remaining_percent": round(100 - pct, 1),
            "resets_at": parse_epoch(value.get("resets_at")),
        }

    model_obj = obj.get("model")
    model = model_obj.get("display_name") if isinstance(model_obj, dict) else None
    size = as_int(context.get("context_window_size"))
    native_pct = bounded_percent(context.get("used_percentage"))
    pct = native_pct if native_pct is not None else (
        round(min(100, tokens / size * 100), 1) if size else None
    )
    return {
        "model": model,
        "context_tokens": tokens,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_creation_tokens": cache_creation,
        "cache_read_tokens": cache_read,
        "context_window": size or None,
        "context_used_percent": pct,
        "rate_limits": {
            "five_hour": rate_window("five_hour"),
            "seven_day": rate_window("seven_day"),
        },
    }


def files_under(roots: Iterable[Path]) -> Iterable[Path]:
    for root in roots:
        if root.is_dir():
            try:
                yield from root.rglob("*.jsonl")
            except OSError:
                continue


def event_time(obj: dict[str, Any]) -> dt.datetime | None:
    for key in ("timestamp", "created_at", "createdAt", "time"):
        parsed = parse_time(obj.get(key))
        if parsed is not None:
            return parsed
    message = obj.get("message")
    if isinstance(message, dict):
        for key in ("timestamp", "created_at", "createdAt"):
            parsed = parse_time(message.get(key))
            if parsed is not None:
                return parsed
    return None


def collect(provider: str, roots: list[Path], now: dt.datetime = NOW) -> dict[str, int]:
    """Collect distinct usage events with usable timestamps."""
    samples: list[tuple[dt.datetime, int]] = []
    seen: set[tuple[str, str, int]] = set()
    cutoff_5h = now - dt.timedelta(hours=5)
    cutoff_7d = now - dt.timedelta(days=7)
    oldest_mtime = cutoff_7d.timestamp()

    for path in files_under(roots):
        try:
            # A file untouched for 7 days cannot hold an event inside the window.
            if path.stat().st_mtime < oldest_mtime:
                continue
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for line_no, line in enumerate(handle, 1):
                    try:
                        obj = json.loads(line)
                    except (json.JSONDecodeError, TypeError):
                        continue
                    if not isinstance(obj, dict):
                        continue

                    sample = codex_sample(obj) if provider == "codex" else claude_sample(obj)
                    if not sample:
                        continue
                    tokens, event_id = sample
                    if tokens <= 0:
                        continue

                    timestamp = event_time(obj)
                    # Do not assign a whole file's mtime to every event: that
                    # would incorrectly move old usage into the current window.
                    if timestamp is None:
                        continue

                    # Claude request ids are global: resumed sessions copy old
                    # messages into new files, so dedupe across files. Codex
                    # cumulative totals and line numbers are per-file.
                    scope = "" if provider == "claude" and event_id else str(path)
                    identity = event_id or f"line:{line_no}"
                    dedupe_key = (scope, identity, tokens)
                    if dedupe_key in seen:
                        continue
                    seen.add(dedupe_key)
                    samples.append((timestamp, tokens))
        except (OSError, PermissionError):
            continue

    return {
        "used_5h": sum(tokens for timestamp, tokens in samples if cutoff_5h <= timestamp <= now),
        "used_7d": sum(tokens for timestamp, tokens in samples if cutoff_7d <= timestamp <= now),
        "requests_5h": sum(cutoff_5h <= timestamp <= now for timestamp, _ in samples),
        "requests_7d": sum(cutoff_7d <= timestamp <= now for timestamp, _ in samples),
        "tokens_today": sum(tokens for timestamp, tokens in samples if timestamp.date() == now.date()),
    }



def load_claude_status_snapshot() -> dict[str, Any]:
    path = CONFIG_DIR / "claude-status.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        sample = claude_live_sample(payload) if isinstance(payload, dict) else None
        if not sample:
            return {}
        # The snapshot only refreshes while a Claude Code session is open.
        sample["as_of"] = dt.datetime.fromtimestamp(path.stat().st_mtime, LOCAL_TZ).isoformat()
        return sample
    except (OSError, json.JSONDecodeError):
        return {}


def codex_live_from_rollout(path: Path) -> dict[str, Any]:
    """Use the latest token_count event in the active Codex rollout."""
    result: dict[str, Any] = {}
    default_rates: dict[str, Any] | None = None
    spark_rates: dict[str, Any] | None = None
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    obj = json.loads(line)
                except (json.JSONDecodeError, TypeError):
                    continue
                if not isinstance(obj, dict):
                    continue
                if obj.get("type") == "turn_context":
                    ctx = obj.get("payload")
                    if isinstance(ctx, dict) and isinstance(ctx.get("model"), str):
                        result["model"] = ctx["model"]
                    continue
                if obj.get("type") != "event_msg":
                    continue
                payload = obj.get("payload")
                if not isinstance(payload, dict) or payload.get("type") != "token_count":
                    continue

                info = payload.get("info")
                if isinstance(info, dict):
                    total = info.get("total_token_usage")
                    if isinstance(total, dict):
                        result["session_tokens"] = as_int(total.get("total_tokens"))
                        result["input_tokens_total"] = as_int(total.get("input_tokens"))
                        result["output_tokens_total"] = as_int(total.get("output_tokens"))
                    last = info.get("last_token_usage")
                    if isinstance(last, dict):
                        result["last_input_tokens"] = as_int(last.get("input_tokens"))
                        result["last_output_tokens"] = as_int(last.get("output_tokens"))
                        result["last_total_tokens"] = token_total(last)
                    size = as_int(info.get("model_context_window"))
                    result["context_window"] = size or None
                    # Occupancy is what the latest request carried, not the
                    # session's cumulative total (which grows past the window).
                    if "last_total_tokens" in result and size > 0:
                        result["context_tokens"] = result["last_total_tokens"]
                        result["context_used_percent"] = round(min(100, result["last_total_tokens"] / size * 100), 1)

                raw_rates = payload.get("rate_limits")
                if isinstance(raw_rates, dict):
                    parsed: dict[str, Any] = {}
                    for key in ("primary", "secondary"):
                        rate = raw_rates.get(key)
                        if not isinstance(rate, dict):
                            continue
                        pct = bounded_percent(rate.get("used_percent"))
                        if pct is None:
                            continue
                        parsed[key] = {
                            "used_percent": pct,
                            "remaining_percent": round(100 - pct, 1),
                            "resets_at": parse_epoch(rate.get("resets_at")),
                            "window_minutes": as_int(rate.get("window_minutes")) or None,
                        }
                    ident = " ".join(str(raw_rates.get(k, "")) for k in ("limit_id", "limit_name")).lower()
                    if "spark" in ident:
                        spark_rates = parsed
                    else:
                        default_rates = parsed
    except OSError:
        return result

    chosen = spark_rates if "spark" in str(result.get("model", "")).lower() and spark_rates else default_rates
    if not chosen:
        chosen = spark_rates
    if chosen:
        result["rate_limits"] = chosen
    return result


def latest_codex_rollout(codex_home: Path) -> Path | None:
    sessions = codex_home / "sessions"
    latest: Path | None = None
    latest_mtime = -1.0
    if not sessions.is_dir():
        return None
    try:
        for path in sessions.rglob("rollout-*.jsonl"):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime > latest_mtime:
                latest, latest_mtime = path, mtime
    except OSError:
        return None
    return latest


def load_limits() -> dict[str, Any]:
    try:
        value = json.loads(LIMITS_FILE.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


LIMITS = load_limits()


def limit_for(provider: str, window: str) -> int:
    env_value = os.getenv(f"{provider.upper()}_{window.upper()}_LIMIT")
    if env_value is not None:
        return as_int(env_value)
    provider_limits = LIMITS.get(provider, {})
    if isinstance(provider_limits, dict):
        return as_int(provider_limits.get(window))
    return 0


def remaining(provider: str, window: str, used: int) -> int | None:
    limit = limit_for(provider, window)
    return max(0, limit - used) if limit > 0 else None


def compact(value: int | None) -> str:
    if value is None:
        return "n/a"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}K"
    return str(value)


def usage_bar(used: int, provider: str, window: str, width: int = 14) -> str:
    limit = limit_for(provider, window)
    if limit <= 0:
        return "·" * width
    filled = min(width, round(min(1.0, used / limit) * width))
    return "█" * filled + "░" * (width - filled)


def provider_data(provider: str, values: dict[str, int]) -> dict[str, Any]:
    result: dict[str, Any] = dict(values)
    for window in ("5h", "7d"):
        limit = limit_for(provider, window)
        result[f"limit_{window}"] = limit or None
        result[f"remaining_{window}"] = remaining(provider, window, values[f"used_{window}"])
        result[f"percent_{window}"] = (
            round(values[f"used_{window}"] / limit * 100, 1) if limit else None
        )
    return result


def print_card(label: str, provider: str, color: str, values: dict[str, Any]) -> None:
    print(f"${{color {color}}}{label}${{color}}")
    for window, title in (("5h", "5H"), ("7d", "7D")):
        used = int(values[f"used_{window}"])
        rem = values[f"remaining_{window}"]
        pct = values[f"percent_{window}"]
        pct_text = f"{pct:.0f}%" if pct is not None else "limit unset"
        print(
            f"${{color #AAB8BE}}  {title}  {usage_bar(used, provider, window)}  "
            f"{compact(used)} used  ·  {compact(rem)} left  ·  {pct_text}${{color}}"
        )
    print(
        f"${{color #718087}}  {values['requests_5h']} requests / 5h  ·  "
        f"{values['requests_7d']} requests / 7d  ·  {compact(values['tokens_today'])} today${{color}}"
    )
    for line in format_live(values.get("live") or {}):
        print(f"${{color {color}}}  {line}${{color}}")


def window_label(key: str, rate: dict[str, Any]) -> str:
    minutes = rate.get("window_minutes")
    if minutes:
        return f"{minutes // 1440}D" if minutes >= 1440 else f"{minutes // 60}H"
    return {"five_hour": "5H", "seven_day": "7D"}.get(key, key.upper())


def short_time(iso: str | None) -> str:
    if not iso:
        return "?"
    moment = dt.datetime.fromisoformat(iso).astimezone(LOCAL_TZ)
    return moment.strftime("%H:%M") if moment.date() == NOW.date() else moment.strftime("%b %d %H:%M")


def format_live(live: dict[str, Any]) -> list[str]:
    """Provider-reported rate limits and context occupancy, one line each."""
    lines = []
    rates = [
        f"{window_label(key, rate)} {rate['used_percent']:.0f}% used, resets {short_time(rate.get('resets_at'))}"
        for key, rate in (live.get("rate_limits") or {}).items() if rate
    ]
    if rates:
        lines.append("LIMIT  " + "  ·  ".join(rates))
    if live.get("context_used_percent") is not None:
        ctx = f"CTX    {live['context_used_percent']:.0f}% of {compact(live.get('context_window'))}"
        if live.get("model"):
            ctx += f"  ·  {live['model']}"
        if live.get("as_of"):
            ctx += f"  ·  as of {short_time(live['as_of'])}"
        lines.append(ctx)
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--kv", action="store_true", help="print flat key=value lines (for jarvis.lua)")
    parser.add_argument("--self-test", action="store_true", help="run basic parser tests")
    args = parser.parse_args()

    if args.self_test:
        assert token_total({"input_tokens": 12, "output_tokens": 8}) == 20
        assert token_total({"total_tokens": 31, "input_tokens": 12}) == 31
        assert parse_time("2026-12-02T10:00:00Z") is not None
        assert codex_sample({
            "timestamp": "2026-12-02T10:00:00Z",
            "payload": {"type": "token_count", "info": {
                "last_token_usage": {"input_tokens": 4, "output_tokens": 6}
            }},
        })[0] == 10
        # Cache tokens count for Claude.
        assert token_total({"input_tokens": 2, "output_tokens": 3,
                            "cache_creation_input_tokens": 10, "cache_read_input_tokens": 100}) == 115
        # token_usage_record duplicates token_count and must be ignored.
        assert codex_sample({"type": "token_usage_record",
                             "payload": {"usage": {"total_tokens": 5}}}) is None
        # Repeated token_count events share the cumulative-total identity.
        repeat = lambda ts: codex_sample({"timestamp": ts, "payload": {"type": "token_count", "info": {
            "total_token_usage": {"total_tokens": 900}, "last_token_usage": {"total_tokens": 50}}}})
        assert repeat("2026-12-02T10:00:00Z") == repeat("2026-12-02T10:00:09Z") == (50, "cum:900")
        lines = format_live({"context_used_percent": 40.0, "context_window": 258400,
                             "rate_limits": {"primary": {"used_percent": 10.0, "window_minutes": 43200,
                                                         "resets_at": None}}})
        assert lines[0].startswith("LIMIT  30D 10% used") and lines[1].startswith("CTX    40%"), lines
        print("Self-test passed.")
        return 0

    # Conky started from autostart won't see CLAUDE_CONFIG_DIR, so also pick up
    # ~/.claude-* profiles. Overlap is harmless: Claude dedupe is by request id.
    claude_roots = {p for p in HOME.glob(".claude*/projects")}
    claude_roots.add(Path(os.environ.get("CLAUDE_CONFIG_DIR", HOME / ".claude")).expanduser() / "projects")
    claude_roots = sorted(claude_roots)
    codex_home = Path(os.environ.get("CODEX_HOME", str(HOME / ".codex"))).expanduser()

    claude = provider_data("claude", collect("claude", claude_roots))
    claude_live = load_claude_status_snapshot()
    if claude_live:
        claude["live"] = claude_live
    claude["live_source"] = "statusline_payload" if claude_live else "not_available"

    codex = provider_data(
        "codex", collect("codex", [codex_home / "sessions", codex_home / "archived_sessions"])
    )
    rollout = latest_codex_rollout(codex_home)
    codex_live = codex_live_from_rollout(rollout) if rollout else {}
    if codex_live:
        codex["live"] = codex_live
    codex["live_source"] = str(rollout) if rollout else "not_available"
    data = {"claude": claude, "codex": codex}

    for provider in data.values():
        for key, rate in ((provider.get("live") or {}).get("rate_limits") or {}).items():
            if rate:
                rate["label"] = window_label(key, rate)
                rate["resets"] = short_time(rate.get("resets_at"))

    if args.kv:
        # Flat key=value lines for the Lua HUD (Lua has no JSON parser).
        def flatten(prefix: str, value: Any) -> None:
            if isinstance(value, dict):
                for k, v in value.items():
                    flatten(f"{prefix}.{k}" if prefix else k, v)
            elif value is not None:
                print(f"{prefix}={value}")
        flatten("", data)
        print(f"updated={NOW.strftime('%H:%M')}")
        return 0

    if args.json:
        print(json.dumps(data, indent=2))
        return 0

    print("${color #DCE7EB}CONKY MANAGER${color}  ${alignr}${color #6ED7F3}AI USAGE${color}")
    print("${color #36464D}${hr 1}${color}")
    print("${color #718087}LOCAL TOKEN ACTIVITY  ·  ROLLING WINDOWS${color}\n")
    print_card("✺  CLAUDE CODE", "claude", "#F0B35A", claude)
    print("")
    print_card("⌘  CODEX", "codex", "#36D9FF", codex)
    print("\n${color #718087}LOCAL LOG ESTIMATES  ·  QUOTA LIMITS ARE OPTIONAL${color}")
    print("${color #36464D}${hr 1}${color}")
    print(f"${{color #52636A}}Updated {NOW.strftime('%H:%M')} local time  ·  refresh 60s  ·  no network${{color}}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
