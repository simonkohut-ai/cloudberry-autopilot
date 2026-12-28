"""Publish a carousel through the official Instagram API (Instagram Login)."""
import os
import time

import requests

HOST = os.environ.get("IG_HOST", "https://graph.instagram.com")


class Instagram:
    def __init__(self, token, version):
        self.base, self.headers = f"{HOST}/{version}", {"Authorization": f"Bearer {token}"}
        self.user = self._call("GET", "me", {"fields": "user_id,username"})["user_id"]

    def _call(self, method, path, params):
        kw = {"params": params} if method == "GET" else {"data": params}
        r = requests.request(method, f"{self.base}/{path}", headers=self.headers, timeout=60, **kw)
        if not r.ok:
            raise RuntimeError(f"Instagram said no to {method} {path} ({r.status_code}): {r.text[:600]}")
        return r.json()

    def _wait(self, container):
        for _ in range(30):
            status = self._call("GET", container, {"fields": "status_code"})["status_code"]
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram could not process an image: {status}")
            time.sleep(10)
        raise RuntimeError("Instagram took too long to process an image")

    def find(self, caption):
        """ID of a recent post with this caption, so a re-run never posts twice."""
        recent = self._call("GET", f"{self.user}/media", {"fields": "id,caption", "limit": 10})
        same = lambda c: " ".join((c or "").split()) == " ".join(caption.split())
        return next((m["id"] for m in recent["data"] if same(m.get("caption"))), None)

    def publish(self, urls, caption, alt_texts):
        found = self.find(caption)
        if found:
            return found
        children = []
        for url, alt in zip(urls, alt_texts):
            c = self._call("POST", f"{self.user}/media",
                           {"image_url": url, "is_carousel_item": "true", "alt_text": alt[:1000]})["id"]
            children.append(c)
        for c in children:
            self._wait(c)
        carousel = self._call("POST", f"{self.user}/media", {
            "media_type": "CAROUSEL", "children": ",".join(children), "caption": caption})["id"]
        self._wait(carousel)
        try:
            return self._call("POST", f"{self.user}/media_publish", {"creation_id": carousel})["id"]
        except (requests.RequestException, RuntimeError):
            time.sleep(20)                      # it may have gone out despite the error
            found = self.find(caption)
            if found:
                return found
            raise


def refresh(token):
    r = requests.get(f"{HOST}/refresh_access_token", timeout=60,
                     params={"grant_type": "ig_refresh_token", "access_token": token})
    if not r.ok:                                # never print the URL: it holds the token
        raise SystemExit(f"Token refresh failed ({r.status_code}): {r.text[:300]}")
    return r.json()["access_token"]
