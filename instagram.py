"""Publish a carousel through the official Instagram API with Unified Login.

Docs: https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login
"""
import os
import time

import requests

HOST = os.environ.get("IG_HOST", "https://graph.facebook.com")


class Instagram:
    def __init__(self, token, user, version):
        self.token, self.user = token.strip(), user.strip()
        if not self.token or not self.token.isprintable() or " " in self.token:
            raise RuntimeError("IG_ACCESS_TOKEN is missing or contains spaces or line breaks")
        if self.user and not self.user.isdigit():
            raise RuntimeError("IG_USER_ID must be the numeric Instagram account ID")
        self.base, self.headers = f"{HOST}/{version}", {"Authorization": f"Bearer {self.token}"}

    def _call(self, method, path, params):
        kw = {"params": params} if method == "GET" else {"data": params}
        r = requests.request(method, f"{self.base}/{path}", headers=self.headers, timeout=60, **kw)
        if not r.ok:
            raise RuntimeError(f"Instagram said no to {method} {path} ({r.status_code}): "
                               + r.text.replace(self.token, "***")[:600])       # Meta can quote a bad token
        return r.json()

    def check(self, username):
        """Read-only. Make sure this is the right account and return its name."""
        if not self.user:
            # With this kind of token, /me is a system user, so Meta lists the accounts it may use separately.
            shared = self._call("GET", "me/assigned_instagram_accounts", {"fields": "id,username"})["data"]
            own = next((a["id"] for a in shared if a.get("username") == username), None)
            raise RuntimeError(f"IG_USER_ID is not set. The ID of {username} is {own}" if own else
                               f"IG_USER_ID is not set, and the token gives no access to {username}")
        name = self._call("GET", self.user, {"fields": "username"}).get("username")
        if name != username:
            raise RuntimeError(f"IG_USER_ID belongs to {name}, not to {username}")
        return name

    def remaining(self):
        """Read-only. Return (posts left, posts allowed) for the last 24 hours."""
        limit = self._call("GET", f"{self.user}/content_publishing_limit", {"fields": "config,quota_usage"})["data"][0]
        total = limit["config"]["quota_total"]
        return total - limit["quota_usage"], total

    def latest(self):
        """Read-only. Return the newest post, or None."""
        newest = self._call("GET", f"{self.user}/media", {
            "fields": "id,caption,permalink,timestamp,media_type,children{id}", "limit": 1})["data"]
        if not newest:
            return None
        try:
            label = self._call("GET", newest[0]["id"], {"fields": "is_ai_generated"}).get("is_ai_generated")
        except RuntimeError as e:
            label = str(e)
        return {**newest[0], "is_ai_generated": label}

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
        plain = lambda c: " ".join((c or "").replace("@", "").split())      # Instagram can leave out the @
        same = lambda c: plain(c) == plain(caption)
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
            "media_type": "CAROUSEL", "children": ",".join(children), "caption": caption,
            "is_ai_generated": "true"})["id"]                   # only here: Meta refuses it on the children
        self._wait(carousel)
        try:
            return self._call("POST", f"{self.user}/media_publish", {"creation_id": carousel})["id"]
        except (requests.RequestException, RuntimeError):
            time.sleep(20)                      # it may have gone out despite the error
            found = self.find(caption)
            if found:
                return found
            raise
