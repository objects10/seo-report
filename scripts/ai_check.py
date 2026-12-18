"""Checks whether AI assistants (ChatGPT, Claude, Gemini) name or cite a site and the things it tracks.

Default engines: Gemini through its own API (free tier, Google Search grounding), ChatGPT through the
OpenAI API (paid) and Claude through the Anthropic API (paid). Engines whose key is missing are skipped
(see keys.py). On request, the same assistants plus Perplexity through DataForSEO AI Optimization (paid).

Usage:
  python3 -I ai_check.py <domain> <out-dir> --questions ai-prompts.txt
         [--entities tracked-entities.txt] [--country US] [--engines ...] [--model engine=model]
         [--runs 5] [--runs-rotating 3] [--paid-runs 2] [--paid-questions f01,f03]
         [--max-cost 2] [--estimate] [--prev <previous report folder>]

ai-prompts.txt: one prompt per line, "id | intent | prompt". Ids starting with "r" are the ROTATING set
(changes monthly); the rest are the FIXED set (never edited or removed). Settings live in comments:
  # version: v1
  # paid: f01,f03               — which prompts the paid engines run on
  # brand: acme tools, acmetools — how people write the site's name (the domain is added automatically)
  # competitors: rival.com, other.io=Other IO;otherio
    (after "=" the exact terms, separated by ";", for competitors whose name is a common phrase)
--brand / --competitor add to these settings; --paid-questions replaces "# paid:".

tracked-entities.txt (optional): "Name | term1, term2" per line. Without terms the name is searched.
Use it for anything whose presence in answers matters: products, listed businesses, authors, locations.
For names that are common phrases, give the domain as the term. Matching is on whole words, accent-blind.

Runs: fixed set × --runs, rotating set × --runs-rotating (free engines); paid engines only on the
"paid" prompts, × --paid-runs. Answers vary between runs, so we report how often the site is named
(5/5, 2/5...), not a score. For each answer the site is:
  - "named": it appears in the answer text (in the recommendation), not only as a source below it;
  - "source": it is cited as a source (link/card) without being named in the text;
  - "indirect": a page about it is cited (the URL path contains its name, e.g. a press release);
  - "absent".
All raw answers go into one file, <out>/ai_answers.json (key "engine/id_run"), saved after each answer,
and are not requested again on a repeated run.

Measured costs (2026-12-14): Gemini direct $0; ChatGPT gpt-5.5 ~$0.05/prompt; Claude Sonnet 5.5
~$0.10–0.13/prompt; through DataForSEO: chat_gpt ~$0.085, claude ~$0.055, gemini ~$0.035,
perplexity ~$0.007. The exact OpenAI and Anthropic cost is in their consoles (Usage).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(__file__))
import anthropic_api  # noqa: E402
import dfs  # noqa: E402
import gemini  # noqa: E402
import keys  # noqa: E402
import openai_api  # noqa: E402

ENGINES = {
    # engine: (default model, estimated price / call, client module or None = DataForSEO)
    "gemini_direct": ("gemini-flash-latest", 0.0, gemini),  # Gemini API direct, free tier
    # ~17k tokens in, ~900 out, 2 searches. A mini model is ~3× cheaper but answers far worse than the app.
    "chatgpt_direct": ("gpt-5.5", 0.05, openai_api),
    # ~31k tokens in, ~1,500 out, 2 searches. Sonnet = the default model in claude.ai.
    "claude_direct": ("claude-sonnet-5-5", 0.12, anthropic_api),
    # Through DataForSEO, only on request.
    "chat_gpt": ("gpt-5.5", 0.085, None),
    "claude": ("claude-sonnet-5-5", 0.055, None),
    "gemini": ("gemini-3.8-flash", 0.035, None),
    "perplexity": ("sonar", 0.007, None),
}
DEFAULT_ENGINES = "gemini_direct,chatgpt_direct,claude_direct"
LABEL = {"gemini_direct": "Gemini", "chatgpt_direct": "ChatGPT", "claude_direct": "Claude",
         "chat_gpt": "ChatGPT (DFS)", "claude": "Claude (DFS)", "gemini": "Gemini (DFS)", "perplexity": "Perplexity"}
CITE_SPAN = re.compile(r"\(\s*\[[^\]]*\]\([^)]*\)\s*\)")  # "([site.com](url))" = source, not a mention
MD_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)[^)]*\)")
URL = re.compile(r"https?://[^\s)\]>\"']+")


def bare(domain: str) -> str:
    d = domain.lower().replace("https://", "").replace("http://", "").split("/")[0]
    return d[4:] if d.startswith("www.") else d


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", fold(s))


def words(s: str) -> str:
    """Accent-free text with one space between words, for whole-word matching."""
    return " " + " ".join(re.findall(r"[a-z0-9]+", fold(s))) + " "


def has_key(engine: str) -> bool:
    module = ENGINES[engine][2]
    return keys.get(module.KEY) is not None if module else dfs.available()


def read_questions(path: str) -> tuple[str, list[dict], dict]:
    version, qs, conf = "v?", [], {}
    for line in open(path):
        line = line.strip()
        if line.startswith("#"):
            m = re.match(r"#\s*(version|paid|brand|competitors):\s*(.+)", line)
            if m and m.group(1) == "version":
                version = m.group(2).strip()
            elif m:
                conf[m.group(1)] = [x.strip() for x in m.group(2).split(",") if x.strip()]
            continue
        if line:
            qid, intent, text = [p.strip() for p in line.split("|", 2)]
            qs.append({"id": qid, "intent": intent, "text": text, "set": "rotating" if qid.startswith("r") else "fixed"})
    return version, qs, conf


def read_entities(path: str | None) -> dict[str, list[str]]:
    entities = {}
    for line in open(path) if path else []:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, terms = line.partition("|")
        ts = [t.strip() for t in terms.split(",") if t.strip()] or [name.strip()]
        entities[name.strip()] = sorted({words(t) for t in ts if words(t).strip()})
    return entities


def answer_parts(res: dict) -> tuple[str, list[str]]:
    texts, urls = [], []
    for item in res.get("items") or []:
        if item.get("type") != "message":
            continue
        for s in item.get("sections") or []:
            texts.append(s.get("text") or "")
            for a in s.get("annotations") or []:
                u = a.get("direct_url") or a.get("url")
                if u:
                    urls.append(u)
    text = "".join(texts)
    urls += [m.group(2) for m in MD_LINK.finditer(text)]
    return text, urls


def prose(text: str) -> str:
    """The answer text without source-style citations and URLs (link labels stay)."""
    p = CITE_SPAN.sub(" ", text)
    p = MD_LINK.sub(lambda m: m.group(1), p)
    return URL.sub(" ", p)


def mentioned(text: str, terms: list[str]) -> bool:
    n = norm(prose(text))
    return any(t and t in n for t in terms)


def classify(text: str, urls: list[str], domain: str, terms: list[str]) -> tuple[str, list[str], list[str]]:
    own = sorted({u.split("?")[0] for u in urls if bare(u) == domain or bare(u).endswith("." + domain)})
    slug = norm(domain.split(".")[0])
    about = sorted({u.split("?")[0] for u in urls if u.split("?")[0] not in own and slug in norm(urlparse(u).path)})
    if mentioned(text, terms):
        return "named", own, about
    if own:
        return "source", own, about
    if about:
        return "indirect", own, about
    return "absent", own, about


def ask(engine: str, model: str, country: str | None, question: str) -> tuple[dict, float]:
    """Returns (result in DataForSEO shape, cost in $; estimated for the direct APIs)."""
    module = ENGINES[engine][2]
    if module:
        return module.ask(question, model, country), ENGINES[engine][1]
    task = {"user_prompt": question, "model_name": model, "web_search": True, "max_output_tokens": 1500}
    if country and engine == "chat_gpt":
        task["web_search_country_iso_code"] = country.upper()
    res = dfs.call("POST", f"/v3/ai_optimization/{engine}/llm_responses/live", [task])
    t = (res.get("tasks") or [{}])[0]
    if t.get("status_code") != 20000 or not t.get("result"):
        raise RuntimeError(f"{t.get('status_code')} {t.get('status_message')} (cost ${t.get('cost') or 0})")
    return t["result"][0], t.get("cost") or 0.0


def summarize(cells: list[dict]) -> dict:
    cs = [c for c in cells if c["runs"]]
    return {
        "answers": sum(c["runs"] for c in cs),
        "named": sum(c["named"] for c in cs),
        "source_only": sum(c["source_only"] for c in cs),
        "indirect": sum(c["indirect"] for c in cs),
        "questions": len(cs),
        "questions_named_every_run": sum(1 for c in cs if c["named"] == c["runs"]),
        "questions_named_never": sum(1 for c in cs if c["named"] == 0),
        "answers_with_tracked_entity": sum(c["with_entity"] for c in cs),
        "answers_without_search": sum(1 for c in cs for d in c["details"] if not d["searched"]),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("domain")
    p.add_argument("out_dir")
    p.add_argument("--questions", required=True)
    p.add_argument("--entities", help="tracked-entities.txt: names whose presence in answers is counted")
    p.add_argument("--country", help="ISO 3166 alpha-2 code (US, GB, DE...) for the engines that accept one")
    p.add_argument("--brand", action="append", default=[])
    p.add_argument("--competitor", action="append", default=[])
    p.add_argument("--engines", default=DEFAULT_ENGINES)
    p.add_argument("--model", action="append", default=[], help="engine=model, overrides the default model")
    p.add_argument("--runs", type=int, default=5, help="runs per fixed prompt (free engines)")
    p.add_argument("--runs-rotating", type=int, default=3)
    p.add_argument("--paid-runs", type=int, default=2)
    p.add_argument("--paid-questions", help='ids; "all" = every prompt; default: "# paid:" in the file')
    p.add_argument("--max-cost", type=float, default=2.0)
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--gemini-workers", type=int, default=3,
                   help="parallel Gemini calls (free tier: at the limit the script waits and retries)")
    p.add_argument("--estimate", action="store_true")
    p.add_argument("--prev")
    args = p.parse_args()

    domain = bare(args.domain)
    os.makedirs(args.out_dir, exist_ok=True)
    models = {e: ENGINES[e][0] for e in ENGINES}
    for m in args.model:
        e, _, model = m.partition("=")
        if e not in ENGINES or not model:
            sys.exit(f"--model {m}: expected engine=model, engine one of {', '.join(ENGINES)}")
        models[e] = model
    requested = [e.strip() for e in args.engines.split(",") if e.strip()]
    unknown = [e for e in requested if e not in ENGINES]
    if unknown:
        sys.exit(f"unknown engines: {unknown}; available: {', '.join(ENGINES)}")
    skipped = [e for e in requested if not has_key(e)]
    engines = [e for e in requested if e not in skipped]
    for e in skipped:
        print(f"  {LABEL[e]}: no API key, skipped")
    if not engines:
        sys.exit("No engine has an API key; the AI visibility module is skipped. See SETUP.md.")

    version, questions, conf = read_questions(args.questions)
    entities = read_entities(args.entities)
    raw_path = os.path.join(args.out_dir, "ai_answers.json")
    raw = json.load(open(raw_path)) if os.path.exists(raw_path) else {}
    lock = threading.Lock()
    paid_spec = args.paid_questions or ",".join(conf.get("paid", []))
    paid_ids = {q["id"] for q in questions} if paid_spec == "all" else set(filter(None, paid_spec.split(",")))

    def runs_for(e: str, q: dict) -> int:
        if ENGINES[e][1] > 0:
            return args.paid_runs if q["id"] in paid_ids else 0
        return args.runs_rotating if q["set"] == "rotating" else args.runs

    jobs = [(e, q, r) for e in engines for q in questions for r in range(1, runs_for(e, q) + 1)]
    todo = [j for j in jobs if f"{j[0]}/{j[1]['id']}_{j[2]}" not in raw]
    estimate = sum(ENGINES[e][1] for e, _, _ in todo)
    n_fixed = sum(q["set"] == "fixed" for q in questions)
    print(f"{n_fixed} fixed prompts × {args.runs} + {len(questions) - n_fixed} rotating × {args.runs_rotating} "
          f"(free engines); paid: {len(paid_ids)} prompts × {args.paid_runs}. {len(jobs)} calls in total, "
          f"{len(todo)} to send now, estimated cost ${estimate:.2f} (cap ${args.max_cost:.2f})")
    for e in engines:
        n = sum(1 for j in todo if j[0] == e)
        print(f"  {LABEL[e]:<13} {models[e]:<20} {n:>4} calls  ~${n * ENGINES[e][1]:.2f}")
    if args.estimate:
        return
    if estimate > args.max_cost:
        sys.exit("The estimated cost exceeds the cap. Raise --max-cost only with the user's consent.")

    spent, errors, done = 0.0, [], 0

    def save(job, fut):
        nonlocal spent, done
        e, q, r = job
        try:
            res, cost = fut.result()
            spent += cost
            with lock:  # saved after every answer, so an interrupted run never pays twice
                raw[f"{e}/{q['id']}_{r}"] = res
                json.dump(raw, open(raw_path + ".tmp", "w"), ensure_ascii=False)
                os.replace(raw_path + ".tmp", raw_path)
        except Exception as ex:  # noqa: BLE001
            errors.append(f"{e} {q['id']} #{r}: {ex}")
        done += 1
        if done % 20 == 0:
            print(f"  {done}/{len(todo)} done, ~${spent:.2f}", flush=True)

    # Gemini direct has a per-minute limit (free tier), so it gets its own smaller pool.
    with ThreadPoolExecutor(max_workers=args.workers) as pool, \
            ThreadPoolExecutor(max_workers=args.gemini_workers) as gem_pool:
        futures = {(gem_pool if e == "gemini_direct" else pool).submit(ask, e, models[e], args.country,
                                                                       q["text"]): (e, q, r) for e, q, r in todo}
        for f in as_completed(futures):
            save(futures[f], f)

    terms = sorted({norm(t) for t in args.brand + conf.get("brand", []) + [domain, domain.split(".")[0]] if norm(t)})
    comp = {}
    for c in args.competitor + conf.get("competitors", []):
        d, _, custom = c.partition("=")
        names = custom.split(";") if custom else [bare(d), bare(d).split(".")[0]]
        comp[bare(d)] = sorted({norm(n) for n in names if norm(n)})

    cells, cited_domains, comp_counts, fan_out = {}, Counter(), defaultdict(Counter), Counter()
    entity_counts = defaultdict(Counter)
    total_cost = 0.0
    max_runs = max([args.runs, args.runs_rotating, args.paid_runs])
    for e in engines:
        for q in questions:
            runs = []
            for r in range(1, max_runs + 1):
                res = raw.get(f"{e}/{q['id']}_{r}")
                if res is None:
                    continue
                total_cost += res.get("money_spent") or (ENGINES[e][1] if e.endswith("_direct") else 0)
                text, urls = answer_parts(res)
                status, own, about = classify(text, urls, domain, terms)
                doms = sorted({bare(u) for u in urls if bare(u) != domain})
                cited_domains.update(doms)
                named_comp = []
                for c, cterms in comp.items():
                    n, s = mentioned(text, cterms), c in doms
                    comp_counts[c]["named"] += n
                    comp_counts[c]["source"] += s and not n
                    if n:
                        named_comp.append(c)
                w = words(prose(text))
                named_ent = sorted(b for b, ts in entities.items() if any(t in w for t in ts))
                for b in named_ent:
                    entity_counts[b][e] += 1
                fan_out.update(res.get("fan_out_queries") or [])
                runs.append({"run": r, "model": res.get("model_name"), "status": status,
                             "searched": bool(urls or res.get("fan_out_queries")), "own_urls": own,
                             "about_urls": about, "cited_domains": doms, "competitors_named": named_comp,
                             "entities_named": named_ent})
            st = Counter(x["status"] for x in runs)
            cells[f"{e}|{q['id']}"] = {"engine": e, "question": q["id"], "set": q["set"], "intent": q["intent"],
                                       "runs": len(runs), "named": st["named"], "source_only": st["source"],
                                       "indirect": st["indirect"], "absent": st["absent"],
                                       "with_entity": sum(1 for x in runs if x["entities_named"]),
                                       "details": runs}

    def by(key: str) -> dict:
        return {e: {v: summarize([c for c in cells.values() if c["engine"] == e and c[key] == v])
                    for v in sorted({q[key] for q in questions})} for e in engines}

    out = {
        "domain": domain, "country": args.country, "questions_version": version, "questions": questions,
        "runs": {"fixed": args.runs, "rotating": args.runs_rotating, "paid": args.paid_runs},
        "paid_questions": sorted(paid_ids),
        "engines": {e: models[e] for e in engines}, "engines_skipped_no_key": skipped, "brand_terms": terms,
        "cost_usd_estimated": round(total_cost, 4), "errors": errors,
        "per_engine": {e: summarize([c for c in cells.values() if c["engine"] == e]) for e in engines},
        "per_set": by("set"), "per_intent": by("intent"), "cells": cells,
        "competitors": {c: dict(v) for c, v in comp_counts.items()},
        "entities_named": {b: dict(v) for b, v in sorted(entity_counts.items(), key=lambda x: -sum(x[1].values()))},
        "top_cited_domains": cited_domains.most_common(30),
        "fan_out_queries": fan_out.most_common(60),
    }
    if args.prev and os.path.exists(os.path.join(args.prev, "ai.json")):
        prev = json.load(open(os.path.join(args.prev, "ai.json")))
        vs = {"per_engine_before": prev.get("per_engine"), "per_set_before": prev.get("per_set")}
        if prev.get("questions_version") != version:
            vs["note"] = (f"prompt list changed ({prev.get('questions_version')} → {version}); "
                          "compare only the prompts both runs share (the fixed set)")
        vs["changes"] = [
            {"cell": k, "before": f"named {pc['named']}/{pc['runs']}, source {pc['source_only']}",
             "now": f"named {c['named']}/{c['runs']}, source {c['source_only']}"}
            for k, c in cells.items()
            if (pc := prev.get("cells", {}).get(k)) and pc["runs"] and c["runs"]
            and (pc["named"], pc["source_only"]) != (c["named"], c["source_only"])]
        out["vs_prev"] = vs
    json.dump(out, open(os.path.join(args.out_dir, "ai.json"), "w"), ensure_ascii=False, indent=1)

    print(f"\nEstimated cost ${total_cost:.2f} (exact: OpenAI/Anthropic consoles). Errors: {len(errors)}")
    for e, s in out["per_engine"].items():
        print(f"  {LABEL[e]:<13} named {s['named']}/{s['answers']}, source only {s['source_only']}, "
              f"indirect {s['indirect']}; with a tracked entity: {s['answers_with_tracked_entity']}; "
              f"without web search: {s['answers_without_search']}")
    for line in errors[:10]:
        print("  error:", line)


if __name__ == "__main__":
    main()
