"""Free technical SEO checks for a site: robots.txt, sitemap, redirects, page metadata.

Usage: python3 -I site_check.py <domain> <out-dir> [--sample 40]

What it checks:
  - http:// and www. reach the same canonical address through 301 (https, with or without www)
  - robots.txt: exists, doesn't block the whole site, declares the sitemap
  - sitemap: how many URLs (follows sitemap indexes), duplicate URLs or URLs on another host
  - a non-existent URL returns 404 (not 200 = "soft 404")
  - on a sample from the sitemap (all of it, if ≤ --sample): status, title, description, canonical,
    noindex, h1, lang, structured data; flags the issues
Writes <out>/site.json. Uses curl (system certificate store).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
from collections import Counter, defaultdict
from html.parser import HTMLParser
from urllib.parse import urlparse

UA = "Mozilla/5.0 (compatible; seo-report/1.0)"


def fetch(url: str, follow: bool = True, timeout: int = 30) -> dict:
    """Returns status, final URL, redirect chain, headers and body."""
    args = ["curl", "-sS", "-A", UA, "--max-time", str(timeout), "-D", "-", "-o", "-", "-w",
            "\n__END__%{http_code} %{url_effective} %{time_total} %{num_redirects}", url]
    if follow:
        args.insert(1, "-L")
    try:
        raw = subprocess.run(args, capture_output=True, timeout=timeout + 5).stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return {"status": 0, "error": "timeout", "url": url}
    body, _, tail = raw.rpartition("\n__END__")
    try:
        code, final, total, redirects = tail.split()
    except ValueError:
        return {"status": 0, "error": "curl", "url": url}
    # Headers of every response in the chain, then the body.
    chain, headers = [], {}
    rest = body
    while rest.startswith("HTTP/"):
        head, _, rest = rest.partition("\r\n\r\n")
        lines = head.split("\r\n")
        h = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            h[k.strip().lower()] = v.strip()
        chain.append({"status": int(lines[0].split()[1]), "location": h.get("location")})
        headers = h
    return {"url": url, "status": int(code), "final": final, "time": float(total),
            "redirects": int(redirects), "chain": chain, "headers": headers, "body": rest}


class Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title, self.in_title, self.h1, self.in_h1 = "", False, [], False
        self.meta, self.canonical, self.lang, self.jsonld, self.hreflang = {}, None, None, 0, []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "title":
            self.in_title = True
        elif tag == "h1":
            self.in_h1 = True
            self.h1.append("")
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key:
                self.meta[key] = a.get("content", "")
        elif tag == "link":
            rel = a.get("rel", "").lower()
            if rel == "canonical":
                self.canonical = a.get("href")
            elif rel == "alternate" and a.get("hreflang"):
                self.hreflang.append(a["hreflang"])
        elif tag == "script" and a.get("type") == "application/ld+json":
            self.jsonld += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag == "h1":
            self.in_h1 = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.in_h1 and self.h1:
            self.h1[-1] += data


def sitemap_urls(url: str, seen: set) -> list[str]:
    if url in seen or len(seen) > 50:
        return []
    seen.add(url)
    r = fetch(url)
    if r["status"] != 200:
        return []
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r["body"])
    if "<sitemapindex" in r["body"]:
        return [u for loc in locs for u in sitemap_urls(loc, seen)]
    return locs


def norm_url(u: str) -> str:
    return u.rstrip("/") if urlparse(u).path not in ("", "/") else u.split("?")[0].rstrip("/") + "/"


def check_page(url: str) -> dict:
    r = fetch(url)
    page = {"url": url, "status": r["status"], "final": r.get("final"), "time": r.get("time"), "issues": []}
    if r["status"] != 200:
        page["issues"].append(f"status {r['status']}")
        return page
    if norm_url(r["final"]) != norm_url(url):
        page["issues"].append(f"redirects to {r['final']}")
    m = Meta()
    try:
        m.feed(r["body"])
    except Exception:  # noqa: BLE001 — broken HTML: report what we managed to read
        pass
    title = " ".join(m.title.split())
    desc = " ".join(m.meta.get("description", "").split())
    robots = (m.meta.get("robots", "") + " " + r["headers"].get("x-robots-tag", "")).lower()
    page.update({"title": title, "title_len": len(title), "description_len": len(desc),
                 "canonical": m.canonical, "robots": robots.strip(), "h1": [" ".join(h.split()) for h in m.h1],
                 "lang": m.lang, "jsonld": m.jsonld, "og_image": bool(m.meta.get("og:image")),
                 "hreflang": m.hreflang, "bytes": len(r["body"])})
    if not title:
        page["issues"].append("no <title>")
    elif len(title) > 65:
        page["issues"].append(f"long title ({len(title)})")
    elif len(title) < 15:
        page["issues"].append(f"short title ({len(title)})")
    if not desc:
        page["issues"].append("no meta description")
    elif len(desc) > 165:
        page["issues"].append(f"long description ({len(desc)})")
    elif len(desc) < 50:
        page["issues"].append(f"short description ({len(desc)})")
    if "noindex" in robots:
        page["issues"].append("noindex (but in the sitemap)")
    if not m.canonical:
        page["issues"].append("no canonical")
    elif norm_url(m.canonical if m.canonical.startswith("http") else
                  f"{urlparse(r['final']).scheme}://{urlparse(r['final']).netloc}{m.canonical}") != norm_url(r["final"]):
        page["issues"].append(f"canonical to another page: {m.canonical}")
    if len(m.h1) != 1:
        page["issues"].append(f"{len(m.h1)} × h1")
    if not m.lang:
        page["issues"].append("no lang on <html>")
    if r.get("time", 0) > 3:
        page["issues"].append(f"slow ({r['time']:.1f}s)")
    return page


def sample(urls: list[str], n: int) -> list[str]:
    """All URLs if there are few; otherwise some from each section (first path segment)."""
    if len(urls) <= n:
        return urls
    groups = defaultdict(list)
    for u in urls:
        groups[(urlparse(u).path.strip("/").split("/") or [""])[0]].append(u)
    rnd = random.Random(42)
    picked = [g[0] for g in groups.values()]
    rest = [u for u in urls if u not in picked]
    rnd.shuffle(rest)
    return (picked + rest)[:n]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("domain")
    p.add_argument("out_dir")
    p.add_argument("--sample", type=int, default=40)
    args = p.parse_args()
    d = args.domain.lower().replace("https://", "").replace("http://", "").strip("/")
    d = d[4:] if d.startswith("www.") else d
    os.makedirs(args.out_dir, exist_ok=True)
    out = {"domain": d, "issues": []}

    # All host variants must end up on the same address.
    variants = {}
    for v in (f"http://{d}/", f"http://www.{d}/", f"https://www.{d}/", f"https://{d}/"):
        r = fetch(v)
        variants[v] = {"status": r["status"], "final": r.get("final"),
                       "chain": [c["status"] for c in r.get("chain", [])], "error": r.get("error")}
    out["host_variants"] = variants
    finals = {norm_url(v["final"]) for v in variants.values() if v["status"] == 200 and v["final"]}
    if len(finals) > 1:
        out["issues"].append(f"host variants end up on different addresses: {sorted(finals)}")
    for v, info in variants.items():
        if info["status"] == 200 and any(c in (302, 307) for c in info["chain"]):
            out["issues"].append(f"{v} uses a temporary redirect ({info['chain']}), not 301")
        if info["error"] or info["status"] != 200:
            out["issues"].append(f"{v} → {info['status']} {info['error'] or ''}".strip())
    home = next((v["final"] for v in variants.values() if v["status"] == 200), f"https://{d}/")
    base = f"{urlparse(home).scheme}://{urlparse(home).netloc}"
    out["canonical_host"] = base

    # robots.txt
    r = fetch(base + "/robots.txt")
    robots = r.get("body", "") if r["status"] == 200 else ""
    sitemaps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots)
    blocks_all = bool(re.search(r"(?ims)user-agent:\s*\*\s*(?:\n(?!user-agent).*)*?\n\s*disallow:\s*/\s*$", robots))
    out["robots"] = {"status": r["status"], "sitemaps": sitemaps, "blocks_all": blocks_all, "text": robots[:3000]}
    if r["status"] != 200:
        out["issues"].append(f"robots.txt returns {r['status']}")
    if blocks_all:
        out["issues"].append("robots.txt blocks the whole site (Disallow: /)")
    if robots and not sitemaps:
        out["issues"].append("robots.txt does not declare the sitemap")

    # sitemap
    urls = []
    for sm in sitemaps or [base + "/sitemap.xml"]:
        urls += sitemap_urls(sm, set())
    dupes = [u for u, c in Counter(urls).items() if c > 1]
    other_host = [u for u in urls if urlparse(u).netloc != urlparse(base).netloc]
    urls = list(dict.fromkeys(urls))
    sections = Counter((urlparse(u).path.strip("/").split("/") or [""])[0] or "/" for u in urls)
    out["sitemap"] = {"count": len(urls), "sections": dict(sections.most_common()), "duplicates": dupes[:20],
                      "other_host": other_host[:20]}
    if not urls:
        out["issues"].append("sitemap missing or empty")
    if other_host:
        out["issues"].append(f"{len(other_host)} sitemap URLs on a host other than {base}")

    # soft 404
    r = fetch(base + "/page-that-does-not-exist-seo-report-7f3a")
    out["soft404"] = {"status": r["status"]}
    if r["status"] == 200:
        out["issues"].append("a non-existent page returns 200 (soft 404)")

    # pages
    pages = [check_page(u) for u in sample(urls or [home], args.sample)]
    if norm_url(home) not in [norm_url(p["url"]) for p in pages]:
        pages.insert(0, check_page(home))
    titles = Counter(p.get("title") for p in pages if p.get("title"))
    for p in pages:
        if p.get("title") and titles[p["title"]] > 1:
            p["issues"].append("duplicate title")
    out["pages"] = pages
    out["pages_checked"] = len(pages)
    out["pages_with_issues"] = sum(1 for p in pages if p["issues"])
    issue_counts = Counter(re.sub(r"\s*\(.*\)|:.*", "", i) for p in pages for i in p["issues"])
    out["page_issue_counts"] = dict(issue_counts.most_common())
    json.dump(out, open(os.path.join(args.out_dir, "site.json"), "w"), ensure_ascii=False, indent=1)

    print("canonical host:", base)
    for v, info in variants.items():
        print(f"  {v:40} {info['chain']} → {info['status']} {info['final']}")
    print(f"robots.txt: {out['robots']['status']} | sitemaps: {sitemaps or '(default /sitemap.xml)'}")
    print(f"sitemap: {len(urls)} URLs | sections: {dict(sections.most_common(8))}")
    print(f"soft 404: {r['status']}")
    print(f"pages checked: {len(pages)}, with issues: {out['pages_with_issues']}")
    for k, c in issue_counts.most_common():
        print(f"  {c:>3} × {k}")
    if out["issues"]:
        print("SITE ISSUES:")
        for i in out["issues"]:
            print("  -", i)


if __name__ == "__main__":
    sys.exit(main())
