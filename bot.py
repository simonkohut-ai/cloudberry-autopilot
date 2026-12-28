"""python bot.py create | publish | refresh-token"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
TODAY = datetime.now(ZoneInfo(os.environ.get("BOT_TIMEZONE", "Europe/Bratislava"))).date().isoformat()
FOLDER = ROOT / "posts" / TODAY
FILE = FOLDER / "post.json"


def save(post):
    FILE.write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")


def reject(number, details):
    """Keep a failed draft and its problems, so it can be looked at later."""
    folder = ROOT / "rejected"
    folder.mkdir(exist_ok=True)
    (folder / f"{TODAY}-draft-{number}.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")


def create():
    import photos
    from design import render
    from writer import TOTAL, SkipPost, full_caption, write_post
    if CFG["paused"] and os.environ.get("LIVE") == "true":     # previews still work
        return print("Paused in config.yaml")
    if FILE.exists():
        return print("Today's post already exists")
    old = sorted(ROOT.glob("posts/*/post.json"))[-30:]
    old = [json.loads(p.read_text(encoding="utf-8")) for p in old]
    topics = [p["topic"] for p in old]
    try:
        post = write_post(CFG, TODAY, topics, reject)
        photo, post["photo"] = photos.find(CFG, post, {p["photo"]["id"] for p in old if p.get("photo")})
    except SkipPost as e:
        return print(f"::warning::No post today: {e}")
    finally:
        print(f"Total: {TOTAL['drafts']} drafts, {TOTAL['repairs']} repairs, {TOTAL['in']} tokens in, "
              f"{TOTAL['out']} tokens out, {TOTAL['searches']} web searches")
    post["full_caption"] = full_caption(CFG, post)
    post["images"] = render(CFG, post, FOLDER, photo)
    post["instagram_id"] = None
    save(post)
    print(f"Created: {post['topic']}\n\n{post['full_caption']}")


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
    actions = {"create": create, "publish": publish, "refresh-token": refresh_token}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit(__doc__)
    actions[sys.argv[1]]()
