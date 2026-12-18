# Setup

Everything except Search Console is optional. Missing pieces are skipped and the report tells you what
it couldn't check. Run this any time to see what's enabled:

```bash
python3 -I ~/.claude/skills/seo-report/scripts/check_setup.py
```

Requirements: Python 3.9+ and `curl` (both preinstalled on macOS and most Linux distributions).

## Where keys go

Pick one place. The skill reads them in this order:

1. Environment variables (e.g. exported in `~/.zshrc`).
2. `~/.config/seo-report/keys.env`, one `NAME=value` per line:
   ```bash
   mkdir -p ~/.config/seo-report && touch ~/.config/seo-report/keys.env && chmod 600 ~/.config/seo-report/keys.env
   ```
3. `~/.claude/settings.json` → `"env": { "NAME": "value" }`.

Keys never leave your machine except in the calls to their own provider, and they're passed to `curl`
on stdin so they don't appear in the process list. Don't paste keys into the chat.

## Search Console

**Option A, exports (no setup).** Each month, export Performance and Indexing → Pages from the Search
Console UI (in English) and leave the zips in `~/Downloads`. The skill tells you exactly what to export.

**Option B, API (one-time setup, ~10 minutes).** No manual exports, and no 1,000-row limit.

1. Go to [console.cloud.google.com](https://console.cloud.google.com), create a project.
2. *APIs & Services → Library* → enable **Google Search Console API**.
3. *APIs & Services → OAuth consent screen*: User type **External**, fill in the app name and your email,
   add the scope `.../auth/webmasters.readonly`, add yourself as a test user.
   Set the publishing status to **In production**: in *Testing* mode Google expires the login after
   7 days. For your own use you don't need verification; you'll see an "unverified app" warning at
   login, which is expected (it's your own app).
4. *Credentials → Create credentials → OAuth client ID* → Application type **Desktop app** →
   download the JSON and save it as `~/.config/seo-report/gsc/oauth-client.json`.
5. Log in once:
   ```bash
   python3 -I ~/.claude/skills/seo-report/scripts/gsc_api.py login
   python3 -I ~/.claude/skills/seo-report/scripts/gsc_api.py sites   # should list your properties
   ```
   The token is stored in `~/.config/seo-report/gsc/token.json` (readable only by you). Access is
   read-only.

## DataForSEO (keyword positions, volumes, backlinks)

About $0.20 per site per month; the skill shows the estimate and asks before spending.

1. Create an account at [dataforseo.com](https://dataforseo.com) and add credit (the minimum top-up is enough for many months).
2. In the dashboard, *API Access*: copy the **API login** and **API password** (not your account password).
3. Save them as `DATAFORSEO_LOGIN` and `DATAFORSEO_PASSWORD`.

Backlinks need a separate DataForSEO subscription; without it the report says backlink data is missing.

## AI visibility (ChatGPT, Claude, Gemini)

| Assistant | Key name | Where to get it | Typical monthly cost per site |
|---|---|---|---|
| Gemini | `GEMINI_API_KEY` | [aistudio.google.com](https://aistudio.google.com) → Get API key | free tier |
| ChatGPT | `OPENAI_API_KEY` | [platform.openai.com/api-keys](https://platform.openai.com/api-keys) | ~$0.50 |
| Claude | `SEO_REPORT_ANTHROPIC_KEY` | [console.anthropic.com](https://console.anthropic.com) → API keys | ~$1.20 |

Gemini alone is a good free start. The Claude key has its own name on purpose: if you save a key as
`ANTHROPIC_API_KEY` in Claude Code's settings, Claude Code itself will bill that key instead of your
subscription.
