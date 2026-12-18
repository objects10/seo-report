"""Minimal OpenAI Responses API client (direct, not through DataForSEO), with web search.

The key (OPENAI_API_KEY, see keys.py) is passed to curl on stdin so it never shows up in the process
arguments. Billed per call (tokens + searches): the exact cost is in platform.openai.com → Usage; here
we keep the tokens and the number of searches.

ask() returns the answer in the same shape as DataForSEO LLM Responses (items → sections → text +
annotations), so ai_check.py classifies every engine the same way.
"""
from __future__ import annotations

import json
import subprocess
import time

import keys

API = "https://api.openai.com/v1/responses"
KEY = "OPENAI_API_KEY"


def _post(body: dict) -> dict:
    config = f'header = "Authorization: Bearer {keys.require(KEY)}"\nheader = "Content-Type: application/json"\n'
    args = ["curl", "-sS", "--max-time", "240", "-X", "POST", "--data-binary", json.dumps(body), "-K", "-", API]
    out = subprocess.run(args, input=config, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def ask(question: str, model: str, country: str | None = None, retries: int = 4) -> dict:
    # tool_choice=required: as with Gemini, the web search is mandatory, otherwise the model sometimes
    # answers from memory, while the ChatGPT app searches on recommendation questions.
    tool = {"type": "web_search"}
    if country:
        tool["user_location"] = {"type": "approximate", "country": country.upper()}
    body = {"model": model, "input": question, "tools": [tool], "tool_choice": "required", "max_output_tokens": 4000}
    for attempt in range(retries):
        res = _post(body)
        err = res.get("error")
        if not err:
            break
        if attempt < retries - 1 and (err.get("code") in ("rate_limit_exceeded", "server_error") or
                                      err.get("type") in ("server_error",)):
            time.sleep(20 * (attempt + 1))
            continue
        raise RuntimeError(f"{err.get('code') or err.get('type')} {err.get('message', '')[:200]}")

    texts, annotations, queries, searches = [], [], [], 0
    for item in res.get("output") or []:
        if item.get("type") == "web_search_call":
            searches += 1
            action = item.get("action") or {}
            queries += [q for q in [action.get("query")] + (action.get("queries") or []) if q]
        elif item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") == "output_text":
                    texts.append(c.get("text") or "")
                    annotations += [{"title": a.get("title"), "url": a.get("url")}
                                    for a in c.get("annotations") or [] if a.get("type") == "url_citation"]
    usage = res.get("usage") or {}
    return {
        "model_name": res.get("model") or model,
        "money_spent": None,  # see platform.openai.com → Usage
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "web_search_calls": searches,
        "web_search": True,
        "fan_out_queries": list(dict.fromkeys(queries)),
        "status": res.get("status"),
        "items": [{"type": "message", "sections": [{"type": "text", "text": "".join(texts),
                                                    "annotations": annotations}]}],
    }
