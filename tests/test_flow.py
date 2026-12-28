"""Offline end-to-end test: simulated AI replies and a simulated Instagram server."""
import contextlib
import json
import os
import sys
import tempfile
import threading
from datetime import date, timedelta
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
    can_write=True, decline_reason="", topic="Google spustil ukážku", cover_title="Čo si zákazník všimne na webe ako prvé",
    cover_subtitle="Ukážka", slides=[dict(title=f"Bod {i}", body="Krátky text.") for i in (1, 2, 3)],
    closing="Vyskúšajte to dnes.", caption="Ukážka.", hashtags=["#web", "malé firmy"],
    photo_searches=["cafe owner"], sources=[dict(publisher="A", url="https://www.a.com/x/"),
                                dict(publisher="B", url="https://b.com/y")],
    claims=[dict(claim="Tvrdenie A", source_url="https://a.com/x"), dict(claim="Tvrdenie B", source_url="https://b.com/y")])
invented = dict(good, sources=[good["sources"][0], dict(publisher="Z", url="https://fake.com/1")])
A, B = "https://a.com/x", "https://b.com/y"


def listed(*urls):
    """Search results."""
    return [N(type="web_search_tool_result", content=[N(url=u) for u in urls])]


def opened(*urls, error=None):
    """Pages opened with web fetch, or failed attempts."""
    out = []
    for u in urls:
        result = (N(type="web_fetch_tool_result_error", error_code=error) if error else
                  N(type="web_fetch_result", url=u, content=N(source=N(type="text", data="Text stránky. " * 50))))
        out += [N(type="server_tool_use", name="web_fetch", id=u, input={"url": u}),
                N(type="web_fetch_tool_result", tool_use_id=u, content=result)]
    return out


found = listed(A, B) + opened(A, B)


def turn(*content, stop="end_turn", searches=0, tokens=1):
    flat = [x for c in content for x in (c if isinstance(c, list) else [c])]
    blocks = [c if isinstance(c, N) else N(type="text", text=json.dumps(c)) for c in flat]
    return N(content=blocks, stop_reason=stop, usage=N(
        input_tokens=tokens, output_tokens=1, server_tool_use=N(web_search_requests=searches)))


def verdict(*blocking, minor=(), pages=(A, B), failed=(), useless=(), **k):
    """The fact-checker's reply after opening the pages."""
    return turn(opened(*pages) + opened(*failed, error="url_not_accessible"),
                {"blocking": blocking, "minor": minor, "unsupporting_sources": useless}, **k)


TIPS, NEWS = bot.config("tips"), bot.config("news")
bot.CFG = TIPS
OK = verdict()
MINOR = verdict(minor=["repeats itself"])
NO = verdict("wrong date", minor=["repeats itself"])
WRITER, CHECKER = bot.CFG["writer_model"], bot.CFG["checker_model"]
replies, asked, dropped = [], [], []


def answer(**k):
    asked.append(k)
    return replies.pop(0)


writer.anthropic.Anthropic = lambda: N(messages=N(create=answer))


def write(*script, news=False, old=(), cfg=None):
    """Run the writer on scripted replies. Returns (post or None, rejected drafts, requests made)."""
    replies[:], rejected = script, []
    asked.clear()
    dropped.clear()
    writer.TOTAL.clear()
    try:
        keep = lambda name, d: rejected.append(d)
        post = (writer.write_news(cfg or NEWS, bot.TODAY, old, keep) if news else
                writer.write_tip(cfg or TIPS, bot.TODAY, ["TOPIC 1", "TOPIC 2"], keep, dropped.append))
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

# After two failed corrections the topic is dropped and the next one is tried.
post, rejected, sent = write(turn(found, good), NO, turn(good), NO, turn(good), NO, turn(found, good), OK)
assert post["topic"] == "TOPIC 2" and kinds(sent) == "WFEFEFWF" and len(rejected) == 3 and dropped == ["TOPIC 1"]
assert "TOPIC 1" in prompt(sent[0]) and "TOPIC 2" in prompt(sent[6]) and "TOPIC 1" not in prompt(sent[6])

# A failed repair, or too few real sources, also moves on. Two failures mean no post.
post, rejected, sent = write(turn(found, long_title), turn(long_title), turn(found, invented))
assert post is None and kinds(sent) == "WEW" and all(r["format_problems"] for r in rejected) and len(rejected) == 2
post, rejected, sent = write(*[turn(found, good), NO, turn(good), NO, turn(good), NO] * 2)
assert post is None and kinds(sent) == "WFEFEF" * 2 and len(rejected) == 6 and dropped == ["TOPIC 1", "TOPIC 2"]

# A declined topic moves on to the next one. The reason and the searches are kept.
query = N(type="server_tool_use", name="web_search", input={"query": "firemný profil"})
decline = dict(good, can_write=False, decline_reason="nothing reliable")
post, rejected, sent = write(turn(query, found, decline), turn(found, good), OK)
assert post["topic"] == "TOPIC 2" and kinds(sent) == "WWF" and dropped == ["TOPIC 1"]
assert rejected[0]["reason"] == "nothing reliable" and rejected[0]["topic"] == "TOPIC 1"
assert rejected[0]["web"][0] == f"search ({WRITER}): firemný profil"

# So does a refusal by the model, also with a reason.
post, rejected, sent = write(turn(stop="refusal"), turn(found, good), OK)
assert post["topic"] == "TOPIC 2" and "refusal" in rejected[0]["reason"] and dropped == ["TOPIC 1"]

# One official source is enough; one unofficial source or a look-alike is not.
for url, enough in (("https://support.google.com/business/answer/1", True), ("https://www.sk-cert.sk/x", True),
                    ("https://a.com/x", False), ("https://support.google.com.example.com/x", False),
                    ("https://notsupport.google.com/x", False), ("https://google.com/x", False),
                    ("https://support.google.com@example.com/x", False), ("https://example.com/support.google.com", False)):
    single = dict(good, sources=[dict(publisher="P", url=url)], claims=[dict(claim="Tvrdenie", source_url=url)])
    reply = turn(listed(url), opened(url), single)
    post, rejected, sent = write(*((reply, verdict(pages=[url])) if enough else [reply] * 2))
    assert bool(post) == enough and kinds(sent) == ("WF" if enough else "WW"), url
# An official address that was not in the search results does not count.
single = dict(good, sources=[dict(publisher="Google", url="https://support.google.com/made-up")],
              claims=[dict(claim="Tvrdenie", source_url="https://support.google.com/made-up")])
post, rejected, sent = write(turn(found, single), turn(found, single))
assert post is None and kinds(sent) == "WW"

# The search limit ends the run without a post, and never shortens or skips a fact-check.
limit, check = bot.CFG["max_searches_per_run"], bot.CFG["check_searches"]
post, rejected, sent = write(turn(found, good, searches=limit - check + 1))
assert post is None and kinds(sent) == "W" and dropped == ["TOPIC 1"] and "limit" in rejected[0]["reason"]
used = verdict("wrong date", searches=limit - check)
post, rejected, sent = write(turn(found, good, searches=1), used, turn(fixed))
assert post is None and kinds(sent) == "WFE", "a corrected draft without a re-check must not get through"
assert rejected[-1]["draft"]["closing"] == "Opravené."
post, rejected, sent = write(turn(found, long_title, searches=limit - check - 1), turn(long_title), turn(found, good), OK)
assert post and sent[2]["tools"][0]["max_uses"] == 1, "research must leave enough searches for the fact-check"
post, rejected, sent = write(turn(found, long_title, searches=limit - check), turn(long_title))
assert post is None and dropped == ["TOPIC 1"], "a topic that never started has not failed"

# A reply that does not fit the schema is asked for again, once.
post, rejected, sent = write(turn(stop="schema_enforcement_failed"), turn(found, good), OK)
assert post and kinds(sent) == "WWF"

# --- Reading the sources ---
GOOGLE = "https://support.google.com/business/answer/9"
official = dict(good, sources=[dict(publisher="Google", url=GOOGLE), good["sources"][1]],
                claims=[dict(claim="Tvrdenie G", source_url=GOOGLE), dict(claim="Tvrdenie B", source_url=B)])
both = listed(GOOGLE, B) + opened(GOOGLE, B)

# Writer and checker get the page reader, with limits. The checker is told the pages and the claims.
post, rejected, sent = write(turn(both, official), verdict(pages=[GOOGLE, B]))
assert post and kinds(sent) == "WF"
for r in sent:
    assert r["tools"][1] == {"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 4, "max_content_tokens": 8000}
assert all(x in prompt(sent[1]) for x in (GOOGLE, B, "Tvrdenie G", "Tvrdenie B"))

# A source the writer did not open, or could not open, is refused, even if it was in the search results.
for unread in ([], opened(B, error="url_not_allowed"), [*opened(B)[:1]]):
    post, rejected, sent = write(*[turn(listed(A, B), opened(A), unread, good)] * 2)
    assert post is None and kinds(sent) == "WW" and f"source was not opened: {B}" in rejected[0]["format_problems"]
    only = dict(official, sources=official["sources"][:1], claims=official["claims"][:1])
    post, rejected, sent = write(turn(listed(GOOGLE, B), opened(GOOGLE), unread, official), turn(only), verdict(pages=[GOOGLE]))
    assert post["sources"] == official["sources"][:1] and kinds(sent) == "WEF"

# Every claim needs one of the post's sources, and the list cannot be empty.
for claims in ([], [dict(claim="Tvrdenie", source_url="https://fake.com/1")]):
    post, rejected, sent = write(turn(found, dict(good, claims=claims)), turn(good), OK)
    assert post and kinds(sent) == "WEF"

# A claim that an opened page supports passes, without any search and even if its second page is down.
twice = dict(official, claims=[*official["claims"], dict(claim="Tvrdenie B", source_url=GOOGLE)])
post, rejected, sent = write(turn(both, twice), verdict(pages=[GOOGLE], failed=[B]))
assert post and not rejected and kinds(sent) == "WF"

# A claim that relies only on a page the checker could not open is blocking, even if the model approves it.
post, rejected, sent = write(turn(both, official), verdict(pages=[GOOGLE], failed=[B]), turn(only), verdict(pages=[GOOGLE, B]))
assert post and kinds(sent) == "WFEF" and "Tvrdenie B" in rejected[0]["blocking"][0]
post, rejected, sent = write(*[turn(found, good), verdict(pages=[], failed=[A, B])] * 2)
assert post is None and kinds(sent) == "WFWF", "with no readable source a correction cannot help"

# A checker that did not even try to open every page is asked once more. After that it is blocking.
post, rejected, sent = write(turn(both, official), verdict(pages=[GOOGLE]), verdict(pages=[GOOGLE, B]))
assert post and kinds(sent) == "WFF"
post, rejected, sent = write(*[turn(found, good), verdict(pages=[]), verdict(pages=[])] * 2)
assert post is None and kinds(sent) == "WFFWFF"

# A correction keeps good sources. Only an opened page that does not support the post is removed.
pages = dict(pages=[GOOGLE, B])
post, rejected, sent = write(turn(both, official), verdict("wrong date", **pages), turn(only), verdict(**pages))
assert post["sources"] == official["sources"], "a correction must not drop a good source"
post, rejected, sent = write(turn(both, official), verdict(useless=[B], **pages), turn(only), verdict(pages=[GOOGLE]))
assert post["sources"] == official["sources"][:1] and post["claims"] == only["claims"] and kinds(sent) == "WFEF"
post, rejected, sent = write(turn(both, official), verdict(pages=[GOOGLE], failed=[B], useless=[B]), turn(only), verdict(**pages))
assert post["sources"] == official["sources"], "a page that failed to open is not proof against it"

# Code writes the line with the sources, once per publisher, right before the AI disclosure.
own = dict(good, caption="Ukážka.\n\nZdroje: Vymyslený zdroj")
post, rejected, sent = write(turn(found, own), OK)
assert writer.full_caption(TIPS, post).startswith(f"Ukážka.\n\nZdroje: A, B\n\n{TIPS['disclosure']}")
same = dict(good, sources=[dict(s, publisher="Google") for s in good["sources"]])
assert "Zdroje: Google\n" in writer.full_caption(TIPS, same)

# --- News mode ---
assert (NEWS["research_searches"], NEWS["check_searches"], NEWS["max_searches_per_run"], NEWS["max_cost_per_run_usd"]) == (4, 2, 16, 1.0)
days = [(date.fromisoformat(bot.TODAY) - timedelta(days=d)).isoformat() for d in (3, 7)]
post, rejected, sent = write(turn(found, good), OK, news=True)
assert post["topic"] == good["topic"] and kinds(sent) == "WF"
assert days[0] in prompt(sent[0]) and days[0] in prompt(sent[1]) and NEWS["niche"] in prompt(sent[0])

# Nothing in 3 days: once more with 7. Nothing again: no post, and both reasons are kept.
post, rejected, sent = write(turn(found, decline), turn(found, good), OK, news=True)
assert post and kinds(sent) == "WWF" and days[1] in prompt(sent[1]) and days[1] in prompt(sent[2])
post, rejected, sent = write(turn(found, decline), turn(found, decline), news=True)
assert post is None and kinds(sent) == "WW" and [r["reason"] for r in rejected] == ["nothing reliable"] * 2

# Two stories at most, and the second must differ. An old story is refused by its source page.
BLOG = "https://blog.google/products/x"
only = dict(good, sources=[dict(publisher="Google", url=BLOG)], claims=[dict(claim="Tvrdenie G", source_url=BLOG)])
other, wrong = turn(listed(BLOG), opened(BLOG), only), verdict("wrong date", pages=[BLOG])
assert writer._official(NEWS, BLOG) and not writer._official(TIPS, BLOG) and not writer._official(NEWS, GOOGLE)
post, rejected, sent = write(turn(found, good), verdict(pages=[], failed=[A, B]),
                             other, wrong, turn(only), wrong, turn(only), wrong, news=True)
assert post is None and kinds(sent) == "WFWFEFEF" and good["topic"] in prompt(sent[2])
post, rejected, sent = write(turn(found, good), verdict(pages=[], failed=[A, B]), turn(found, good), news=True)
assert post is None and kinds(sent) == "WFW", "a dropped story must not come back in the same run"
old = [dict(topic="Stará téma", sources=[dict(publisher="A", url="https://www.a.com/x?utm_source=q")])]
post, rejected, sent = write(*[turn(found, good)] * 2, news=True, old=old)
assert post is None and kinds(sent) == "WW" and "Stará téma" in prompt(sent[0]) and rejected[0]["reason"] == "already covered"

# News posts are shorter: 3 to 4 slides, 180 characters each, caption 500.
for bad in (dict(good, slides=good["slides"][:1] * 5), dict(good, slides=[dict(title="T", body="x" * 181)] * 3),
            dict(good, caption="x" * 501)):
    post, rejected, sent = write(turn(found, bad), turn(good), OK, news=True)
    assert post and kinds(sent) == "WEF"
    post, rejected, sent = write(turn(found, bad), OK)
    assert post and kinds(sent) == "WF", "tips keep their own limits"

# --- Limits ---
post, rejected, sent = write(turn(found, good, searches=limit - check + 1), news=True)
assert post is None and kinds(sent) == "W" and "web searches" in rejected[0]["reason"]
# 500,000 Sonnet tokens cost $1. The run stops at once, even if that reply was the approval.
post, rejected, sent = write(turn(found, good, tokens=500_000), news=True)
assert post is None and kinds(sent) == "W" and "cost limit" in rejected[0]["reason"]
post, rejected, sent = write(turn(found, good, tokens=490_000), verdict(tokens=90_000, searches=2), news=True)
assert post is None and kinds(sent) == "WF" and "cost limit" in rejected[0]["reason"]
try:
    photos.alt_text(NEWS, good, Image.new("RGB", (9, 9)))
    raise AssertionError("the cost limit must also stop the photo step")
except writer.SkipPost:
    pass
# Searches and Haiku's higher price for long prompts are included.
for tokens, searches, cost in ((100_000, 3, 0.04), (200_000, 0, 0.10)):
    writer.TOTAL.clear()
    writer.count(NEWS, turn(tokens=tokens, searches=searches), CHECKER)
    assert abs(writer.TOTAL["cost"] - cost) < 0.0001
writer.TOTAL.clear()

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
    assert not replies, "the invented source should have forced a second topic"
    assert "description" in str(asked[-1]["output_config"]) and "choice" in str(asked[-2]["output_config"])
    assert asked[-1]["model"] == CHECKER and asked[-1]["messages"][0]["content"][0]["type"] == "image"
    draft = json.loads(bot.FILE.read_text(encoding="utf-8"))
    assert draft["topic"] == bot.TOPICS[1] and not bot.failed_topics(), "a preview must not reorder topics"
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
    assert not bot.failed_topics()

    # In a live run, failed topics go behind the unused ones, and used ones never come back.
    os.environ["LIVE"] = "true"
    replies[:] = [turn(found, decline)] * 2
    bot.create()
    assert not bot.FILE.exists() and bot.failed_topics() == bot.TOPICS[:2]
    assert bot.next_topics(set()) == bot.TOPICS[2:] + bot.TOPICS[:2]
    assert bot.next_topics({bot.TOPICS[2], bot.TOPICS[0]}) == bot.TOPICS[3:] + [bot.TOPICS[1]]
    bot.failed(bot.TOPICS[0])
    assert bot.next_topics(set())[-2:] == [bot.TOPICS[1], bot.TOPICS[0]]

    # When every topic is used, there is a clear warning, no AI call and no post.
    archive = bot.ROOT / "posts" / "2000-01-01" / "post.json"
    archive.parent.mkdir()
    everything, bot.TOPICS = bot.TOPICS, bot.TOPICS[:1]
    archive.write_text(json.dumps({"topic": bot.TOPICS[0]}), encoding="utf-8")
    asked.clear()
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        bot.create()
    assert not asked and not bot.FILE.exists() and "::warning::No post today: every topic" in printed.getvalue()
    bot.TOPICS = everything
    os.environ["LIVE"] = "false"

    # News mode works from start to finish, does not need topics, and shows its own call to action.
    bot.CFG = dict(NEWS, paused=False)
    replies[:] = [turn(found, good), OK, turn({"choice": 1}), SEEN]
    bot.create()
    assert not replies and json.loads(bot.FILE.read_text(encoding="utf-8"))["topic"] == good["topic"]
    bot.FILE.unlink()
    replies[:] = [turn(found, good), OK, turn({"choice": 1}, searches=100)]     # too expensive at the photo step
    bot.create()
    stopped = json.loads((bot.ROOT / "rejected" / f"{bot.TODAY}-stopped.json").read_text(encoding="utf-8"))
    assert not replies and not bot.FILE.exists() and "cost limit" in stopped["reason"] and stopped["draft"]["claims"]
    bot.CFG = dict(TIPS, paused=False)
    accepted.rename(bot.FILE)

    bot.publish()
    assert len(posts) == 1
    saved = json.loads(bot.FILE.read_text(encoding="utf-8"))
    bot.save(dict(saved, instagram_id=None))        # as if the run had died before saving
    bot.publish()
    assert len(posts) == 1, "posted twice"
    assert sum("image_url" in c for c in calls) == saved["images"] == 5

print("ALL TESTS PASSED")
