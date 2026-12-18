"""Checks a domain in DataForSEO: search volumes, positions on the target keywords, what Labs sees, backlinks.

Usage:
  python3 -I dfs_check.py <domain> <out-dir> --keywords keywords.txt
         [--location 2840] [--language en] [--max-cost 0.30] [--estimate]

  keywords.txt: one keyword per line (# = comment). Keep the SAME list from one month to the next,
  otherwise positions can't be compared.
  --location: DataForSEO location code (2840 US, 2826 UK, 2124 Canada, 2036 Australia, 2276 Germany,
  2250 France, 2724 Spain, 2380 Italy, 2528 Netherlands, 2642 Romania; full list:
  GET /v3/serp/google/locations). --language: language code of the market (en, de, fr...).
  --estimate: only prints the estimated cost, sends nothing.

Positions use the standard queue (cheap, but ~5 min, up to 45): the script posts the tasks and waits
for the results, so run it in the background. If it's interrupted, run it again: it resumes the tasks
from <out>/dfs_tasks.json without paying again.

Writes <out>/dfs.json. Prices (standard queue, November 2026): SERP $0.0006 / 10 results, Google Ads
search volume ~$0.075 / request, Labs ranked keywords $0.012 + $0.00012 / result, Backlinks summary
~$0.02 (only if the account has Backlinks enabled).
"""
from __future__ import annotations
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import dfs  # noqa: E402

SERP_DEPTH = 100
SERP_PRICE = 0.0006 * SERP_DEPTH / 10
VOLUME_PRICE = 0.075
LABS_PRICE = 0.012 + 0.00012 * 100
BACKLINKS_PRICE = 0.02


def bare(domain: str) -> str:
    d = domain.lower().replace("https://", "").replace("http://", "").strip("/")
    return d[4:] if d.startswith("www.") else d


def first_result(res: dict) -> tuple[dict | None, str]:
    task = (res.get("tasks") or [{}])[0]
    if task.get("status_code") != 20000:
        return None, f"{task.get('status_code')} {task.get('status_message')}"
    return (task.get("result") or [None])[0], ""


def serp_summary(result: dict, domain: str) -> dict:
    organic = [i for i in result.get("items") or [] if i.get("type") == "organic"]
    mine = [{"position": i["rank_group"], "url": i["url"]} for i in organic
            if bare(i.get("domain", "")) == domain or bare(i.get("domain", "")).endswith("." + domain)]
    return {
        "position": mine[0]["position"] if mine else None,
        "urls": mine,
        "top10": [{"position": i["rank_group"], "domain": i.get("domain"), "url": i.get("url"),
                   "title": i.get("title")} for i in organic[:10]],
        "checked": len(organic),
        "serp_features": sorted({i.get("type") for i in result.get("items") or [] if i.get("type") != "organic"}),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("domain")
    p.add_argument("out_dir")
    p.add_argument("--keywords", required=True)
    p.add_argument("--location", type=int, default=2840)
    p.add_argument("--language", default="en")
    p.add_argument("--max-cost", type=float, default=0.30)
    p.add_argument("--estimate", action="store_true")
    p.add_argument("--timeout-min", type=int, default=45)
    args = p.parse_args()

    domain = bare(args.domain)
    keywords = [k.strip() for k in open(args.keywords) if k.strip() and not k.startswith("#")]
    os.makedirs(args.out_dir, exist_ok=True)
    tasks_path = os.path.join(args.out_dir, "dfs_tasks.json")
    out_path = os.path.join(args.out_dir, "dfs.json")
    saved = json.load(open(tasks_path)) if os.path.exists(tasks_path) else {}
    out = json.load(open(out_path)) if os.path.exists(out_path) else {
        "domain": domain, "location": args.location, "language": args.language,
        "date": time.strftime("%Y-%m-%d"), "keywords": {}, "cost": 0.0}

    todo_serp = [k for k in keywords if k not in saved.get("serp", {})]
    estimate = (len(todo_serp) * SERP_PRICE
                + (VOLUME_PRICE if "volumes" not in out else 0)
                + (LABS_PRICE if "ranked_keywords" not in out else 0)
                + (BACKLINKS_PRICE if "backlinks" not in out else 0))
    print(f"{len(keywords)} keywords ({len(todo_serp)} to send), location {args.location}/{args.language} "
          f"→ estimated cost ${estimate:.3f}")
    if not dfs.available():
        sys.exit("No DataForSEO credentials; the DataForSEO module is skipped. See SETUP.md.")
    if args.estimate:
        return
    if estimate > args.max_cost:
        sys.exit(f"Stopped: the estimate exceeds the ${args.max_cost} cap.")

    loc = {"location_code": args.location, "language_code": args.language}

    def spend(res: dict):
        out["cost"] = round(out["cost"] + (res.get("cost") or 0), 5)

    # 1. Positions — posted first, so they get processed while we do the rest.
    if todo_serp:
        res = dfs.call("POST", "/v3/serp/google/organic/task_post",
                       [{"keyword": k, "depth": SERP_DEPTH, **loc} for k in todo_serp])
        spend(res)
        saved.setdefault("serp", {})
        for t in res.get("tasks", []):
            k = (t.get("data") or {}).get("keyword")
            if t.get("status_code") == 20100 and k:
                saved["serp"][k] = t["id"]
            else:
                print("POST ERROR:", k, t.get("status_message"))
        json.dump(saved, open(tasks_path, "w"), ensure_ascii=False, indent=1)

    # 2. Search volumes (Google Ads, last 12 months).
    if "volumes" not in out:
        res = dfs.call("POST", "/v3/keywords_data/google_ads/search_volume/live", [{"keywords": keywords, **loc}])
        spend(res)
        task = (res.get("tasks") or [{}])[0]
        out["volumes"] = {r["keyword"]: {"volume": r.get("search_volume"), "competition": r.get("competition"),
                                         "cpc": r.get("cpc"),
                                         "monthly": {f"{m['year']}-{m['month']:02d}": m["search_volume"]
                                                     for m in r.get("monthly_searches") or []}}
                          for r in task.get("result") or []}

    # 3. Which keywords DataForSEO Labs sees for the domain (empty for new domains).
    if "ranked_keywords" not in out:
        res = dfs.call("POST", "/v3/dataforseo_labs/google/ranked_keywords/live",
                       [{"target": domain, "limit": 100, "order_by": ["keyword_data.keyword_info.search_volume,desc"],
                         **loc}])
        spend(res)
        r, err = first_result(res)
        items = (r or {}).get("items") or []
        out["ranked_keywords"] = {
            "total": (r or {}).get("total_count", 0), "error": err,
            "metrics": ((r or {}).get("metrics") or {}).get("organic"),
            "items": [{"keyword": i["keyword_data"]["keyword"],
                       "volume": (i["keyword_data"].get("keyword_info") or {}).get("search_volume"),
                       "position": i["ranked_serp_element"]["serp_item"].get("rank_group"),
                       "url": i["ranked_serp_element"]["serp_item"].get("url")} for i in items]}

    # 4. Backlinks (needs the Backlinks subscription; if missing, record it and move on).
    if "backlinks" not in out:
        res = dfs.call("POST", "/v3/backlinks/summary/live", [{"target": domain, "include_subdomains": True}])
        spend(res)
        r, err = first_result(res)
        keep = ("rank", "backlinks", "referring_domains", "referring_main_domains", "referring_ips",
                "broken_backlinks", "broken_pages", "backlinks_spam_score", "crawled_pages")
        out["backlinks"] = {"error": err, **{k: (r or {}).get(k) for k in keep}}
        if not err and r:
            res = dfs.call("POST", "/v3/backlinks/referring_domains/live",
                           [{"target": domain, "limit": 50, "order_by": ["rank,desc"]}])
            spend(res)
            rd, _ = first_result(res)
            out["backlinks"]["top_referring"] = [{"domain": i.get("domain"), "rank": i.get("rank"),
                                                  "backlinks": i.get("backlinks")}
                                                 for i in (rd or {}).get("items") or []]
    json.dump(out, open(out_path, "w"), ensure_ascii=False, indent=1)

    # 5. Wait for the positions (downloading them is free).
    pending = {k: tid for k, tid in saved.get("serp", {}).items() if k not in out["keywords"]}
    deadline = time.time() + args.timeout_min * 60
    while pending and time.time() < deadline:
        for k, tid in list(pending.items()):
            res = dfs.call("GET", f"/v3/serp/google/organic/task_get/regular/{tid}")
            r, err = first_result(res)
            if r:
                out["keywords"][k] = serp_summary(r, domain)
                del pending[k]
            elif err and not err.startswith(("40601", "40602")):  # 4060x = still in progress
                out["keywords"][k] = {"error": err}
                del pending[k]
        json.dump(out, open(out_path, "w"), ensure_ascii=False, indent=1)
        if pending:
            print(f"waiting for {len(pending)} positions…", flush=True)
            time.sleep(60)

    print(f"total reported cost: ${out['cost']:.4f}")
    print("Labs:", out["ranked_keywords"]["total"], "keywords", out["ranked_keywords"]["error"])
    b = out["backlinks"]
    print("Backlinks:", b.get("error") or f"{b.get('referring_domains')} domains, {b.get('backlinks')} links")
    for k in keywords:
        v = (out["volumes"].get(k) or {}).get("volume")
        s = out["keywords"].get(k, {})
        pos = s.get("position") or (f"beyond {s['checked']}" if "checked" in s else s.get("error", "pending"))
        print(f"  {k:45} vol {v!s:>6}  pos {pos}")
    if pending:
        print("Not all positions arrived; run again later (you won't pay twice).")


if __name__ == "__main__":
    main()
