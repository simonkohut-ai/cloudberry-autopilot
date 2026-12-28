"""Find a free Pixabay photo that fits the post. Claude looks at the candidates and chooses."""
import base64
import io
import json
import os

import anthropic
import requests
from PIL import Image, ImageOps

from writer import count

API = "https://pixabay.com/api/"
AGENT = {"User-Agent": "cloudberry-autopilot"}
CHOICE = {"type": "object", "additionalProperties": False, "required": ["choice"],
          "properties": {"choice": {"type": "integer"}}}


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
    r.raise_for_status()
    return [p for p in r.json()["hits"] if p["id"] not in used][:8]


def _choose(cfg, post, photos):
    content = [{"type": "text", "text": f"""Choose the cover photo for this Instagram post.

Headline: {post['cover_title']}
About: {post['topic']}

It must clearly relate to the topic for a small-business owner, look natural and warm, and show a
believable real place, object or person at work. Reject stock clichés (handshakes, glowing clouds or
robots), anything that looks
AI-generated, visible brand logos or readable text, anything sad or suggestive, and photos that would make
the person shown look bad next to this headline. The lower half gets covered by text, so the subject
should be in the upper or middle part. Answer with the photo number, or 0 if none is good enough."""}]
    for n, p in enumerate(photos, 1):
        data = base64.b64encode(_download(p["webformatURL"])).decode()
        content += [{"type": "text", "text": f"Photo {n}"},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}]
    r = anthropic.Anthropic().messages.create(
        model=cfg["model"], max_tokens=4000, messages=[{"role": "user", "content": content}],
        output_config={"format": {"type": "json_schema", "schema": CHOICE}})
    count(r)
    n = json.loads([b.text for b in r.content if b.type == "text"][-1])["choice"]
    return photos[n - 1] if 1 <= n <= len(photos) else None


def find(cfg, post, used):
    """Return (image, credit) or (None, None). A missing photo never stops the post."""
    key = os.environ.get("PIXABAY_API_KEY")
    if not key or not cfg["cover_photo"]:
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
    except Exception as e:      # print only the type: the message could contain the key
        print(f"::warning::Photo step failed ({type(e).__name__}), using the plain CloudBerry cover")
    return None, None
