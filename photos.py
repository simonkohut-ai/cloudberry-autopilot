"""Find a free Pixabay photo that fits the post. Claude looks at the candidates, chooses, and describes the result.

checker_model sorts out the 12 candidates of a search, writer_model scores the best 3 and decides. The rules on text,
subject and score are applied here in code. If nothing fits, the plain CloudBerry cover is used."""
import base64
import io
import json
import os

import anthropic
import requests
from PIL import Image, ImageOps

from writer import TOTAL, SkipPost, check_estimate, count

API = "https://pixabay.com/api/"
PROBLEMS = []           # a key that stopped working: the post goes out, but the owner must hear of it
AGENT = {"User-Agent": "cloudberry-autopilot"}
CANDIDATES, FINALISTS = 12, 3
GOOD = 4                # lowest score, of 5, that may become a cover
SEEN_SIZE = (512, 640)  # what writer_model sees: the photo cropped like the cover, about 440 tokens
REPLY = 800             # longest reply of writer_model, its thinking included
FIELDS = {"number": {"type": "integer"}, "shows": {"type": "string"}, "readable_text": {"type": "boolean"},
          "unrelated": {"type": "boolean"}, "reason": {"type": "string"}, "score": {"type": "integer"}}
SCORES = {"type": "object", "additionalProperties": False, "required": ["photos"], "properties": {"photos": {
    "type": "array", "items": {"type": "object", "additionalProperties": False, "required": list(FIELDS), "properties": FIELDS}}}}
DESCRIPTION = {"type": "object", "additionalProperties": False, "required": ["description"],
               "properties": {"description": {"type": "string"}}}


def _image(jpeg):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(jpeg).decode()}}


def _look(cfg, content, schema, model=None, reply=4000, **options):
    """Ask a model about pictures, the checker model if none is named."""
    model = model or cfg["checker_model"]
    check_estimate(cfg, model, sum(len(c.get("text", "")) for c in content), reply,
                   sum(c["type"] == "image" for c in content), use_reserve=True)
    r = anthropic.Anthropic().messages.create(
        model=model, max_tokens=reply, messages=[{"role": "user", "content": content}],
        output_config={"format": {"type": "json_schema", "schema": schema}, **options})
    count(cfg, r, model)
    return json.loads([b.text for b in r.content if b.type == "text"][-1])


def _download(url):
    if not url.startswith(("https://pixabay.com/get/", "https://cdn.pixabay.com/")):
        raise ValueError("unexpected image address")
    r = requests.get(url, headers=AGENT, timeout=60)
    r.raise_for_status()
    return r.content


def _search(query, key, used):
    r = requests.get(API, headers=AGENT, timeout=60, params={
        "key": key, "q": query[:100], "image_type": "photo", "orientation": "vertical",
        "safesearch": "true", "min_height": 1280, "per_page": 20})
    if r.status_code in (401, 403) or (r.status_code == 400 and "API key" in r.text):
        PROBLEMS.append("the Pixabay API key does not work")
    r.raise_for_status()
    return [p for p in r.json()["hits"] if p["id"] not in used][:CANDIDATES]


def _score(cfg, post, pictures, **ask):
    """Return the judgements on these pictures, best first, without those that break a fixed rule."""
    content = [{"type": "text", "text": f"""Judge each photo as the cover of this Instagram post.

Headline on the cover: {post['cover_title']}
The story: {post['topic']}

Readers: {cfg['audience']}

Most people see only the photo and the headline, for one second. Ask yourself for each photo: would they understand
at once why this photo is next to this headline? Judge what the photo mainly shows, not a detail. A phone in the
picture is not enough: someone photographing a sunset has nothing to do with an outage at a mobile operator.

For each photo give:
- shows: its main subject, in a few words.
- readable_text: true if there is any writing in it, also small, blurred or cut off: letters or words on a screen,
  sign, label, packaging, clothing or page, an app or web page on a display, or a brand logo.
- unrelated: true if the main subject has nothing to do with the story.
- reason: why it fits or not, in English, at most 15 words.
- score: 5 = clearly shows what the headline is about, 4 = fits and makes sense at once, 3 = only a loose link,
  2 = poor, 1 = wrong. Be strict. If you hesitate between two scores, give the lower one.

A 4 or 5 must also look natural and warm and show a believable real place, object or person. Give at most 2 to stock
clichés (handshakes, glowing clouds or robots), anything that looks AI-generated, anything sad or suggestive, and
photos that would make the person shown look bad next to this headline. The lower half gets covered by text, so
the subject should be in the upper or middle part."""}]
    for n, jpeg in enumerate(pictures, 1):
        content += [{"type": "text", "text": f"Photo {n}"}, _image(jpeg)]
    judged = {}
    for j in _look(cfg, content, SCORES, **ask)["photos"]:
        if 1 <= j["number"] <= len(pictures) and 1 <= j["score"] <= 5:
            judged.setdefault(j["number"], j)
    for n, j in sorted(judged.items()):
        print(f"  photo {n}: {j['score']}/5{', text' if j['readable_text'] else ''}{', unrelated' if j['unrelated'] else ''}, "
              f"{' '.join(j['reason'].split())[:200]}")
    fine = [j for j in judged.values() if not j["readable_text"] and not j["unrelated"]]
    return sorted(fine, key=lambda j: (-j["score"], j["number"]))


def _open(raw):
    return ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")


def _as_cover(img):
    """The part of the photo that will be on the cover, small."""
    jpeg = io.BytesIO()
    ImageOps.fit(img, SEEN_SIZE, Image.Resampling.LANCZOS, centering=(0.5, 0.4)).save(jpeg, "JPEG", quality=90)
    return jpeg.getvalue()


def _writer_cost(cfg):
    """What writer_model has cost in this run so far."""
    model = cfg["writer_model"]
    return (TOTAL[model, "in"] * cfg["prices"][model]["input"] + TOTAL[model, "out"] * cfg["prices"][model]["output"]) / 1e6


def _final_cost(cfg):
    """The most that one more decision by writer_model can cost: pictures, instructions and the longest reply."""
    price = cfg["prices"][cfg["writer_model"]]
    return ((FINALISTS * 440 + 1000) * price["input"] + REPLY * price["output"]) / 1e6


def _choose(cfg, post, photos):
    """Return (photo, image, judgement) or None."""
    print(f"  {len(photos)} photos, first look:")
    good = [j for j in _score(cfg, post, [_download(p["webformatURL"]) for p in photos]) if j["score"] >= GOOD - 1]
    finalists = [photos[j["number"] - 1] for j in good[:FINALISTS]]
    if not finalists:
        return None
    images = [_open(_download(p["largeImageURL"])) for p in finalists]
    print(f"  best {len(finalists)}, decision:")
    best = _score(cfg, post, [_as_cover(i) for i in images], model=cfg["writer_model"], reply=REPLY, effort="low")
    if not best or best[0]["score"] < GOOD:
        return None
    n = best[0]["number"] - 1
    return finalists[n], images[n], best[0]


def alt_text(cfg, post, img):
    """One sentence for screen readers, written once the real cover is known."""
    title = f"s nadpisom: {post['cover_title'].rstrip('.')}."
    if img is None:
        return f"Titulná grafika CloudBerry {title}"
    try:
        small, jpeg = img.copy(), io.BytesIO()
        small.thumbnail((1000, 1000))
        small.save(jpeg, "JPEG")
        seen = _look(cfg, [_image(jpeg.getvalue()), {"type": "text", "text": f"""Describe this photo in {cfg['language']} for a blind
reader, as one phrase of at most 150 characters without a full stop, starting with a capital letter.
Say only what is visible: people, place, objects, activity. Never identify or name a person, and do not
guess age, origin, health or feelings. Correct grammar and diacritics. No introduction such as "photo of"."""}],
                     DESCRIPTION)["description"].strip().rstrip(".")
        if seen:
            return f"{seen[:300]}, {title}"
    except SkipPost:            # the cost limit ends the run
        raise
    except Exception as e:
        print(f"::warning::Alt text step failed ({type(e).__name__}), using a general description")
    return f"Fotografia na titulnej strane {title}"


def find(cfg, post, used):
    """Return (image, credit) or (None, None). A missing photo never stops the post."""
    key = os.environ.get("PIXABAY_API_KEY")
    if not cfg["cover_photo"]:
        return None, None
    if not key:
        PROBLEMS.append("the Pixabay API key is missing")
        return None, None
    try:
        seen, start = set(used), _writer_cost(cfg)
        for query in post["photo_searches"][:3]:
            spent = _writer_cost(cfg) - start
            if spent + _final_cost(cfg) > cfg["max_cost_photo_usd"]:
                print(f"::warning::Photo choice stopped at ${spent:.3f}, another search could pass max_cost_photo_usd")
                break
            print(f"  photo search: {query}")
            photos = _search(query, key, seen)
            seen.update(p["id"] for p in photos)
            best = _choose(cfg, post, photos) if photos else None
            if best:
                photo, img, why = best
                return img, {"id": photo["id"], "photographer": photo["user"], "url": photo["pageURL"],
                             "score": why["score"], "reason": " ".join(why["reason"].split())[:200]}
        print("::warning::No photo fitted, using the plain CloudBerry cover")
    except SkipPost:            # the cost limit ends the run
        raise
    except Exception as e:      # print only the type: the message could contain the key
        print(f"::warning::Photo step failed ({type(e).__name__}), using the plain CloudBerry cover")
    return None, None
