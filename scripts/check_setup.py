"""Shows which report modules can run on this machine. Sends nothing anywhere.

Usage: python3 -I check_setup.py
"""
from __future__ import annotations

import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(__file__))
import dfs  # noqa: E402
import gsc_api  # noqa: E402
import keys  # noqa: E402


def line(ok: bool, name: str, detail: str):
    print(f"  [{'x' if ok else ' '}] {name:<28} {detail}")


def main():
    print("Always available (free):")
    line(sys.version_info >= (3, 9), "Python 3.9+", sys.version.split()[0])
    line(bool(shutil.which("curl")), "curl", shutil.which("curl") or "missing: install curl")
    line(True, "Search Console exports", "zips from the Search Console UI (Performance, Pages)")
    line(True, "Technical checks", "site_check.py")

    print("Optional:")
    gsc = os.path.exists(gsc_api.TOKEN)
    line(gsc, "Search Console API", "logged in" if gsc else
         ("client saved, run `gsc_api.py login`" if os.path.exists(gsc_api.CLIENT) else "not set up"))
    line(dfs.available(), "DataForSEO", "~$0.20/month per site" if dfs.available() else "no credentials")
    for name, key, cost in (("Gemini (AI visibility)", "GEMINI_API_KEY", "free tier"),
                            ("ChatGPT (AI visibility)", "OPENAI_API_KEY", "~$0.50/month per site"),
                            ("Claude (AI visibility)", "SEO_REPORT_ANTHROPIC_KEY", "~$1.20/month per site")):
        line(bool(keys.get(key)), name, cost if keys.get(key) else f"no {key}")
    if keys.get("ANTHROPIC_API_KEY") and not keys.get("SEO_REPORT_ANTHROPIC_KEY"):
        print("\n  Note: ANTHROPIC_API_KEY is set but this skill reads SEO_REPORT_ANTHROPIC_KEY (see SETUP.md).")
    print("\nMissing modules are skipped and the report says so. Setup steps: SETUP.md.")


if __name__ == "__main__":
    main()
