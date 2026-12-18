# SEO report, by [Objects](https://objects10.com)

A free [Claude Code](https://claude.com/claude-code) skill that writes a monthly SEO report for any
website and compares it with last month's.

- **Search Console**: clicks, impressions, brand vs generic queries, queries close to page 1, indexing
  problems with what to do about each one. From the UI exports or the API.
- **Technical checks**: redirects, http/www, robots.txt, sitemap, titles, descriptions, canonicals,
  noindex, soft 404s, slow pages.
- **Keyword positions** (optional, DataForSEO): where you rank on the keywords you care about, search
  volumes, who's #1, backlinks.
- **AI visibility** (optional): asks ChatGPT, Claude and Gemini what your customers would ask, and
  shows whether your site is named, only cited as a source, or missing, and who gets named instead.
- **Month over month**: what improved, what broke, and up to 5 concrete things to do next.

The report is written in the language you talk to Claude in. The skill only reads: it never changes
your site.

## Install

```bash
git clone https://github.com/objects10/seo-report ~/.claude/skills/seo-report
```

Update later with `git -C ~/.claude/skills/seo-report pull`.

## Use

In Claude Code, in any folder (your site's repo is best, so it can check the code too):

```
make an SEO report for example.com
```

The first run asks a few questions (market, how people write your brand), checks which modules you've
enabled, and tells you what to export from Search Console. Every paid step shows its cost and waits for
your "yes". Reports are saved in `seo/<domain>/<date>/`.

## Cost

Free with Search Console + technical checks + Gemini. With everything on, about $2 per site per month,
paid directly to the providers with your own keys. See [SETUP.md](SETUP.md).

## Privacy

Your data stays on your machine. The only network calls are to your site, Google, and the API
providers whose keys you added.
