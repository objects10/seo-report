"""API keys for the optional modules. Every module that needs a key is skipped when the key is missing.

Lookup order for each name: environment variable → ~/.config/seo-report/keys.env (KEY=value lines)
→ ~/.claude/settings.json → env. DataForSEO also falls back to the dataforseo MCP server config in
~/.claude.json. Keys are passed to curl on stdin by the API clients, never as process arguments.

  GEMINI_API_KEY             Gemini (free tier is enough)
  OPENAI_API_KEY             ChatGPT
  SEO_REPORT_ANTHROPIC_KEY   Claude. Deliberately NOT ANTHROPIC_API_KEY: Claude Code would use that
                             key for its own sessions instead of the user's subscription.
  DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD   (DATAFORSEO_USERNAME is accepted too)
"""
from __future__ import annotations

import json
import os

KEYS_FILE = os.path.expanduser("~/.config/seo-report/keys.env")


def _keys_file() -> dict:
    out = {}
    if os.path.exists(KEYS_FILE):
        for line in open(KEYS_FILE):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                out[k.strip().removeprefix("export ").strip()] = v.strip().strip("'\"")
    return out


def _claude_settings() -> dict:
    try:
        return json.load(open(os.path.expanduser("~/.claude/settings.json"))).get("env") or {}
    except (OSError, ValueError):
        return {}


def get(name: str) -> str | None:
    return os.environ.get(name) or _keys_file().get(name) or _claude_settings().get(name) or None


def require(name: str) -> str:
    key = get(name)
    if not key:
        raise RuntimeError(f"missing {name} (environment, {KEYS_FILE} or ~/.claude/settings.json → env)")
    return key


def dataforseo() -> tuple[str, str] | None:
    login = get("DATAFORSEO_LOGIN") or get("DATAFORSEO_USERNAME")
    password = get("DATAFORSEO_PASSWORD")
    if login and password:
        return login, password
    try:
        env = json.load(open(os.path.expanduser("~/.claude.json")))["mcpServers"]["dataforseo"]["env"]
        return env["DATAFORSEO_USERNAME"], env["DATAFORSEO_PASSWORD"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
