"""Minimal Gemini API client (direct, not through DataForSEO), with Google Search grounding.

The key (GEMINI_API_KEY, see keys.py) is passed to curl on stdin so it never shows up in the process
arguments. The free tier costs nothing but has per-minute and per-day limits: on 429 we wait as long
as the server asks and retry.

ask() returns the answer in the same shape as DataForSEO LLM Responses (items → sections → text +
annotations), so ai_check.py classifies every engine the same way.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import keys

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
KEY = "GEMINI_API_KEY"
_resolved: dict[str, str] = {}


def _post(url: str, body: dict) -> dict:
    config = f'header = "x-goog-api-key: {keys.require(KEY)}"\nheader = "Content-Type: application/json"\n'
    args = ["curl", "-sS", "--max-time", "180", "-X", "POST", "--data-binary", json.dumps(body), "-K", "-", url]
    out = subprocess.run(args, input=config, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def _resolve(url: str) -> str:
    """Sources arrive as redirects through vertexaisearch.cloud.google.com; look up the real address (free)."""
    if "grounding-api-redirect" not in url:
        return url
    if url not in _resolved:
        r = subprocess.run(["curl", "-sS", "-o", "/dev/null", "--max-time", "15", "-w", "%{redirect_url}", url],
                           capture_output=True, text=True)
        _resolved[url] = r.stdout.strip() or url
    return _resolved[url]


SYSTEM = [
    "Search the web before answering so the information is current.",
    # Even with the line above, ~1 in 3 answers comes back without a search; retry with a firmer one.
    "You must use Google Search before answering and base the answer on the results you find.",
]


def _call(question: str, model: str, system: str, retries: int) -> dict:
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": question}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {"maxOutputTokens": 2500}}
    for attempt in range(retries):
        res = _post(API.format(model=model), body)
        err = res.get("error")
        if not err:
            return res
        if err.get("code") in (429, 500, 503) and attempt < retries - 1:
            delay = 30
            for d in err.get("details") or []:
                m = re.match(r"(\d+)", str(d.get("retryDelay") or ""))
                delay = int(m.group(1)) + 2 if m else delay
            time.sleep(min(delay, 120))
            continue
        raise RuntimeError(f"{err.get('code')} {err.get('status')} {err.get('message', '')[:200]}")


def ask(question: str, model: str, country: str | None = None, retries: int = 6, search_attempts: int = 3) -> dict:
    # The Gemini app searches on recommendation questions, so we want grounded answers: if the model
    # answers from memory, ask again (free), at most search_attempts times. The API has no location
    # parameter; the market comes from the language and wording of the question.
    for attempt in range(search_attempts):
        res = _call(question, model, SYSTEM[min(attempt, len(SYSTEM) - 1)], retries)
        meta = ((res.get("candidates") or [{}])[0]).get("groundingMetadata") or {}
        if meta.get("webSearchQueries") or meta.get("groundingChunks"):
            break
    res["_search_attempts"] = attempt + 1

    cand = (res.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or [])
    meta = cand.get("groundingMetadata") or {}
    webs = [ch.get("web") or {} for ch in meta.get("groundingChunks") or []]
    webs = [w for w in webs if w.get("uri")]
    with ThreadPoolExecutor(max_workers=8) as pool:  # 10–15 redirects per answer: resolve them in parallel
        direct = list(pool.map(_resolve, [w["uri"] for w in webs]))
    annotations = [{"title": w.get("title"), "url": w["uri"], "direct_url": d} for w, d in zip(webs, direct)]
    usage = res.get("usageMetadata") or {}
    return {
        "model_name": res.get("modelVersion") or model,
        "money_spent": 0,
        "input_tokens": usage.get("promptTokenCount"),
        "output_tokens": usage.get("candidatesTokenCount"),
        "web_search": True,
        "fan_out_queries": meta.get("webSearchQueries") or [],
        "finish_reason": cand.get("finishReason"),
        "search_attempts": res.get("_search_attempts"),
        "items": [{"type": "message", "sections": [{"type": "text", "text": text, "annotations": annotations}]}],
    }
