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

**Cover photo.** The bot looks at up to 12 Pixabay photos per search and scores them from 1 to 5. It uses only a 4 or 5
that makes sense next to the headline alone, without any readable text or brand logo. Otherwise it tries the next
search, three at most, and then the plain CloudBerry cover. The score and the reason are in `post.json`, and the log
shows them for every photo. `max_cost_photo_usd` limits what the final choice may cost.

**Cost.** Each mode has its own `max_cost_per_run_usd`. In `news`, a call to the AI does not start if it could pass
the limit, and `reserve_usd` is kept for the photo. In `tips`, the cost is only known after each call, so a run can end slightly above it; `max_searches_per_run`
also applies. `max_cost_per_month_usd` is the limit for
a calendar month: no run starts if it could pass it. Only live runs are counted, not previews. Costs are worked out from `prices` in `config.yaml`, so update them if Anthropic changes its prices.

## Setup

**1. Instagram.** In the Instagram app, switch the account to a professional one (Creator or Business).

**2. Instagram token.** The bot uses Meta's
[Instagram API with Unified Login](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/get-started).
You need a business portfolio at business.facebook.com that holds the Instagram account; a Facebook Page is not needed.
- At developers.facebook.com, create an app owned by a business portfolio, with the use case
  *Manage messaging & content on Instagram*. Open *Customize > API setup with Unified login*.
- Create a configuration. The bot needs `instagram_basic` and `instagram_content_publish`; remove the ads and
  comment permissions. Meta lists `instagram_manage_messages` as required, but the bot never uses it. Choose a
  token that does not expire and check it in the preview.
- Under *Generate access tokens*, add the account, accept the invitation in Instagram on the web (*Settings >
  Website permissions > Apps and websites > Tester Invites*) and generate the token. Meta shows it only once.
- App Review is not needed for an account you own.

If the account moves to another portfolio or the app is removed from it, the token stops working and you need a new one.

**3. Claude API key.** Create one at platform.claude.com and add some credit. Set a monthly spend limit.
This is billed separately from a Claude subscription.

**4. GitHub repository.** Create a **public** repository and upload everything here, including the
`.github` folder. It must be public because Instagram downloads the images from it. Your keys stay
hidden in the next step; never put them in a file.

**5. Secrets.** In the repository: Settings > Secrets and variables > Actions. Add:

| Name | Value |
|---|---|
| `ANTHROPIC_API_KEY` | from step 3 |
| `PIXABAY_API_KEY` | free key from pixabay.com/api/docs (log in first), for cover photos |
| `IG_ACCESS_TOKEN` | from step 2 |

On the *Variables* tab of the same page, add `IG_USER_ID`, the numeric ID of the Instagram account. It is not
secret. If you don't know it, run *Check Instagram* without it: the error message tells you.

**6. Your settings.** `config.yaml` is already filled in for CloudBerry. Check the
mode, the audience and the call to action. Use `brand/profile-picture.png` as the profile photo.

## First run

1. Set `paused: true` in `config.yaml`. Previews still work, but nothing is posted.
2. Actions > Check Instagram > Run workflow. It only reads: it shows the account name, how many posts Instagram
   still allows today and the newest post, and fails if the token belongs to another account.
3. Actions > Daily post > Run workflow, with the box **off**. Download `preview` and look at it.
4. Happy with it? Set `paused: false`. From then on the bot posts every day without asking you.

## Every day

| Time in Bratislava | What happens |
|---|---|
| 05:17 | First run: writes and checks the post and puts the images online |
| 06:00 | The post goes out (`publish_time` in `config.yaml`) |
| 06:47 | Backup run: works only if there was no run yet, or it crashed or could not publish |

GitHub can start runs late, sometimes by hours, so an outside service starts the day as well (next section). All these
runs wait in one line and follow the same rule: if today is finished, they do nothing. A late run publishes at once. A run that arrives after midnight does
nothing, because the next day has its own runs. If no run starts at all, there is no post and no e-mail that day.
There is never more than one post a day. If no story passes the checks, there is none, and the backup does not try again.
With the box **on**, *Run workflow* posts immediately, but only if nothing was posted that day.

`posts/last-run.json` shows the date, result and cost of the last live run, and the cost of each month.

**When Instagram has a problem.** After a temporary error (no answer, a fault on Meta's side, a rate limit, an image it
could not download) the bot tries again up to 4 times over about 10 minutes, so the post can come out a little after
06:00. It always looks for the post on Instagram first. Errors about the token, permissions or content are not repeated,
because they need you. Meta's error is saved in `posts/last-run.json` and shown at the top of the failed run.

**Problems.** The run fails, and GitHub e-mails you, when the run crashes, the API credit or a key stops working,
publishing fails, the monthly limit is reached, or there was no post two days in a row. For this, *Actions* must be
switched on under GitHub > Settings > Notifications > System, with e-mail. One day without a story is only a warning.

## Starting it on time with cron-job.org

1. On GitHub: Settings > Developer settings > Fine-grained tokens. Allow only this repository, with only the repository
   permission *Actions: read and write*. This token can also start a run that posts, so keep it secret, and note
   when it expires: after that only GitHub's own, less punctual schedule is left.
2. At cron-job.org, create a job for **05:20 every day, time zone Europe/Bratislava**. A start before 05:00 does nothing.

| Setting | Value |
|---|---|
| URL | `https://api.github.com/repos/simonkohut-ai/cloudberry-autopilot/actions/workflows/daily-post.yml/dispatches` |
| Method | `POST` |
| Header `Accept` | `application/vnd.github+json` |
| Header `Authorization` | `Bearer ` and the token |
| Header `X-GitHub-Api-Version` | `2026-03-10` |
| Header `Content-Type` | `application/json` |
| Body | `{"ref":"main","inputs":{"daily":"true"}}` |

3. Switch on cron-job.org's e-mail for failed jobs. Any answer starting with 2 means that GitHub accepted the start.

In *Run workflow* on GitHub, the box *daily* does the same: a real run for today that waits until 06:00.

## Pausing and stopping it

- **Pause:** open `config.yaml` on GitHub, click the pencil, change `paused: false` to `paused: true` and commit. This
  works until just before 06:00, even if today's post is already prepared. Set it back to `false` to continue.
- **Stop completely:** Actions > Daily post > ... > Disable workflow.
- A post that is already on Instagram has to be deleted in the Instagram app.

## Files

| File | Job |
|---|---|
| `topics.yaml` | the tips, in posting order |
| `config.yaml` | your settings |
| `writer.py` | research, writing, fact-check, corrections |
| `photos.py` | finds a cover photo; Claude scores, picks and describes it |
| `design.py`, `brand/`, `fonts/` | CloudBerry slides |
| `instagram.py` | publishing, with Instagram's own AI label |
| `bot.py` | ties it together, decides whether a run has work, records results |
| `posts/` | every post, and `last-run.json` |
