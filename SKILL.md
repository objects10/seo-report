---
name: seo-report
description: Monthly SEO report for any website, by Objects. Combines Google Search Console (exports or API), free technical checks (redirects, robots.txt, sitemap, titles, canonicals, noindex, soft 404), optional DataForSEO data (target-keyword positions, search volumes, backlinks) and optional AI-visibility checks (whether ChatGPT, Claude and Gemini name or cite the site), then compares with the previous month's report. Use when the user asks for an "SEO report", "how is my site doing in Google", "compare with last month", "check SEO for <domain>", "does AI cite my site", "visibility in ChatGPT/Claude/Gemini", or says they downloaded their Search Console exports.
---

# SEO report (Objects)

Output: a folder `seo/<domain>/<YYYY-MM-DD>/` with `report.md` (the interpretation), the raw GSC data, the
summaries `gsc.json`, `site.json`, `dfs.json`, `ai.json`, the target keyword list `keywords.txt`, the AI
prompt list `ai-prompts.txt` (raw answers in `ai_answers.json`) and, when a previous report exists,
`comparison.md`. The skill **only reads and reports**: it never changes the site and sends nothing
anywhere except the API calls below. Follow the rules of the project it runs in (`AGENTS.md`, `CLAUDE.md`).

Scripts live in this skill's `scripts/` folder (`$S`; usually `~/.claude/skills/seo-report/scripts`).
Run them with `python3 -I` (Python 3.9+, standard library only, plus `curl`). Intermediate files go in
the scratchpad if there is one. Talk to the user and write `report.md` **in the language of the
conversation**; the scripts' output is in English.

## Modules and keys

| Module | Needs | Cost to the user |
|---|---|---|
| Search Console | UI exports (zip) **or** the API (`gsc_api.py login`) | free |
| Technical checks | nothing | free |
| DataForSEO | `DATAFORSEO_LOGIN` + `DATAFORSEO_PASSWORD` | ~$0.20/month per site |
| AI visibility: Gemini | `GEMINI_API_KEY` | free tier |
| AI visibility: ChatGPT | `OPENAI_API_KEY` | ~$0.05 per prompt |
| AI visibility: Claude | `SEO_REPORT_ANTHROPIC_KEY` (not `ANTHROPIC_API_KEY`) | ~$0.12 per prompt |

Keys are read from the environment, `~/.config/seo-report/keys.env` or `~/.claude/settings.json` → `env`.
The user always pays with **their own** keys. A module without its key is skipped, and the report
says which modules were skipped and how to enable them (point to `SETUP.md`). Never ask the user to
paste a key into the chat; tell them where to put it.

## 0. Setup, domain and folder

1. Run `python3 -I $S/check_setup.py` and tell the user, in one or two lines, which modules will run.
2. The domain comes from the argument or the context (current project, exports in Downloads). If it
   isn't clear, ask.
3. Look for previous reports: `find . -name gsc.json -path '*seo*' 2>/dev/null` (check the `domain`
   field). If they exist, the new folder goes **next to them**. Otherwise `seo/<domain>/<YYYY-MM-DD>/`
   in the current directory. The folder name is the **report date**, not the data month. The real
   period is in `gsc.json`. The latest earlier folder is the comparison base (`$PREV`).
4. **Site settings** live in `seo/<domain>/config.json` (create it on the first run, then reuse it):
   ```json
   {"domain": "example.com", "country": "US", "dfs_location": 2840, "dfs_language": "en",
    "brand_terms": ["example", "example co"], "competitors": ["rival.com"]}
   ```
   - `country`: the main market (ISO code), used for AI web search location.
   - `dfs_location` / `dfs_language`: the DataForSEO market (codes in `dfs_check.py`'s docstring).
   - `brand_terms`: how people actually type the site's name (with and without spaces, accents, typos).
     Take them from the home page `<title>` and from GSC queries at position 1–3, and confirm with the user.
   On the first run, ask the user for the market if it isn't obvious from the site's language and GSC
   countries (one question).

## 1. Search Console data

**A. API** (when `check_setup.py` shows the user is logged in). Use the previous full calendar month:
```bash
python3 -I $S/gsc_api.py sites                       # the exact property name
python3 -I $S/gsc_api.py export-perf <property> <YYYY-MM-01> <YYYY-MM-last> <folder>/api-Performance.zip
```
For indexing, either ask for the UI export (B, step 2) or, for small sites (< ~500 URLs; the API allows
~2,000 inspections/day), inspect the sitemap URLs: write them to a file and run
`gsc_api.py export-coverage <property> <urls.txt> <folder>/api-Coverage.zip`.

**B. Exports.** Look in `~/Downloads` for zips with the domain in their name, newest first:
```bash
ls -lt ~/Downloads/*<domain>*.zip ~/Downloads/*<domain-with-_>*.zip 2>/dev/null | head
```
Types: `*Performance-on-Search*` (required), `*Coverage-<date>*` (required), `*Coverage-Drilldown*`
(optional, one per non-indexing reason). Take the newest. If they're older than 7 days or a required
one is missing, say what's missing (see "What to export" below) and stop. Exports must be made with
the Search Console UI in **English** (or Romanian); other UI languages aren't parsed.

Then:
```bash
python3 -I $S/gsc_parse.py <folder> <performance.zip> <coverage.zip> [<drilldown.zip>...] \
  --domain <domain> --brand "<term>" --brand "<variant>"
```
Check in the summary:
- **The period** (`filters.Date`, `period`). Ideally one whole calendar month. If it's "Last 3 months"
  or "Last 28 days", say so in the report and compare per-day averages, not totals.
- **Dates tab missing?** Then there's no `period` and no daily trend. Note it in next month's instructions.
- **1,000 queries** = the UI export limit: totals stay correct (they come from Devices), the query list
  is incomplete. Suggest the API.

## 2. Technical checks (free, ~10 s)

```bash
python3 -I $S/site_check.py <domain> <folder> --sample 40
```
Interpret, don't copy. A 66–75 character title is a minor issue. A `noindex` on a sitemap page, a
canonical to another page, a soft 404 or unmerged http/www variants are real problems. Put the number
of sitemap URLs next to the indexed pages from GSC.

## 3. DataForSEO: target keywords (optional, paid)

Skip this section if `check_setup.py` shows no DataForSEO credentials.

1. **Keywords.** If `$PREV/keywords.txt` exists, copy it **unchanged** (otherwise positions can't be
   compared). You may propose new keywords at the end; they're added only with the user's consent.
   First time: propose 8–15 generic (non-brand) keywords, taken from GSC generic queries, the site's
   main topics (categories, services, products) and "<product/service> <city/country>" patterns, in
   the market's language. Write them to `<folder>/keywords.txt`.
2. **Cost.** Compute it, don't guess:
   ```bash
   python3 -I $S/dfs_check.py <domain> <folder> --keywords <folder>/keywords.txt \
     --location <dfs_location> --language <dfs_language> --estimate
   ```
   For 15 keywords it's usually ~$0.20. **Before any spend, show the keyword list and the estimated
   cost and wait for a "yes"** (one question). Default cap $0.30; never exceed it without consent.
3. **Run** it **in the background** (same command without `--estimate`, with `--max-cost 0.30`): the
   standard queue takes ~5 minutes, sometimes up to 45. If it's interrupted, run the same command again:
   it resumes from `dfs_tasks.json` and doesn't pay twice. Don't use Live mode for positions (~3× the
   price) or a DataForSEO MCP tool for SERPs (results are over 50 KB per keyword).
4. For a new domain, empty Labs (`ranked_keywords`) and Backlinks are normal: report them as a fact,
   not an error. If Backlinks returns a subscription error, say the data is missing, not that there are 0 links.

## 3b. AI visibility (optional; Gemini free, ChatGPT/Claude paid)

Skip if `check_setup.py` shows none of the three keys. We ask ChatGPT, Claude and Gemini what a real
person would ask, and check whether the site is **named** in the answer, only **cited as a source**
below it, cited **indirectly** (a page about it, e.g. a press release) or **absent**. Being named brings
visitors. Being cited without being named means the assistant took the information and didn't send the
person to the site: a page to fix, not a win.

1. **Prompts** (`ai-prompts.txt`, format `id | intent | prompt`). If `$PREV/ai-prompts.txt` exists, copy
   it. The **fixed set** (`f01…`) is never edited and no prompt is removed, even when the site is absent
   (that's where the work is). The **rotating set** (`r01…`) changes monthly and is reported separately:
   propose 4–5 new ones and wait for approval.
   First time: wording comes from what people type, **not** from the site's own language: Google
   autocomplete (free), Search Console queries and competitors' keywords, in the market's language.
   Common patterns: "best X", "X for Y", "<brand> reviews", "where to buy X", "X vs Y", "X near <city>",
   "alternatives to <competitor>". Group by intent (general, brand, best-of, problem, price,
   alternatives, gift…). 10–15 fixed prompts are enough.
   Settings live in the file's comments: `# version: v1`, `# paid: f01,f03,…` (the 5 prompts the paid
   engines run on), `# brand: …` (from `config.json` → `brand_terms`), `# competitors: …`
   (`domain=term;term` for names that are common phrases).
2. **Tracked entities** (`tracked-entities.txt`, `Name | terms`), optional: anything whose presence in
   AI answers matters as much as the site itself, e.g. the businesses a directory lists, a shop's own
   product lines, an agency's clients, an author's books. Ask the user if this applies. Take names
   only from sources the user points to; for names that are common phrases, search by domain.
3. **Cost** (defaults ≈ $1.70/month with all three engines):
   - **Gemini** (`gemini_direct`, free tier with Google Search): fixed set × 5, rotating set × 3.
   - **ChatGPT** (`chatgpt_direct`, ~$0.05/prompt) and **Claude** (`claude_direct`, ~$0.12/prompt) run
     only on the `# paid` prompts, twice each (5 × 2: the same as 10 × 1, but it shows stability).
   - Models are set in `ai_check.py` (`ENGINES`); override with `--model chatgpt_direct=<model>`.
     Cheaper "mini" models answer much worse than the consumer apps: don't switch silently.
   - Perplexity and the DataForSEO-proxied engines (`--engines perplexity,...`) only if the user asks.
   ```bash
   python3 -I $S/ai_check.py <domain> <folder> --questions <folder>/ai-prompts.txt \
     --country <country> [--entities <folder>/tracked-entities.txt] --estimate
   ```
   **Show the cost and wait for a "yes".** Default cap $2.
4. **Run** it in the background (~10–15 min), without `--estimate` and with `--prev $PREV`. Gemini runs 3
   calls at a time (`--gemini-workers`; at the free-tier limit the script waits and retries), and when
   it answers from memory without searching (~1 in 3 at first try) the prompt is re-asked at most 3
   times. Report how many answers still had no search (`answers_without_search`): on those, the site
   couldn't be cited. If interrupted, run again: answers saved in `ai_answers.json` aren't re-requested.
5. **Spot-check.** Read 3–4 raw answers (`ai_answers.json`, key `<engine>/<id>_<n>`, field
   `items[].sections[].text`), especially "named" and "source" ones, to confirm the classification.
   Mentions are found by text, so a brand name that's also a common phrase can give false positives.

## 4. Comparison

If `$PREV` exists:
```bash
python3 -I $S/compare.py $PREV <folder> --out <folder>/comparison.md
```
If the periods differ in length, use the per-day rows. A higher average GSC position together with more
impressions isn't necessarily bad news: the site started appearing for more queries.

## 5. The report (`report.md`)

Written for the site owner, in the language of the conversation, without needless jargon. Structure:

1. **Title and period.** The real data period, the sources, the check date, and the modules skipped
   (with one line on how to enable each).
2. **Summary.** A table of key metrics (clicks, impressions, CTR, position, indexed and non-indexed pages,
   sitemap URLs, referring domains), with a "last month" column, or "to watch" on the first report.
   Then 3–5 numbered conclusions, each with the number behind it.
3. **Performance.** Brand vs generic, devices, countries, pages with clicks, pages with many impressions
   and 0 clicks (say whether it's normal, e.g. searches for another brand), queries at positions 8–20
   (`striking_distance`), where wins are easiest.
4. **Indexing.** A table of non-indexing reasons: how many pages, what it means, what to do. Some are
   intentional (noindex on empty pages, canonicals on parameter variants); check the project's code, if
   available, before calling them problems. With drilldown exports, group URLs by pattern (parameters,
   pagination, sections).
5. **Technical.** Only what `site_check.py` found that matters.
6. **Market** (DataForSEO). Target keywords with volume, monthly trend (`volumes.*.monthly`), the site's
   position, who's #1 and what kind of page wins (list/article, shop, directory). Drop keywords whose
   results serve another intent.
7. **AI assistants** (from `ai.json`). No overall score: answers vary too much for one number to mean anything.
   - Per engine (`per_engine`) and per set (`per_set`): named / source only / indirect / absent, out of
     how many answers, vs last month (`vs_prev`).
   - A prompts × engines table with how often the site was named (5/5, 2/5, 0/2). Mark "source only"
     cells: the assistant used the page but didn't send the person to the site.
   - By intent (`per_intent`): where the site is strong and where it's missing.
   - Tracked entities named (`entities_named`, `answers_with_tracked_entity`), if used.
   - Who gets named when the site is absent (`competitors`, `details.competitors_named`) and the most
     cited domains (`top_cited_domains`): pages to study and places to get mentioned.
   - What the assistants search for (`fan_out_queries`): short, Google-like searches; recurring ones are
     worth tracking as positions (propose them for `keywords.txt`).
8. **Compared with last month.** The gist of `comparison.md`: what improved, what broke, what happened
   to last report's recommendations.
9. **To do before the next report.** At most 5 actions, by impact, concrete (which page, what change, why).
10. **Next month's export.** The exact dates (the next calendar month) and the steps below, or the API
    command if the user is logged in.

Only put in the report what you verified. When you infer something (e.g. why a page isn't indexed),
say it's an assumption. At the end, in the conversation: 3–5 lines with the conclusions and the path
to the report.

## What to export from Search Console

Export in the first days of the month, after the 3rd (GSC data lags ~2 days), with the UI in English:

1. **Performance** (Search results): Date → *Custom* → the whole previous month (1st to last day). From
   the second month on, *Compare* with the month before. Search type: Web. **Export → Download CSV.**
   The zip must contain Queries, Pages, Countries, Devices, **Dates** and Filters.
2. **Indexing → Pages** → Export (the chart and the reasons).
3. Optional: for each important non-indexing reason ("Crawled – currently not indexed", "Discovered –
   currently not indexed", "Not found (404)", "Page with redirect"), click the reason → Export
   (the "Coverage-Drilldown" zips).
4. Leave the zips in `~/Downloads` with the name Google gives them (it contains the domain).

The UI export stops at 1,000 rows per table; the API (`gsc_api.py export-perf`) has no such limit.
