"""python bot.py create | feeds | publish | refresh-token"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).parent


def config(mode=None):
    """config.yaml, with the settings of the chosen mode on top."""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    cfg["mode"] = mode or cfg["mode"]
    return {**cfg, **cfg["modes"][cfg["mode"]]}


CFG = config()
TODAY = datetime.now(ZoneInfo(os.environ.get("BOT_TIMEZONE", "Europe/Bratislava"))).date().isoformat()
FOLDER = ROOT / "posts" / TODAY
FILE = FOLDER / "post.json"
TOPICS = yaml.safe_load((ROOT / "topics.yaml").read_text(encoding="utf-8"))
TRIES = 2               # tips to try per run


def save(post):
    FILE.write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")


def reject(name, details):
    """Keep a failed draft and its problems, so it can be looked at later."""
    folder = ROOT / "rejected"
    folder.mkdir(exist_ok=True)
    (folder / f"{TODAY}-{name}.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")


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


def create():
    import photos
    from design import render
    from writer import LOG, TOTAL, SkipPost, full_caption, print_totals, write_news, write_tip
    if CFG["paused"] and os.environ.get("LIVE") == "true":     # previews still work
        return print("Paused in config.yaml")
    if FILE.exists():
        return print("Today's post already exists")
    TOTAL.clear()
    LOG.clear()
    old = sorted(ROOT.glob("posts/*/post.json"))
    old = [json.loads(p.read_text(encoding="utf-8")) for p in old]
    topics = next_topics({p["topic"] for p in old})
    if CFG["mode"] == "tips" and not topics:
        return print("::warning::No post today: every topic in topics.yaml has been used. Add new ones.")
    post = None
    try:
        post = (write_tip(CFG, TODAY, topics[:TRIES], reject, failed) if CFG["mode"] == "tips"
                else write_news(CFG, TODAY, old, reject))
        photo, post["photo"] = photos.find(CFG, post, {p["photo"]["id"] for p in old if p.get("photo")})
        post["alt_text"] = photos.alt_text(CFG, post, photo)
    except SkipPost as e:
        if post:                # approved, but the cost limit was reached at the photo
            reject("stopped", {"reason": str(e), "draft": post})
        return print(f"::warning::No post today: {e}")
    finally:
        print_totals()
    post["full_caption"] = full_caption(CFG, post)
    post["images"] = render(CFG, post, FOLDER, photo)
    post["instagram_id"] = None
    save(post)
    print(f"Created: {post['topic']}\n\n{post['full_caption']}")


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


def publish():
    from instagram import Instagram
    if CFG["paused"] or not FILE.exists():
        return print("Nothing to publish")
    post = json.loads(FILE.read_text(encoding="utf-8"))
    if post["instagram_id"]:
        return print("Already published today")
    base = f"{os.environ['IMAGE_BASE_URL'].rstrip('/')}/posts/{TODAY}"
    urls = [f"{base}/{n}.jpg" for n in range(1, post["images"] + 1)]
    alts = [post["alt_text"], *(f"{s['title']}. {s['body']}" for s in post["slides"]), f"{post['closing']} {CFG['call_to_action']}"]
    ig = Instagram(os.environ["IG_ACCESS_TOKEN"], CFG["instagram_api_version"])
    post["instagram_id"] = ig.publish(urls, post["full_caption"], alts)
    save(post)
    print("Published", post["instagram_id"])


def refresh_token():
    from instagram import refresh
    sys.stdout.write(refresh(os.environ["IG_ACCESS_TOKEN"]))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")        # Slovak letters on Windows
    actions = {"create": create, "feeds": feeds, "publish": publish, "refresh-token": refresh_token}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit(__doc__)
    actions[sys.argv[1]]()
