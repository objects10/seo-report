"""Minimal Anthropic Messages API client (direct, not through DataForSEO), with web search.

The key is SEO_REPORT_ANTHROPIC_KEY (see keys.py). Do NOT store it as ANTHROPIC_API_KEY in the Claude
Code settings: Claude Code would use it for its own sessions instead of the user's subscription. It is
passed to curl on stdin so it never shows up in the process arguments. Billed per call (tokens +
$0.01/search): the exact cost is in console.anthropic.com → Usage; here we keep tokens and searches.

ask() returns the answer in the same shape as DataForSEO LLM Responses (items → sections → text +
annotations), so ai_check.py classifies every engine the same way.
"""
from __future__ import annotations

import json
import subprocess
import time

import keys

API = "https://api.anthropic.com/v1/messages"
KEY = "SEO_REPORT_ANTHROPIC_KEY"
_unsupported_countries: set[str] = set()


def _post(body: dict) -> dict:
    config = (f'header = "x-api-key: {keys.require(KEY)}"\nheader = "anthropic-version: 2023-06-01"\n'
              'header = "Content-Type: application/json"\n')
    args = ["curl", "-sS", "--max-time", "300", "-X", "POST", "--data-binary", json.dumps(body), "-K", "-", API]
    out = subprocess.run(args, input=config, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def ask(question: str, model: str, country: str | None = None, retries: int = 4) -> dict:
    # The search must always happen, as with ChatGPT and Gemini (the app searches on recommendations).
    # Newer models don't accept tool_choice any/tool, so we ask for it in the system prompt.
    # web_search_20250305, not _20260209: the newer version filters results, but the answer comes back
    # without citations (tested 2026-12-14), and without them "named" can't be told apart from "source".
    tool = {"type": "web_search_20250305", "name": "web_search", "max_uses": 5}
    if country and country.upper() not in _unsupported_countries:
        tool["user_location"] = {"type": "approximate", "country": country.upper()}
    body = {"model": model, "max_tokens": 4000,
            "system": "Search the web before answering so the information is current.",
            "messages": [{"role": "user", "content": question}],
            "tools": [tool]}
    messages = body["messages"]
    usage = {"input_tokens": 0, "output_tokens": 0, "web_search_requests": 0}
    texts, annotations, queries = [], [], []
    for _ in range(4):  # pause_turn: the server paused a long search; continue from the same point
        for attempt in range(retries):
            res = _post(body)
            err = res.get("error")
            if not err:
                break
            # Some countries are rejected ("Country code XX is not supported"): drop the location and retry.
            if "user_location" in tool and "country" in (err.get("message") or "").lower():
                _unsupported_countries.add(tool.pop("user_location")["country"])
                continue
            if attempt < retries - 1 and err.get("type") in ("rate_limit_error", "overloaded_error", "api_error"):
                time.sleep(20 * (attempt + 1))
                continue
            raise RuntimeError(f"{err.get('type')} {err.get('message', '')[:200]}")
        u = res.get("usage") or {}
        usage["input_tokens"] += (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
        usage["output_tokens"] += u.get("output_tokens") or 0
        usage["web_search_requests"] += (u.get("server_tool_use") or {}).get("web_search_requests") or 0
        for block in res.get("content") or []:
            if block.get("type") == "server_tool_use" and block.get("name") == "web_search":
                q = (block.get("input") or {}).get("query")
                if q:
                    queries.append(q)
            elif block.get("type") == "text":
                texts.append(block.get("text") or "")
                annotations += [{"title": c.get("title"), "url": c.get("url")}
                                for c in block.get("citations") or [] if c.get("url")]
        if res.get("stop_reason") != "pause_turn":
            break
        messages = messages + [{"role": "assistant", "content": res["content"]}]
        body = {**body, "messages": messages}
    return {
        "model_name": res.get("model") or model,
        "money_spent": None,  # see console.anthropic.com → Usage
        "input_tokens": usage["input_tokens"],
        "output_tokens": usage["output_tokens"],
        "web_search_calls": usage["web_search_requests"],
        "web_search": True,
        "fan_out_queries": list(dict.fromkeys(queries)),
        "status": res.get("stop_reason"),
        "items": [{"type": "message", "sections": [{"type": "text", "text": "".join(texts),
                                                    "annotations": annotations}]}],
    }
