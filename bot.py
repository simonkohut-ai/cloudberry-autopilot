"""python bot.py create | feeds | publish | check-instagram   (the workflow also uses: start | wait | report)"""
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).parent


def config(mode=None):
    """config.yaml, with the settings of the chosen mode on top."""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    cfg["mode"] = mode or cfg["mode"]
    return {**cfg, **cfg["modes"][cfg["mode"]]}


def now():
    return datetime.now(ZoneInfo(os.environ.get("BOT_TIMEZONE", "Europe/Bratislava")))


CFG = config()
TODAY = os.environ.get("BOT_DATE") or now().date().isoformat()      # one date for the whole run, also past midnight
FOLDER = ROOT / "posts" / TODAY
FILE = FOLDER / "post.json"
TOPICS = yaml.safe_load((ROOT / "topics.yaml").read_text(encoding="utf-8"))
TRIES = 2               # tips to try per run
WARNING = "NESCHVALENE" # written across every slide of a sample that was not approved


DAILY = ("schedule", "external")         # started by GitHub, or by cron-job.org with daily=true
EARLIEST = "05:00"      # a daily run before this is yesterday's, started late by GitHub
FINISHED = ("published", "no story", "monthly limit")       # a day with one of these results needs no other run


def save(post):
    FILE.write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")


def reject(name, details):
    """Keep a failed draft and its problems, so it can be looked at later."""
    folder = ROOT / "rejected"
    folder.mkdir(exist_ok=True)
    (folder / f"{TODAY}-{name}.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")


# --- live runs: what happened today, what it cost, and what the owner must hear of ---------------------

def last_run():
    file = ROOT / "posts" / "last-run.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def run_id():
    return f"{os.environ.get('GITHUB_RUN_ID', 'local')}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}"


def record(result, detail="", cost=0.0, problem=None, error=None):
    """Save the result of a live run. A problem makes the workflow fail at the end, so GitHub sends an e-mail."""
    if os.environ.get("LIVE") != "true":
        return
    old = last_run()
    costs = dict(old.get("costs", {}))
    costs[TODAY[:7]] = round(costs.get(TODAY[:7], 0) + cost, 4)
    if old.get("run") == run_id():              # a later step of the same run keeps what an earlier one found
        cost += old.get("cost", 0)
        problem = "; ".join(p for p in (old.get("problem"), problem) if p) or None
    (ROOT / "posts").mkdir(exist_ok=True)
    (ROOT / "posts" / "last-run.json").write_text(json.dumps({
        "date": TODAY, "result": result, "detail": detail, "problem": problem, "instagram_error": error, "cost": round(cost, 4),
        "started_by": os.environ.get("TRIGGER", "local"), "run": run_id(),
        "saved_at": now().isoformat(timespec="seconds"), "costs": costs}, ensure_ascii=False, indent=2), encoding="utf-8")


def posted(day):
    file = ROOT / "posts" / day / "post.json"
    return file.exists() and bool(json.loads(file.read_text(encoding="utf-8")).get("instagram_id"))


def no_post(reason):
    """One day without a post is a warning, two in a row are a problem."""
    print(f"::warning::No post today: {reason}")
    yesterday = (date.fromisoformat(TODAY) - timedelta(days=1)).isoformat()
    return None if posted(yesterday) else f"no post two days in a row ({yesterday} and {TODAY}): {reason}"


def explain(error):
    """A short reason for the owner. Other messages stay in the log only."""
    text, name = str(error).lower(), type(error).__name__
    if "credit balance" in text or "billing" in text:
        return "the Claude API credit is used up"
    if name in ("AuthenticationError", "PermissionDeniedError") or "api_key" in text:
        return "the Claude API key does not work"
    return f"the run crashed ({name})"


def start():
    """Decide whether this run has anything to do. Every daily run follows the same rule, so it does not
    matter which one comes first, how many there are or how late they start."""
    last, go = last_run(), True
    if os.environ.get("TRIGGER") in DAILY:
        if CFG["paused"]:
            go = print("Paused in config.yaml")
        elif now().strftime("%H:%M") < EARLIEST:
            go = print(f"Before {EARLIEST} this counts as yesterday's run, started late. Today's runs come later.")
        elif posted(TODAY) or (last.get("date") == TODAY and last.get("result") in FINISHED):
            go = print(f"Nothing to do, today is finished: {last.get('result') if last.get('date') == TODAY else 'published'}")
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as f:
        f.write(f"BOT_DATE={TODAY}\nGO={'false' if go is None else 'true'}\n")


def seconds_left(at):
    """Seconds from this moment until publish_time today, 0 if it has passed. Correct on clock-change days too."""
    hour, minute = map(int, CFG["publish_time"].split(":"))
    y, m, d = map(int, TODAY.split("-"))
    target = datetime(y, m, d, hour, minute, tzinfo=ZoneInfo("Europe/Bratislava"))
    return max(0.0, (target.astimezone(timezone.utc) - at.astimezone(timezone.utc)).total_seconds())


def wait():
    """Hold a finished post until publish_time."""
    if CFG["paused"] or not FILE.exists() or posted(TODAY):
        return print("Nothing to wait for")
    left = seconds_left(now())
    print(f"Waiting {left / 60:.0f} minutes, until {CFG['publish_time']}" if left else "It is time to publish")
    time.sleep(left)


def report():
    """Fail the workflow if this run found a problem."""
    last = last_run()
    if last.get("run") == run_id() and last.get("problem"):
        print(f"::error::{last['problem']}")
        sys.exit(1)


def failed_topics():
    file = ROOT / "posts" / "failed.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else []


def failed(topic):
    """In a live run, put a failed topic behind the unused ones. A preview changes nothing."""
    if os.environ.get("LIVE") == "true":
        topics = [t for t in failed_topics() if t != topic] + [topic]
        (ROOT / "posts" / "failed.json").write_text(
            json.dumps(topics, ensure_ascii=False, indent=2), encoding="utf-8")


def next_topics(used):
    """Unused topics in the order of topics.yaml, then the ones that failed before, oldest failure first."""
    behind = failed_topics()
    free = [t for t in TOPICS if t not in used]
    return [t for t in free if t not in behind] + [t for t in behind if t in free]


def sample(used_photos):
    """In a preview without an approved draft, draw the best one with a warning on it, so there is something to learn from.

    It goes to rejected/, never to posts/, and publish() refuses anything that create() did not mark as approved.
    """
    import photos
    from design import render
    from writer import SkipPost, best_draft, full_caption, print_totals
    post = best_draft()
    if os.environ.get("LIVE") == "true" or not post:
        return
    photo, post = None, dict(post, approved=False, status=WARNING)
    try:
        try:
            photo, post["photo"] = photos.find(CFG, post, used_photos)
            post["alt_text"] = photos.alt_text(CFG, post, photo)
        except SkipPost as e:
            print(f"::warning::Sample without the full photo step: {e}")
            post["alt_text"] = photos.alt_text(CFG, post, None) if photo is None else f"Fotografia. {post['cover_title']}"
        post["full_caption"] = f"{WARNING}\n\n{full_caption(CFG, post)}"
        folder = ROOT / "rejected" / WARNING / TODAY
        render(CFG, post, folder, photo, warning=WARNING)
        (folder / "sample.json").write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Sample that was NOT approved: {post['topic']}\n\n{post['full_caption']}\n\nAlt text: {post['alt_text']}")
    except Exception as e:              # a sample must never break the run
        print(f"::warning::The sample could not be drawn ({type(e).__name__})")
    print_totals()


def create():
    """Make today's post, and record how it went if this is a live run."""
    import photos
    from writer import TOTAL
    if CFG["paused"] and os.environ.get("LIVE") == "true":     # previews still work
        return print("Paused in config.yaml")
    if FILE.exists():
        return print("Today's post already exists")
    spent = last_run().get("costs", {}).get(TODAY[:7], 0)
    if spent + CFG["max_cost_per_run_usd"] > CFG["max_cost_per_month_usd"]:
        problem = (f"the monthly limit is reached: ${spent:.2f} spent in {TODAY[:7]}, and one more run could pass "
                   f"${CFG['max_cost_per_month_usd']:.2f}")
        record("monthly limit", problem, problem=problem)
        return print(f"::warning::No post today: {problem}")
    TOTAL.clear()
    photos.PROBLEMS.clear()
    try:
        post, reason = make()
    except Exception as e:
        record("crashed", explain(e), TOTAL["cost"], explain(e))
        raise
    problem = "; ".join(dict.fromkeys(photos.PROBLEMS)) or None
    if post:
        record("created", post["topic"], TOTAL["cost"], problem)
    else:
        record("no story", reason, TOTAL["cost"], no_post(reason))


def make():
    """Return (post, None), or (None, why there is no post)."""
    import photos
    from design import render
    from writer import DRAFTS, LOG, SkipPost, full_caption, print_totals, write_news, write_tip
    LOG.clear()
    DRAFTS.clear()
    old = sorted(ROOT.glob("posts/*/post.json"))
    old = [json.loads(p.read_text(encoding="utf-8")) for p in old]
    topics = next_topics({p["topic"] for p in old})
    if CFG["mode"] == "tips" and not topics:
        return None, "every topic in topics.yaml has been used. Add new ones."
    post, used_photos = None, {p["photo"]["id"] for p in old if p.get("photo")}
    try:
        post = (write_tip(CFG, TODAY, topics[:TRIES], reject, failed) if CFG["mode"] == "tips"
                else write_news(CFG, TODAY, old, reject))
        photo, post["photo"] = photos.find(CFG, post, used_photos)
        post["alt_text"] = photos.alt_text(CFG, post, photo)
    except SkipPost as e:
        if post:                # approved, but the cost limit was reached at the photo
            reject("stopped", {"reason": str(e), "draft": post})
        else:
            sample(used_photos)
        return None, str(e)
    finally:
        print_totals()
    post["full_caption"] = full_caption(CFG, post)
    post["images"] = render(CFG, post, FOLDER, photo)
    post["instagram_id"] = None
    post["approved"] = True             # only here, after the fact-check
    save(post)
    print(f"Created: {post['topic']}\n\n{post['full_caption']}")
    return post, None


def feeds():
    """Show the news candidates and test the newest five. Free: no Claude API calls."""
    import news
    cfg = config("news")
    old = [json.loads(p.read_text(encoding="utf-8")) for p in ROOT.glob("posts/*/post.json")]
    used = {news.key(s["url"]) for p in old for s in p.get("sources", [])}
    everything, broken = news.read_feeds(cfg)
    for days in cfg["news_days"]:
        articles = news.recent(everything, days, used)
        if len(articles) >= cfg["min_articles"]:
            break
    for a in articles:
        kind = "official" if a["official"] else "media"
        print(f"{a['date'].astimezone(ZoneInfo('Europe/Bratislava')):%Y-%m-%d %H:%M}  {a['publisher']} ({kind})  {a['title']}")
    print(f"\n{len(articles)} articles from the last {days} days, {len(cfg['feeds']) - len(broken)} of {len(cfg['feeds'])} feeds work")
    for name, problem in broken.items():
        print(f"  {name}: {problem}")
    print("\nText of the newest five:")
    for a in articles[:5]:
        try:
            result = f"readable, {len(news.read_article(a).split())} words"
        except news.Unreadable as e:
            result = f"NOT readable: {e}"
        print(f"  {a['publisher']}: {a['title']}\n    {result}")


def instagram():
    from instagram import Instagram
    return Instagram(os.environ.get("IG_ACCESS_TOKEN", ""), os.environ.get("IG_USER_ID", ""), CFG["instagram_api_version"])


def publish():
    if CFG["paused"] or not FILE.exists():
        return print("Nothing to publish")
    post = json.loads(FILE.read_text(encoding="utf-8"))
    if post.get("approved") is not True or post.get("status") == WARNING:
        record("publish failed", "not approved", problem="today's post was not approved, so it was not published")
        return print("::warning::Not published: this post was not approved")
    if post["instagram_id"]:
        return print("Already published today")
    from instagram import retry
    ig = None
    try:
        base = f"{os.environ['IMAGE_BASE_URL'].rstrip('/')}/posts/{TODAY}"
        urls = [f"{base}/{n}.jpg" for n in range(1, post["images"] + 1)]
        alts = [post["alt_text"], *(f"{s['title']}. {s['body']}" for s in post["slides"]), f"{post['closing']} {CFG['call_to_action']}"]
        ig = instagram()
        ig.carousel = post.get("container")         # sent by an earlier run that did not finish

        def step():
            ig.check(CFG["instagram_username"])     # never post to another account
            return ig.publish(urls, post["full_caption"], alts)     # looks for the post there first
        post["instagram_id"] = retry(step)
    except Exception as e:
        error, tries = getattr(e, "saved", None), getattr(e, "tries", 1)
        problem = f"publishing to Instagram failed after {tries} {'try' if tries == 1 else 'tries'}: "
        record("publish failed", type(e).__name__, error=error and {**error, "temporary": e.temporary, "tries": tries},
               problem=problem + (str(e) if error else "see the error in the log"))
        if ig and ig.carousel:
            save({**post, "container": ig.carousel})
        raise
    post.pop("container", None)
    save(post)
    record("published", post["topic"])
    print("Published", post["instagram_id"])


def check_instagram():
    """Read-only: show the account, how many posts are left and the newest post. Publishes nothing."""
    import requests
    try:
        ig = instagram()
        print("Connected to", ig.check(CFG["instagram_username"]))
        left, total = ig.remaining()
        print(f"{left} of {total} posts left in the last 24 hours")
        post = ig.latest()
        if not post:
            return print("No posts on the account yet")
        print(f"Latest post: {post['id']}, {post.get('media_type')}, {len(post.get('children', {}).get('data', []))} slides, "
              f"{post.get('timestamp')}, AI label: {post['is_ai_generated']}\n{post.get('permalink')}\n{post.get('caption')}")
    except (RuntimeError, requests.RequestException) as e:
        sys.exit(f"Instagram check failed: {e}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")        # Slovak letters on Windows
    actions = {"start": start, "wait": wait, "report": report, "create": create, "feeds": feeds, "publish": publish, "check-instagram": check_instagram}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit(__doc__)
    actions[sys.argv[1]]()
