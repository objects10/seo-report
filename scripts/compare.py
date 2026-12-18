"""Compares two reports (last month's folder and the current one) and writes Markdown tables of the changes.

Usage: python3 -I compare.py <previous-folder> <current-folder> [--out comparison.md]

Reads gsc.json, dfs.json and site.json from each folder (a missing one doesn't stop the comparison).
Careful: if the periods have different lengths (e.g. 10 days vs a month), compare the per-day rows.
"""
from __future__ import annotations
import argparse
import json
import os


def load(folder: str, name: str) -> dict:
    path = os.path.join(folder, name)
    return json.load(open(path)) if os.path.exists(path) else {}


def delta(a, b, pct=True, lower_is_better=False) -> str:
    if a is None or b is None:
        return "–"
    d = b - a
    if d == 0:
        return "="
    arrow = "▲" if (d > 0) != lower_is_better else "▼"
    s = f"{arrow} {d:+.1f}" if isinstance(d, float) and not d.is_integer() else f"{arrow} {int(d):+d}"
    if pct and a:
        s += f" ({100 * d / a:+.0f}%)"
    return s


def fmt(v) -> str:
    return "–" if v is None else (f"{v:.1f}" if isinstance(v, float) and not v.is_integer() else str(int(v))
                                  if isinstance(v, (int, float)) else str(v))


def pos_label(k: dict | None) -> str:
    if not k:
        return "not checked"
    if k.get("error"):
        return "error"
    return fmt(k.get("position")) if k.get("position") else f"beyond {k.get('checked', 100)}"


def row(label, a, b, **kw) -> str:
    return f"| {label} | {fmt(a)} | {fmt(b)} | {delta(a, b, **kw)} |"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("prev")
    p.add_argument("cur")
    p.add_argument("--out")
    args = p.parse_args()

    g0, g1 = load(args.prev, "gsc.json"), load(args.cur, "gsc.json")
    d0, d1 = load(args.prev, "dfs.json"), load(args.cur, "dfs.json")
    s0, s1 = load(args.prev, "site.json"), load(args.cur, "site.json")
    lines = [f"# Comparison: {os.path.basename(args.prev.rstrip('/'))} → {os.path.basename(args.cur.rstrip('/'))}", ""]
    head = ["| Metric | Before | Now | Change |", "|---|---|---|---|"]

    p0, p1 = g0.get("performance", {}), g1.get("performance", {})
    if p0 or p1:
        t0, t1 = p0.get("totals", {}), p1.get("totals", {})
        days0 = (p0.get("period") or {}).get("days")
        days1 = (p1.get("period") or {}).get("days")
        lines += ["## Search Console", "",
                  f"Periods: {p0.get('period') or p0.get('filters', {}).get('Date', '?')} → "
                  f"{p1.get('period') or p1.get('filters', {}).get('Date', '?')}", "", *head,
                  row("Clicks", t0.get("clicks"), t1.get("clicks")),
                  row("Impressions", t0.get("impressions"), t1.get("impressions")),
                  row("CTR %", t0.get("ctr"), t1.get("ctr"), pct=False),
                  row("Average position", t0.get("position"), t1.get("position"), pct=False, lower_is_better=True)]
        if days0 and days1:
            lines += [row("Clicks / day", round(t0["clicks"] / days0, 1), round(t1["clicks"] / days1, 1)),
                      row("Impressions / day", round(t0["impressions"] / days0, 1), round(t1["impressions"] / days1, 1))]
        q0, q1 = p0.get("queries", {}), p1.get("queries", {})
        lines += [row("Brand clicks", q0.get("brand", {}).get("clicks"), q1.get("brand", {}).get("clicks")),
                  row("Generic clicks", q0.get("generic", {}).get("clicks"), q1.get("generic", {}).get("clicks")),
                  row("Generic impressions", q0.get("generic", {}).get("impressions"),
                      q1.get("generic", {}).get("impressions")),
                  row("Distinct queries", q0.get("count"), q1.get("count")),
                  row("Pages with impressions", p0.get("pages", {}).get("count"), p1.get("pages", {}).get("count")), ""]

        # Shared queries: who moved up / down (at least 5 impressions now).
        old = {q["key"]: q for q in q0.get("all", [])}
        moves = [(q["key"], old[q["key"]].get("position"), q.get("position"), q.get("impressions"))
                 for q in q1.get("all", []) if q["key"] in old and q.get("impressions", 0) >= 5]
        moves.sort(key=lambda m: m[2] - m[1])
        if moves:
            lines += ["### Queries: biggest position moves", "",
                      "| Query | Position before | Now | Impressions now |", "|---|---|---|---|"]
            for k, a, b, imp in moves[:8] + [m for m in moves[-5:] if m not in moves[:8]]:
                lines.append(f"| {k} | {fmt(a)} | {fmt(b)} {delta(a, b, pct=False, lower_is_better=True)} | {fmt(imp)} |")
            lines.append("")
        new = sorted([q for q in q1.get("all", []) if q["key"] not in old], key=lambda q: -q.get("impressions", 0))
        if new:
            lines += ["### New queries (top 10 by impressions)", "",
                      "| Query | Impressions | Clicks | Position |", "|---|---|---|---|"]
            lines += [f"| {q['key']} | {fmt(q.get('impressions'))} | {fmt(q.get('clicks'))} | {fmt(q.get('position'))} |"
                      for q in new[:10]]
            lines.append("")

    c0, c1 = g0.get("coverage", {}), g1.get("coverage", {})
    if c0 or c1:
        l0, l1 = c0.get("latest", {}), c1.get("latest", {})
        lines += ["## Indexing", "", *head,
                  row("Indexed pages", l0.get("indexed"), l1.get("indexed")),
                  row("Not indexed pages", l0.get("not_indexed"), l1.get("not_indexed"), lower_is_better=True)]
        i0 = {i["reason"]: i["pages"] for i in c0.get("issues", [])}
        i1 = {i["reason"]: i["pages"] for i in c1.get("issues", [])}
        for reason in sorted(set(i0) | set(i1), key=lambda r: -(i1.get(r) or 0)):
            lines.append(row(reason, i0.get(reason, 0), i1.get(reason, 0), pct=False, lower_is_better=True))
        lines.append("")

    if d0 or d1:
        lines += ["## Target keyword positions (DataForSEO)", "",
                  "| Keyword | Volume | Position before | Now | Change |", "|---|---|---|---|---|"]
        for k in list(dict.fromkeys(list(d1.get("keywords", {})) + list(d0.get("keywords", {})))):
            k0, k1 = d0.get("keywords", {}).get(k), d1.get("keywords", {}).get(k)
            a, b = (k0 or {}).get("position"), (k1 or {}).get("position")
            vol = ((d1.get("volumes") or d0.get("volumes") or {}).get(k) or {}).get("volume")
            if a and b:
                change = delta(a, b, pct=False, lower_is_better=True)
            elif b and k0:
                change = "entered the top 100"
            elif a and k1:
                change = "left the top 100"
            else:
                change = "–"
            lines.append(f"| {k} | {fmt(vol)} | {pos_label(k0)} | {pos_label(k1)} | {change} |")
        b0, b1 = d0.get("backlinks", {}), d1.get("backlinks", {})
        r0, r1 = d0.get("ranked_keywords", {}), d1.get("ranked_keywords", {})
        lines += ["", *head,
                  row("Keywords seen by Labs", r0.get("total"), r1.get("total")),
                  row("Referring domains", b0.get("referring_domains"), b1.get("referring_domains")),
                  row("Backlinks", b0.get("backlinks"), b1.get("backlinks")),
                  row("Domain rank", b0.get("rank"), b1.get("rank")), ""]
        new_ref = sorted({x["domain"] for x in b1.get("top_referring", [])}
                         - {x["domain"] for x in b0.get("top_referring", [])})
        if new_ref:
            lines += ["New referring domains: " + ", ".join(new_ref[:20]), ""]

    if s0 or s1:
        lines += ["## Technical", "", *head,
                  row("URLs in sitemap", s0.get("sitemap", {}).get("count"), s1.get("sitemap", {}).get("count")),
                  row("Checked pages with issues", s0.get("pages_with_issues"), s1.get("pages_with_issues"),
                      lower_is_better=True), ""]
        fixed = sorted(set(s0.get("issues", [])) - set(s1.get("issues", [])))
        new_i = sorted(set(s1.get("issues", [])) - set(s0.get("issues", [])))
        if fixed:
            lines += ["Fixed: " + "; ".join(fixed), ""]
        if new_i:
            lines += ["New issues: " + "; ".join(new_i), ""]

    text = "\n".join(lines)
    if args.out:
        open(args.out, "w").write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
