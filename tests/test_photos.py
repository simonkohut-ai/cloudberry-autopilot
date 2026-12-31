"""Offline tests of the cover photo choice. Pixabay and the AI are simulated."""
import base64
import contextlib
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace as N

from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1]))
import bot
import photos
import writer

CFG = bot.config("news")
WRITER, CHECKER = CFG["writer_model"], CFG["checker_model"]
assert CFG["max_cost_photo_usd"] == 0.03 and photos.CANDIDATES == 12 and photos.GOOD == 4
POST = {"cover_title": "O2 od 31. decembra obmedzí služby", "topic": "Odstávka O2", "photo_searches": ["one", "two", "three"]}
os.environ["PIXABAY_API_KEY"] = "SECRET"
found, searches, asked, replies = {}, [], [], []
picture = io.BytesIO()
Image.new("RGB", (900, 1280), "#88aa77").save(picture, "JPEG")


def get(url, params=None, **k):
    if params:
        searches.append(params["q"])
    ids = found.get(params["q"], []) if params else []
    return N(status_code=200, text="", raise_for_status=lambda: None, content=picture.getvalue(), json=lambda: {"hits": [
        dict(id=i, user=f"U{i}", pageURL=f"https://pixabay.com/{i}", webformatURL="https://pixabay.com/get/w.jpg",
             largeImageURL="https://pixabay.com/get/l.jpg") for i in ids]})


def answer(**k):
    asked.append(k)
    reply = replies.pop(0)
    # What a real call costs: writer_model about 2,200 tokens in, and the output given in the test.
    size = (2200, reply.pop("out", 400)) if k["model"] == WRITER else (5500, 700)
    return N(content=[N(type="text", text=reply.get("raw") or json.dumps(reply))], stop_reason="end_turn",
             usage=N(input_tokens=size[0], output_tokens=size[1], server_tool_use=None))


photos.requests = N(get=get)
photos.anthropic = N(Anthropic=lambda: N(messages=N(create=answer)))


def judged(*items, **k):
    """Each item is a score, or (score, broken rule)."""
    out = []
    for n, item in enumerate(items, 1):
        score, broken = item if isinstance(item, tuple) else (item, None)
        out.append(dict(number=n, shows="x", readable_text=broken == "text", unrelated=broken == "unrelated", reason=f"Reason {n}", score=score))
    return {"photos": out, **k}


def find(*answers, used=(), **hits):
    """Returns (photo or None, searches made, models asked, printed)."""
    found.clear()
    found.update(hits)
    searches.clear()
    asked.clear()
    writer.TOTAL.clear()
    replies[:] = answers
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        img, photo = photos.find(CFG, POST, set(used))
    assert (img is None) == (photo is None) and not replies, "every prepared answer must be used"
    assert "SECRET" not in printed.getvalue()
    return photo, list(searches), [a["model"] for a in asked], printed.getvalue()


def pictures(call):
    return [c for c in call["messages"][0]["content"] if c["type"] == "image"]


# --- checker_model sees up to 12, writer_model the best 3, and the reason and score are kept ---
photo, made, models, printed = find(judged(3, 5, 1, 4, 5, *[2] * 7), judged(4, 5, 3), one=range(1, 31))
assert photo == {"id": 5, "photographer": "U5", "url": "https://pixabay.com/5", "score": 5, "reason": "Reason 2"}
assert made == ["one"] and models == [CHECKER, WRITER] and [len(pictures(a)) for a in asked] == [12, 3]
assert asked[1]["output_config"]["effort"] == "low" and asked[1]["max_tokens"] == photos.REPLY and "effort" not in asked[0]["output_config"]
assert Image.open(io.BytesIO(base64.b64decode(pictures(asked[1])[0]["source"]["data"]))).size == (512, 640)
assert "photo 2: 5/5, Reason 2" in printed
for call in asked:
    text = call["messages"][0]["content"][0]["text"]
    assert POST["cover_title"] in text and "sunset" in text and "screen" in text and "packaging" in text
    assert set(call["output_config"]["format"]["schema"]["properties"]["photos"]["items"]["required"]) >= {"reason", "score", "readable_text", "unrelated"}

# --- text or an unrelated subject is refused by the code, whatever the score, by either model ---
for broken in ("text", "unrelated"):
    photo, made, models, _ = find(judged((5, broken), 4), judged(4), one=[1, 2])
    assert photo["id"] == 2 and len(pictures(asked[1])) == 1
    photo, made, models, _ = find(judged(5, 5), judged((5, broken), 4), one=[1, 2])
    assert photo["id"] == 2 and photo["score"] == 4
    photo, made, models, printed = find(judged((5, broken)), judged(5), judged((5, broken)), judged((5, broken)), one=[1], two=[2], three=[3])
    assert photo is None and models == [CHECKER, CHECKER, WRITER, CHECKER] and "plain CloudBerry cover" in printed

# --- only 4 and 5 are used, otherwise the next search, then the plain cover ---
for low in (1, 2, 3):
    photo, made, models, _ = find(judged(5), judged(low), judged(5), judged(4), one=[1], two=[2], three=[3])
    assert photo["id"] == 2 and made == ["one", "two"]
photo, made, models, printed = find(judged(5), judged(3), judged(2), judged(4), judged(3), one=[1], two=[2], three=[3])
assert photo is None and made == ["one", "two", "three"] and models.count(WRITER) == 2 and "plain CloudBerry cover" in printed
photo, made, _, _ = find(judged(4), judged(5), three=[3])
assert photo["id"] == 3 and made == ["one", "two", "three"], "searches without results cost nothing"
photo, made, models, _ = find(judged(5), judged(3), judged(4), judged(5), one=[1, 2], two=[1, 2, 3], used=[2])
assert photo["id"] == 3 and len(pictures(asked[2])) == 1, "a photo that was refused or used before is not judged again"

# --- numbers and scores that do not exist are ignored ---
strange = {"photos": [dict(judged(5)["photos"][0], number=n, score=score) for n, score in ((0, 5), (-1, 5), (9, 5), (1, 6), (1, 0))]}
photo, _, models, _ = find(strange, judged(5), judged(5), one=[1], two=[2])
assert photo["id"] == 2 and models == [CHECKER, CHECKER, WRITER]

# --- cost: three normal decisions fit into $0.03, and it can never be passed ---
three = [judged(5, 5, 5), judged(3, 3, 3)] * 3
photo, made, models, _ = find(*three, one=[1, 2, 3], two=[4, 5, 6], three=[7, 8, 9])
assert models.count(WRITER) == 3 and photos._writer_cost(CFG) < 0.03 and writer.TOTAL["cost"] - photos._writer_cost(CFG) < 0.004
photo, made, models, printed = find(judged(5), judged(3, out=800), judged(5), judged(3, out=800), one=[1], two=[2], three=[3])
assert photo is None and models.count(WRITER) == 2 and photos._writer_cost(CFG) < 0.03 and "max_cost_photo_usd" in printed
assert photos._final_cost(CFG) < 0.015
# The reserve covers three searches and the description, so the photo cannot stop an approved post.
writer.TOTAL.clear()
writer.TOTAL["cost"] = CFG["max_cost_per_run_usd"] - CFG["reserve_usd"]
found.update(one=[1, 2, 3], two=[4, 5, 6], three=[7, 8, 9])
replies[:] = [judged(5, 5, 5), judged(3, 3, 3)] * 2 + [judged(5, 5, 5), judged(4, 3, 3), {"description": "Muž s balíkom"}]
with contextlib.redirect_stdout(io.StringIO()):
    img, photo = photos.find(CFG, POST, set())
    assert photo["id"] == 7 and photos.alt_text(CFG, POST, img).startswith("Muž s balíkom")

# --- a reply that was cut off or a missing photo never stops the post ---
photo, _, _, printed = find(judged(5), {"raw": "{\"photos\": [{"}, one=[1])
assert photo is None and "plain CloudBerry cover" in printed

print("ALL PHOTO TESTS PASSED")
