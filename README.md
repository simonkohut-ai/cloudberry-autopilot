# CloudBerry Instagram autopilot

Once a day this bot researches a post, writes a carousel, fact-checks it in a separate pass, draws the
slides and publishes them through Instagram's official API. It runs on GitHub Actions, so your computer
can be off. If nothing passes the checks, it posts nothing that day.

**Two modes**, set with `mode` in `config.yaml`. Each has its own audience, tone, call to action and
trusted websites there.
- `news`: something from the last 3 days that ordinary people will notice, or from the last 7 if there is
  too little. The bot reads the `feeds` in `config.yaml` for free. The AI picks a story from the titles, writes from
  the downloaded articles and checks every claim against them. It never repeats a story from `posts/`.
- `tips`: the next practical tip from `topics.yaml`, each used once, from top to bottom. One that fails in a
  live run goes behind the unused ones. When all are used, the bot warns and posts nothing, so add new
  ones at the end in time.

**Sources.** In `news`, a post needs one article from a feed marked `official`, or articles from two different
media sites. The bot respects robots.txt, including blocks for AI, and skips anything it cannot read, such as
paywalled articles. `python bot.py feeds` lists the current candidates without any cost. In `tips`, the
writer opens every page it cites and the checker opens them again; a post needs one of the `official_domains`, or two
different websites. The line with the sources in the caption is added automatically.

**Language.** In `news`, the AI proofreads each draft before the fact-check. After approval the text no longer changes.

**Corrections.** If the fact-check finds a real fault, the bot corrects the draft and checks all of it
again, at most twice. After that it drops the story or topic and tries one more. Small style remarks are only
logged. All drafts and the reasons are kept for 7 days as `rejected-drafts` on the run's page in the
Actions tab. The log lists every article or page that was read. If a preview approves nothing, the best draft is also
drawn there as slides marked NESCHVALENE, so you can see how it would look. Those can never be published.

**Cost.** Each mode has its own `max_cost_per_run_usd`. In `news`, a call to the AI does not start if it could pass
the limit, and `reserve_usd` is kept for the photo. In `tips`, the cost is only known after each call, so a run can end slightly above it; `max_searches_per_run`
also applies. Costs are worked out from `prices` in `config.yaml`, so update them if Anthropic changes its prices.

## Setup

**1. Instagram.** In the Instagram app, switch the account to a professional one (Creator or Business).

**2. Instagram token.** At developers.facebook.com, create an app and add the Instagram product with
*API setup with Instagram login*. Add your account to the app, give it `instagram_business_basic` and
`instagram_business_content_publish`, and generate an access token in the dashboard. App Review isn't
needed for an account you own.

**3. Claude API key.** Create one at platform.claude.com and add some credit. Set a monthly spend limit.
This is billed separately from a Claude subscription.

**4. GitHub repository.** Create a **public** repository and upload everything here, including the
`.github` folder. It must be public because Instagram downloads the images from it. Your keys stay
hidden in the next step; never put them in a file.

**5. GitHub token.** In GitHub: Settings > Developer settings > Fine-grained tokens. Limit it to this
repository, with *Secrets: read and write*. It lets the weekly job save the renewed Instagram token.
When this token expires, renewals stop, so note the date.

**6. Secrets.** In the repository: Settings > Secrets and variables > Actions. Add:

| Name | Value |
|---|---|
| `ANTHROPIC_API_KEY` | from step 3 |
| `PIXABAY_API_KEY` | free key from pixabay.com/api/docs (log in first), for cover photos |
| `IG_ACCESS_TOKEN` | from step 2 |
| `GH_PAT` | from step 5 |

**7. Your settings.** `config.yaml` is already filled in for CloudBerry. Check the
mode, the audience and the call to action. Use `brand/profile-picture.png` as the profile photo.

## First run

The bot ships paused: previews work, but nothing is posted.

1. Actions > Daily post > Run workflow, with the box **off**. Download `preview` and look at it.
2. Happy with it? Set `paused: false` in `config.yaml`. The daily schedule is live from that moment.
   Run it again with the box **on**. This really posts.
3. Actions > Refresh Instagram token > Run workflow. Instagram only renews tokens at least 24 hours
   old, so do this a day after step 2 of the setup.

After that it posts daily at about 17:17 Bratislava time. Change that in
`.github/workflows/daily-post.yml`. GitHub can start late, or occasionally drop a run, when it is busy.

## Stopping it

Set `paused: true` in `config.yaml`, or disable the workflow in the Actions tab.

## Files

| File | Job |
|---|---|
| `topics.yaml` | the tips, in posting order |
| `config.yaml` | your settings |
| `writer.py` | research, writing, fact-check, corrections |
| `photos.py` | finds a cover photo; Claude picks and describes it |
| `design.py`, `brand/`, `fonts/` | CloudBerry slides |
| `instagram.py` | publishing |
| `bot.py` | ties it together |
