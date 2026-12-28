# CloudBerry Instagram autopilot

Once a day this bot takes the next practical tip from `topics.yaml`, researches it, writes a carousel,
fact-checks it in a separate pass, draws the slides and publishes them through Instagram's official API. It runs on
GitHub Actions, so your computer can be off. If no topic passes the checks, it posts nothing that day.

If the fact-check finds a real fault, the bot corrects the draft and checks all of it again, at most twice.
After that it drops the topic and tries the next one, two per run. Small style remarks are only logged.
Failed drafts, declined topics and the reasons are kept for 7 days as `rejected-drafts` on the run's page
in the Actions tab. The log lists every web search.

**Topics.** Each topic in `topics.yaml` is used once, from top to bottom. One that fails in a live run goes
behind the unused ones and is tried again later. When all are used, the bot warns and posts nothing, so add
new ones at the end in time.

**Sources.** A post needs one source from `official_domains` in `config.yaml`, or two different websites.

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
topics in `topics.yaml`, the audience and the call to action. `max_searches_per_run` caps the paid web searches of one run. Use `brand/profile-picture.png` as the profile photo.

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
