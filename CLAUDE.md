# CloudBerry Instagram autopilot

Unattended bot: finds a recent news story (`mode: news`) or takes the next tip from `topics.yaml`
(`mode: tips`), writes a Slovak carousel, fact-checks it, draws it, and posts it daily
to CloudBerry's Instagram from GitHub Actions. Flow: `bot.py create` -> commit images -> `bot.py publish`.
Planning happens in a separate Claude chat. You execute one task at a time and report back.

## Commands
- Install: `python -m venv .venv`, activate it, `pip install -r requirements.txt`
- Test: `python tests/test_flow.py` (offline, simulated Instagram and AI). Must pass before every commit.
- Local preview: `python bot.py create` (needs ANTHROPIC_API_KEY, costs a few cents)

## Rules
- Never read, print, log, commit or ask for secret values. The user sets them with `gh secret set NAME`.
- Never set `paused: false`, run the workflow with publish on, or run `bot.py publish` against the real
  Instagram unless the user asks for exactly that in this session.
- Use only the official Instagram API. No password logins, scraping or browser automation.
- Every draft, also after a repair or correction, must pass the format check and a full fact-check. Only
  an empty `blocking` list approves it. Repairs and corrections get no web access and add nothing new.
- News: last 3 days, then once more with 7; never a story or source page already in `posts/`.
- Tips: topics come only from `topics.yaml`, in order, each once. In a live run a failed topic goes behind the
  unused ones (`posts/failed.json`). Do not reword used topics.
- Sources: one from the mode's `official_domains` (exact domain or subdomain) or two different websites.
  A source counts only if it was in the search results AND the writer opened it. The checker opens every
  cited page again; a claim whose pages cannot be opened is blocking. Do not add official domains without asking.
- Every factual statement is in `claims` with its source. Corrections keep the sources unless the checker
  opened a page and it does not support the post. Code, not the model, writes the "Zdroje:" line.
- No run may end without a logged reason. Declined topics and stopped drafts go to `rejected/`.
- Limits per run: 2 stories or topics, 2 corrections each, `max_searches_per_run` searches and
  `max_cost_per_run_usd`. Keep `prices` current when a model changes. Never skip or
  shorten the fact-check to save searches; without approval there is no post.
- Alt text is written after the cover is chosen, from the real photo, and never identifies a person.
- Do not weaken the source check, fact-check, duplicate check or AI disclosure to make something pass.
- Do not commit local previews in `posts/<date>/`; the workflow would treat them as that day's post.
- Cover photos come only from the Pixabay API, with the photographer credited in the caption. If none
  fits, the plain brand cover is used. On photos the logo is the transparent white version.
- Keep it small: no database, server, framework or new dependency without asking.
- Settings go in `config.yaml`. Brand: do not alter files in `brand/`, the fonts or the colors.
- Check current official docs before changing any Instagram or Claude API call.

## Report format
Finish each task with: what changed, test result, what you could not verify, exact error text if any,
and what the user must do by hand.
