"""Find a free Pixabay photo that fits the post. Claude looks at the candidates, chooses, and describes the result."""
import base64
import io
import json
import os

import anthropic
import requests
from PIL import Image, ImageOps

from writer import SkipPost, check_estimate, count

API = "https://pixabay.com/api/"
PROBLEMS = []           # a key that stopped working: the post goes out, but the owner must hear of it
AGENT = {"User-Agent": "cloudberry-autopilot"}
CHOICE = {"type": "object", "additionalProperties": False, "required": ["choice"],
          "properties": {"choice": {"type": "integer"}}}
DESCRIPTION = {"type": "object", "additionalProperties": False, "required": ["description"],
               "properties": {"description": {"type": "string"}}}


def _image(jpeg):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(jpeg).decode()}}


def _look(cfg, content, schema):
    """Ask the checker model about pictures."""
    check_estimate(cfg, cfg["checker_model"], sum(len(c.get("text", "")) for c in content), 4000,
                   sum(c["type"] == "image" for c in content), use_reserve=True)
    r = anthropic.Anthropic().messages.create(
        model=cfg["checker_model"], max_tokens=4000, messages=[{"role": "user", "content": content}],
        output_config={"format": {"type": "json_schema", "schema": schema}})
    count(cfg, r, cfg["checker_model"])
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
    return [p for p in r.json()["hits"] if p["id"] not in used][:8]


def _choose(cfg, post, photos):
    content = [{"type": "text", "text": f"""Choose the cover photo for this Instagram post.

Headline: {post['cover_title']}
About: {post['topic']}

Readers: {cfg['audience']}

It must clearly relate to the topic for these readers, look natural and warm, and show a believable real
place, object or person. Reject stock clichés (handshakes, glowing clouds or
robots), anything that looks
AI-generated, visible brand logos or readable text, anything sad or suggestive, and photos that would make
the person shown look bad next to this headline. The lower half gets covered by text, so the subject
should be in the upper or middle part. Answer with the photo number, or 0 if none is good enough."""}]
    for n, p in enumerate(photos, 1):
        content += [{"type": "text", "text": f"Photo {n}"}, _image(_download(p["webformatURL"]))]
    n = _look(cfg, content, CHOICE)["choice"]
    return photos[n - 1] if 1 <= n <= len(photos) else None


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
        for query in post["photo_searches"][:3]:
            photos = _search(query, key, used)
            best = _choose(cfg, post, photos) if photos else None
            if best:
                raw = _download(best["largeImageURL"])
                img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
                return img, {"id": best["id"], "photographer": best["user"], "url": best["pageURL"]}
        print("::warning::No photo fitted, using the plain CloudBerry cover")
    except SkipPost:            # the cost limit ends the run
        raise
    except Exception as e:      # print only the type: the message could contain the key
        print(f"::warning::Photo step failed ({type(e).__name__}), using the plain CloudBerry cover")
    return None, None
