"""Unpacks Google Search Console exports and writes a summary that can be compared month to month.

Usage:
  python3 -I gsc_parse.py <out-dir> <archive.zip>... [--domain example.com] [--brand "term"]...

Recognized by the archive name:
  *Performance*         → <out>/gsc-performance/          (Search results)
  *Coverage-Drilldown*  → <out>/gsc-indexing-details/<n>/ (URL list for one reason)
  *Coverage*            → <out>/gsc-indexing/             (Indexing → Pages)
The zips made by gsc_api.py use the same names. Works with exports whose UI language is English (or
Romanian), with or without "Compare" (takes the first period = the current one). For other UI
languages, switch Search Console to English before exporting, or use gsc_api.py.

Writes <out>/gsc.json. Brand terms (--brand, plus the domain name) separate brand queries from
generic ones; matching ignores accents, case and spaces.
"""
from __future__ import annotations
import argparse
import csv
import io
import json
import os
import re
import sys
import unicodedata
import zipfile


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def num(s: str) -> float:
    s = (s or "").replace("%", "").replace(" ", "").strip()
    if not s:
        return 0.0
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


METRICS = {
    "clicks": ("click", "clicuri"),
    "impressions": ("impression", "afisari"),
    "ctr": ("ctr",),
    "position": ("position", "pozitie"),
}
FILES = {  # normalized file name → key
    "queries": ("queries", "interogari"),
    "pages": ("pages", "pagini"),
    "countries": ("countries", "tari"),
    "devices": ("devices", "dispozitive"),
    "dates": ("dates", "date"),
    "appearance": ("searchappearance", "aspectincautare", "aspectulincautare"),
    "filters": ("filters", "filtre"),
}


def read_csv(raw: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))


def table(rows: list[list[str]]) -> list[dict]:
    """First field = the dimension; for each metric take the first matching column (current period)."""
    if not rows:
        return []
    header = [norm(h) for h in rows[0]]
    cols = {}
    for key, words in METRICS.items():
        for i, h in enumerate(header[1:], 1):
            if any(w in h for w in words) and not h.startswith(("previous", "anterioar", "perioadaanterioara")):
                cols[key] = i
                break
    out = []
    for r in rows[1:]:
        if not r or not r[0]:
            continue
        item = {"key": r[0]}
        for key, i in cols.items():
            item[key] = num(r[i]) if i < len(r) else 0.0
        out.append(item)
    return out


def file_key(name: str) -> str | None:
    n = norm(os.path.splitext(os.path.basename(name))[0])
    for key, names in FILES.items():
        if n in names:
            return key
    return None


def totals(rows: list[dict]) -> dict:
    clicks = sum(r.get("clicks", 0) for r in rows)
    impr = sum(r.get("impressions", 0) for r in rows)
    pos = sum(r.get("position", 0) * r.get("impressions", 0) for r in rows) / impr if impr else 0
    return {"clicks": int(clicks), "impressions": int(impr),
            "ctr": round(100 * clicks / impr, 2) if impr else 0, "position": round(pos, 1)}


def parse_performance(z: zipfile.ZipFile, out_dir: str, brand_terms: list[str]) -> dict:
    data, filters = {}, {}
    for name in z.namelist():
        if not name.lower().endswith(".csv"):
            continue
        raw = z.read(name)
        open(os.path.join(out_dir, os.path.basename(name)), "wb").write(raw)
        key = file_key(name)
        if key == "filters":
            filters = {r[0]: r[1] for r in read_csv(raw)[1:] if len(r) >= 2}
        elif key:
            data[key] = table(read_csv(raw))

    result = {"filters": filters, "files": sorted(data)}
    # Devices cover all traffic; queries don't (GSC hides rare queries).
    base = data.get("devices") or data.get("countries") or data.get("dates") or []
    result["totals"] = totals(base)
    result["devices"] = data.get("devices", [])
    result["countries_top"] = sorted(data.get("countries", []), key=lambda r: -r.get("impressions", 0))[:5]

    dates = sorted(data.get("dates", []), key=lambda r: r["key"])
    with_data = [r for r in dates if r.get("impressions", 0) > 0]
    if with_data:
        result["period"] = {"first": with_data[0]["key"], "last": with_data[-1]["key"], "days": len(with_data)}
        result["daily"] = [{"date": r["key"], "clicks": int(r.get("clicks", 0)),
                            "impressions": int(r.get("impressions", 0))} for r in dates]

    queries = data.get("queries", [])
    terms = [t for t in (norm(b) for b in brand_terms) if t]
    brand = [q for q in queries if any(t in norm(q["key"]) for t in terms)]
    generic = [q for q in queries if q not in brand]
    result["queries"] = {
        "count": len(queries),
        "visible_totals": totals(queries),
        "brand": totals(brand),
        "generic": totals(generic),
        "top_clicks": sorted(queries, key=lambda q: (-q.get("clicks", 0), -q.get("impressions", 0)))[:15],
        "top_generic": sorted(generic, key=lambda q: -q.get("impressions", 0))[:20],
        # Close to page 1: position 8–20 → the cheapest wins.
        "striking_distance": sorted([q for q in generic if 8 <= q.get("position", 0) <= 20],
                                    key=lambda q: -q.get("impressions", 0))[:15],
        "all": queries,
    }
    pages = data.get("pages", [])
    result["pages"] = {
        "count": len(pages),
        "top": sorted(pages, key=lambda p: (-p.get("clicks", 0), -p.get("impressions", 0)))[:20],
        "no_clicks_high_impr": sorted([p for p in pages if p.get("clicks", 0) == 0],
                                      key=lambda p: -p.get("impressions", 0))[:10],
        "http_or_www_variants": [p["key"] for p in pages if p["key"].startswith("http://")
                                 or "://www." in p["key"]],
        "all": pages,
    }
    return result


def parse_coverage(z: zipfile.ZipFile, out_dir: str) -> dict:
    result = {"issues": [], "chart": []}
    for name in z.namelist():
        if not name.lower().endswith(".csv"):
            continue
        raw = z.read(name)
        open(os.path.join(out_dir, os.path.basename(name)), "wb").write(raw)
        rows = read_csv(raw)
        if not rows:
            continue
        header = [norm(h) for h in rows[0]]
        if header[0] in ("date", "data"):
            for r in rows[1:]:
                if len(r) >= 3 and (r[1] or r[2]):
                    result["chart"].append({"date": r[0], "not_indexed": int(num(r[1])),
                                            "indexed": int(num(r[2]))})
        elif header[0] in ("reason", "motiv"):
            critical = "non" not in norm(name) and "necritic" not in norm(name)
            for r in rows[1:]:
                if r and r[0]:
                    result["issues"].append({"reason": r[0], "source": r[1] if len(r) > 1 else "",
                                             "validation": r[2] if len(r) > 2 else "",
                                             "pages": int(num(r[-1])), "critical": critical})
    if result["chart"]:
        result["latest"] = result["chart"][-1]
    return result


def parse_drilldown(z: zipfile.ZipFile, out_dir: str) -> dict:
    meta, urls = {}, []
    for name in z.namelist():
        raw = z.read(name)
        open(os.path.join(out_dir, os.path.basename(name)), "wb").write(raw)
        base = norm(os.path.basename(name))
        if base.startswith("metadata"):
            # GSC sometimes glues the last row onto the next file's header; read only the pairs.
            for r in read_csv(raw)[1:]:
                if len(r) >= 2:
                    meta[r[0]] = r[1]
        elif base.startswith("table") or base.startswith("tabel"):
            urls = [{"url": r[0], "last_crawled": r[1] if len(r) > 1 else ""}
                    for r in read_csv(raw)[1:] if r and r[0]]
    reason = meta.get("Issue") or meta.get("Problemă") or meta.get("Problema") or "?"
    return {"reason": reason, "count": len(urls), "urls": urls}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out_dir")
    p.add_argument("zips", nargs="+")
    p.add_argument("--domain", default="")
    p.add_argument("--brand", action="append", default=[])
    args = p.parse_args()

    brand_terms = list(args.brand)
    if args.domain:
        brand_terms.append(args.domain.split(".")[0])

    result = {"domain": args.domain, "brand_terms": brand_terms, "sources": [], "drilldowns": []}
    for path in args.zips:
        name = os.path.basename(path)
        kind = norm(name)
        with zipfile.ZipFile(path) as z:
            if "performance" in kind or "performanta" in kind:
                d = os.path.join(args.out_dir, "gsc-performance")
                os.makedirs(d, exist_ok=True)
                result["performance"] = parse_performance(z, d, brand_terms)
            elif "drilldown" in kind:
                d = os.path.join(args.out_dir, "gsc-indexing-details", str(len(result["drilldowns"]) + 1))
                os.makedirs(d, exist_ok=True)
                result["drilldowns"].append(parse_drilldown(z, d))
            elif "coverage" in kind or "indexare" in kind:
                d = os.path.join(args.out_dir, "gsc-indexing")
                os.makedirs(d, exist_ok=True)
                result["coverage"] = parse_coverage(z, d)
            else:
                print(f"IGNORED (unknown type): {name}", file=sys.stderr)
                continue
        result["sources"].append(name)

    json.dump(result, open(os.path.join(args.out_dir, "gsc.json"), "w"), ensure_ascii=False, indent=1)

    perf = result.get("performance")
    if perf:
        t = perf["totals"]
        print(f"Performance: {t['clicks']} clicks, {t['impressions']} impressions, CTR {t['ctr']}%, "
              f"position {t['position']} | filters: {perf['filters']}")
        print("  period with data:", perf.get("period", "the Dates tab is MISSING from the export"))
        q = perf["queries"]
        print(f"  queries: {q['count']} | brand {q['brand']['clicks']} clicks / "
              f"generic {q['generic']['clicks']} clicks")
        if q["count"] >= 1000:
            print("  queries hit the 1,000-row UI export limit: the list is incomplete (totals are fine)")
        if perf["pages"]["http_or_www_variants"]:
            print("  http/www variants in GSC:", perf["pages"]["http_or_www_variants"])
    cov = result.get("coverage")
    if cov:
        print("Indexing (latest day):", cov.get("latest"))
        for i in cov["issues"]:
            print(f"  {i['pages']:>4}  {i['reason']}  ({i['source']})")
    for d in result["drilldowns"]:
        print(f"Drilldown: {d['reason']} — {d['count']} URLs")
    missing = [k for k in ("performance", "coverage") if k not in result]
    if missing:
        print("MISSING exports:", ", ".join(missing))


if __name__ == "__main__":
    main()
