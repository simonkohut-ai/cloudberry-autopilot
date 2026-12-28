"""Offline end-to-end test: simulated AI replies and a simulated Instagram server."""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace as N
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).parents[1]))
posts, calls, captions = [], [], {}


class FakeInstagram(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, data, code=200):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.endswith("/me"):
            self.reply({"user_id": "77", "username": "x"})
        elif path.endswith("/media"):
            self.reply({"data": posts})
        else:
            self.reply({"status_code": "FINISHED"})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["content-length"])).decode()
        q = {k: v[0] for k, v in parse_qs(raw).items()}
        calls.append(q)
        new = str(len(calls))
        if self.path.endswith("media_publish"):     # goes out, but reports an error
            posts.append({"id": "P" + new, "caption": captions[q["creation_id"]]})
            return self.reply({"error": "timeout"}, 500)
        captions[new] = q.get("caption")
        self.reply({"id": new})


server = HTTPServer(("127.0.0.1", 0), FakeInstagram)
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ.update(IG_HOST=f"http://127.0.0.1:{server.server_port}", IG_ACCESS_TOKEN="test",
                  IMAGE_BASE_URL="https://example.com/repo/sha", NO_PROXY="127.0.0.1", LIVE="false")

import io

from PIL import Image

import bot
import instagram
import photos
import writer

instagram.time.sleep = lambda s: None
good = dict(
    found_good_story=True, topic="TEST", cover_title="Čo si zákazník všimne na webe ako prvé",
    cover_subtitle="Ukážka", slides=[dict(title=f"Bod {i}", body="Krátky text.") for i in (1, 2, 3)],
    closing="Vyskúšajte to dnes.", caption="Ukážka. Zdroje: A, B.", hashtags=["#web", "malé firmy"],
    alt_text="Ukážka", photo_searches=["cafe owner"], sources=[dict(publisher="A", url="https://www.a.com/x/"),
                                dict(publisher="B", url="https://b.com/y")])
invented = dict(good, sources=[good["sources"][0], dict(publisher="Z", url="https://fake.com/1")])
found = N(type="web_search_tool_result", content=[N(url="https://a.com/x"), N(url="https://b.com/y")])


def turn(*content, stop="end_turn"):
    blocks = [c if isinstance(c, N) else N(type="text", text=json.dumps(c)) for c in content]
    return N(content=blocks, stop_reason=stop, usage=N(input_tokens=1, output_tokens=1))


OK, NO = turn({"approved": True, "problems": []}), turn({"approved": False, "problems": ["wrong claim"]})
replies, asked = [], []


def answer(**k):
    asked.append(k)
    return replies.pop(0)


writer.anthropic.Anthropic = lambda: N(messages=N(create=answer))


def write(*script):
    """Run the writer on scripted replies. Returns (post or None, rejected drafts, requests made)."""
    replies[:], rejected = script, []
    asked.clear()
    writer.TOTAL.clear()
    try:
        post = writer.write_post(bot.CFG, bot.TODAY, [], lambda n, d: rejected.append(d))
    except writer.SkipPost:
        post = None
    assert not replies, "fewer AI calls than expected"
    return post, rejected, list(asked)


def is_check(request):
    return request["output_config"]["format"]["schema"] is writer.CHECK_SCHEMA and "tools" in request



jpeg = io.BytesIO()
Image.new("RGB", (400, 500), "#88aa77").save(jpeg, "JPEG")
hits = [dict(id=i, user=f"Autor {i}", pageURL="https://pixabay.com/photos/x", webformatURL="https://pixabay.com/get/m.jpg",
             largeImageURL="https://pixabay.com/get/o.jpg") for i in (1, 2)]
photos.requests = N(get=lambda url, **k: N(raise_for_status=lambda: None, content=jpeg.getvalue(),
                                           json=lambda: {"hits": hits}))
os.environ["PIXABAY_API_KEY"] = "test"

# A too-long title is repaired without web access, and still fact-checked.
long_title = dict(good, cover_title="x" * 76)
post, rejected, sent = write(turn(found, long_title), turn(good), OK)
assert post["cover_title"] == good["cover_title"] and not rejected
assert len(sent) == 3 and "tools" in sent[0] and "tools" not in sent[1] and is_check(sent[2])
assert writer.TOTAL["drafts"] == writer.TOTAL["repairs"] == 1

# A repaired draft that the fact-checker rejects does not get through.
post, rejected, sent = write(turn(found, long_title), turn(good), NO, turn(found, good), OK)
assert post and len(rejected) == 1 and rejected[0]["before_repair"]["cover_title"] == "x" * 76

# A failed repair moves on to the next draft, without a fact-check.
post, rejected, sent = write(turn(found, long_title), turn(long_title), turn(found, good), OK)
assert post and len(rejected) == 1 and sum(map(is_check, sent)) == 1

# An invented source is removed, even if the repair keeps it or swaps in another one.
fake = dict(publisher="Z", url="https://fake.com/1")
extra = dict(good, sources=[*good["sources"], fake])
for repaired in (extra, dict(good, sources=[*good["sources"], dict(publisher="Q", url="https://new.com/2")])):
    post, rejected, sent = write(turn(found, extra), turn(repaired), OK)
    assert post["sources"] == good["sources"] and is_check(sent[2])
    assert "fake.com" in sent[2]["messages"][0]["content"], "the fact-checker must know what was removed"

# With only one real source left there is nothing to repair: write a new draft.
post, rejected, sent = write(turn(found, invented), turn(found, good), OK)
assert post["sources"] == good["sources"] and all("tools" in s for s in sent)

# Three failures mean no post.
post, rejected, sent = write(turn(found, good), NO, turn(found, long_title), turn(long_title), turn(found, invented))
assert post is None and len(rejected) == 3 and all(r["problems"] for r in rejected)

replies[:] = [turn(found, stop="pause_turn"), turn(invented), turn(found, good), OK, turn({"choice": 2})]
with tempfile.TemporaryDirectory() as tmp:
    bot.ROOT = Path(tmp)
    bot.FOLDER = bot.ROOT / "posts" / bot.TODAY
    bot.FILE = bot.FOLDER / "post.json"

    bot.CFG["paused"], os.environ["LIVE"] = True, "true"
    bot.create()
    assert not bot.FILE.exists(), "a paused bot must not create live posts"
    os.environ["LIVE"] = "false"
    bot.create()
    assert not replies, "the invented source should have forced a second draft"
    draft = json.loads(bot.FILE.read_text(encoding="utf-8"))
    assert draft["photo"]["id"] == 2 and "Foto: Autor 2 / Pixabay" in draft["full_caption"]
    assert "fake.com" in next((bot.ROOT / "rejected").glob("*.json")).read_text(encoding="utf-8")
    bot.publish()
    assert not posts, "a paused bot must never publish"

    bot.CFG["paused"] = False
    accepted = bot.FILE.rename(bot.ROOT / "accepted.json")
    replies[:] = [turn(found, good), NO] * 3        # the fact-checker rejects everything
    bot.create()
    bot.publish()
    assert not replies and not bot.FILE.exists() and not posts, "a rejected draft must not be published"
    accepted.rename(bot.FILE)

    bot.publish()
    assert len(posts) == 1
    saved = json.loads(bot.FILE.read_text(encoding="utf-8"))
    bot.save(dict(saved, instagram_id=None))        # as if the run had died before saving
    bot.publish()
    assert len(posts) == 1, "posted twice"
    assert sum("image_url" in c for c in calls) == saved["images"] == 5

print("ALL TESTS PASSED")
