# CloudBerry Instagram autopilot

Unattended bot: researches news, writes a Slovak carousel, fact-checks it, draws it, and posts it daily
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
- Limits per run: 2 stories, 2 corrections per story, `max_searches_per_run` searches. Never skip or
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
