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
    photo_searches=["cafe owner"], sources=[dict(publisher="A", url="https://www.a.com/x/"),
                                dict(publisher="B", url="https://b.com/y")])
invented = dict(good, sources=[good["sources"][0], dict(publisher="Z", url="https://fake.com/1")])
found = N(type="web_search_tool_result", content=[N(url="https://a.com/x"), N(url="https://b.com/y")])


def turn(*content, stop="end_turn", searches=0):
    blocks = [c if isinstance(c, N) else N(type="text", text=json.dumps(c)) for c in content]
    return N(content=blocks, stop_reason=stop, usage=N(
        input_tokens=1, output_tokens=1, server_tool_use=N(web_search_requests=searches)))


OK = turn({"blocking": [], "minor": []})
MINOR = turn({"blocking": [], "minor": ["repeats itself"]})
NO = turn({"blocking": ["wrong date"], "minor": ["repeats itself"]})
WRITER, CHECKER = bot.CFG["writer_model"], bot.CFG["checker_model"]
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
        post = writer.write_post(bot.CFG, bot.TODAY, [], lambda name, d: rejected.append(d))
    except writer.SkipPost:
        post = None
    assert not replies, "fewer AI calls than expected"
    return post, rejected, list(asked)


def kinds(sent):
    """W = research and writing, F = full fact-check, E = edit without web access."""
    out = ""
    for r in sent:
        check = r["output_config"]["format"]["schema"] is writer.CHECK_SCHEMA
        web = r["tools"][0]["max_uses"] if "tools" in r else 0
        assert r["model"] == (CHECKER if check else WRITER)
        assert not check or web == bot.CFG["check_searches"], "the fact-check must never be cut short"
        out += "F" if check else "W" if web else "E"
    return out


def prompt(request):
    return request["messages"][0]["content"]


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
assert post["cover_title"] == good["cover_title"] and not rejected and kinds(sent) == "WEF"

# A blocking fault is corrected and the whole post is checked again.
fixed = dict(good, closing="Opravené.")
post, rejected, sent = write(turn(found, good), NO, turn(fixed), OK)
assert post["closing"] == "Opravené." and kinds(sent) == "WFEF" and len(rejected) == 1
assert "wrong date" in prompt(sent[2]) and "repeats itself" in prompt(sent[2])
assert "Opravené." in prompt(sent[3]) and prompt(sent[3]).replace("Opravené.", good["closing"]) == prompt(sent[1])

# A correction that breaks the format is repaired, and still fact-checked.
post, rejected, sent = write(turn(found, good), NO, turn(long_title), turn(good), OK)
assert post and kinds(sent) == "WFEEF"

# Minor faults alone do not block.
post, rejected, sent = write(turn(found, good), MINOR)
assert post and not rejected and kinds(sent) == "WF"

# An invented source is removed, even if a repair or correction keeps it or swaps in another one.
fake = dict(publisher="Z", url="https://fake.com/1")
extra = dict(good, sources=[*good["sources"], fake])
swapped = dict(good, sources=[*good["sources"], dict(publisher="Q", url="https://new.com/2")])
for edited in (extra, swapped):
    post, rejected, sent = write(turn(found, extra), turn(edited), NO, turn(edited), OK)
    assert post["sources"] == good["sources"] and kinds(sent) == "WEFEF"
    assert all("fake.com" in prompt(sent[n]) for n in (2, 4)), "the fact-checker must know what was removed"

# After two failed corrections the story is dropped, and the second story must avoid its topic.
other = dict(good, topic="OTHER", cover_title="Iný príbeh")
post, rejected, sent = write(turn(found, good), NO, turn(good), NO, turn(good), NO, turn(found, other), OK)
assert post["topic"] == "OTHER" and kinds(sent) == "WFEFEFWF" and len(rejected) == 3
assert "DIFFERENT" not in prompt(sent[0]) and "DIFFERENT" in prompt(sent[6])
assert good["topic"] in prompt(sent[6]) and good["cover_title"] in prompt(sent[6])

# A failed repair, or only one real source, also moves on to the second story. Two failures mean no post.
post, rejected, sent = write(turn(found, long_title), turn(long_title), turn(found, invented))
assert post is None and kinds(sent) == "WEW" and all(r["format_problems"] for r in rejected) and len(rejected) == 2
post, rejected, sent = write(*[turn(found, good), NO, turn(good), NO, turn(good), NO] * 2)
assert post is None and kinds(sent) == "WFEFEF" * 2 and len(rejected) == 6

# The search limit ends the run without a post, and never shortens or skips a fact-check.
limit = bot.CFG["max_searches_per_run"]
post, rejected, sent = write(turn(found, good, searches=limit - 3))
assert post is None and kinds(sent) == "W"
used = turn({"blocking": ["wrong date"], "minor": []}, searches=limit - 5)
post, rejected, sent = write(turn(found, good, searches=5), used, turn(good))
assert post is None and kinds(sent) == "WFE", "a corrected draft without a re-check must not get through"
post, rejected, sent = write(turn(found, long_title, searches=limit - 6), turn(long_title), turn(found, good), OK)
assert post and sent[2]["tools"][0]["max_uses"] == 2, "research must leave enough searches for the fact-check"

# A reply that does not fit the schema is asked for again, once.
post, rejected, sent = write(turn(stop="schema_enforcement_failed"), turn(found, good), OK)
assert post and kinds(sent) == "WWF"

# The plain cover gets a fixed text. A failed description never stops the post.
assert photos.alt_text(bot.CFG, good, None) == f"Titulná grafika CloudBerry s nadpisom: {good['cover_title']}."
replies[:] = []
assert good["cover_title"] in photos.alt_text(bot.CFG, good, Image.new("RGB", (9, 9)))

SEEN = turn({"description": "Mechanik s telefónom v dielni."})
replies[:] = [turn(found, stop="pause_turn"), turn(invented), turn(found, good), OK, turn({"choice": 2}), SEEN]
asked.clear()
with tempfile.TemporaryDirectory() as tmp:
    bot.ROOT = Path(tmp)
    bot.FOLDER = bot.ROOT / "posts" / bot.TODAY
    bot.FILE = bot.FOLDER / "post.json"

    bot.CFG["paused"], os.environ["LIVE"] = True, "true"
    bot.create()
    assert not bot.FILE.exists(), "a paused bot must not create live posts"
    os.environ["LIVE"] = "false"
    bot.create()
    assert not replies, "the invented source should have forced a second story"
    assert "description" in str(asked[-1]["output_config"]) and "choice" in str(asked[-2]["output_config"])
    assert asked[-1]["model"] == CHECKER and asked[-1]["messages"][0]["content"][0]["type"] == "image"
    draft = json.loads(bot.FILE.read_text(encoding="utf-8"))
    assert draft["photo"]["id"] == 2 and "Foto: Autor 2 / Pixabay" in draft["full_caption"]
    assert draft["alt_text"] == f"Mechanik s telefónom v dielni, s nadpisom: {good['cover_title']}."
    assert "fake.com" in next((bot.ROOT / "rejected").glob("*.json")).read_text(encoding="utf-8")
    bot.publish()
    assert not posts, "a paused bot must never publish"

    bot.CFG["paused"] = False
    accepted = bot.FILE.rename(bot.ROOT / "accepted.json")
    replies[:] = [turn(found, good), NO, turn(good), NO, turn(good), NO] * 2        # the fact-checker rejects everything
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
