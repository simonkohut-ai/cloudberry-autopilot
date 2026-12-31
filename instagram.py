"""Publish a carousel through the official Instagram API with Unified Login.

Docs: https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login
"""
import os
import re
import time

import requests

HOST = os.environ.get("IG_HOST", "https://graph.facebook.com")

# Meta's lists, read on 2026-12-31:
# https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/error-codes
# https://developers.facebook.com/docs/graph-api/guides/error-handling/ and .../overview/rate-limiting/
RETRY_SUBCODES = {2207001, 2207003, 2207008, 2207020, 2207027, 2207032, 2207052, 2207053}   # Meta says "try again"
STOP_SUBCODES = {2207006, 2207042, 2207050, 2207051}        # permission, daily limit, restricted account, spam
STOP_CODES = {3, 10, 102, 190, 368, *range(200, 300)}       # token, permissions, policy
RETRY_CODES = {-2, -1, 1, 2, 4, 17, 32, 341, 613, 80001, 80002}     # Meta's side, downloads, rate limits
WAITS = (30, 90, 180, 300)          # seconds before the 4 repeats, 10 minutes together
LAST_START = 15 * 60                # no repeat starts later than this


class InstagramError(RuntimeError):
    """A failed call, in words that are safe to save and show."""
    def __init__(self, call, message, status=None, code=None, subcode=None, temporary=False):
        self.temporary, self.tries = temporary, 1
        self.saved = {"call": call, "status": status, "code": code, "subcode": subcode, "message": message}
        numbers = ", ".join(f"{n} {v}" for n, v in (("HTTP", status), ("code", code), ("subcode", subcode)) if v is not None)
        super().__init__(f"{call} failed{f' ({numbers})' if numbers else ''}: {message}")


def is_temporary(status, code, subcode, transient):
    """May the same call work a little later? Token, permission and content errors never do."""
    if code in STOP_CODES or subcode in STOP_SUBCODES or status == 401:
        return False
    if transient is True or subcode in RETRY_SUBCODES:
        return True
    if 2207000 <= (subcode or 0) <= 2207999:        # any other publishing error is about the content
        return False
    return code in RETRY_CODES or status == 429 or status >= 500


def retry(step):
    """Run step again after temporary errors. It must look for its own earlier result first, as publish does."""
    began = time.monotonic()
    for number, pause in enumerate((*WAITS, None), 1):
        try:
            return step()
        except InstagramError as e:
            e.tries = number
            if not e.temporary or pause is None or time.monotonic() - began > LAST_START:
                raise
            print(f"::warning::Try {number}: {e}. Next try in {pause} seconds.")
            time.sleep(pause)


class Instagram:
    def __init__(self, token, user, version):
        self.token, self.user = token.strip(), user.strip()
        if not self.token or not self.token.isprintable() or " " in self.token:
            raise RuntimeError("IG_ACCESS_TOKEN is missing or contains spaces or line breaks")
        if self.user and not self.user.isdigit():
            raise RuntimeError("IG_USER_ID must be the numeric Instagram account ID")
        self.base, self.headers = f"{HOST}/{version}", {"Authorization": f"Bearer {self.token}"}
        self.carousel = None            # container that an earlier try may already have published

    def _call(self, method, path, params):
        call = f"{method} {re.sub(r'[0-9]{4,}', 'ID', path)}"
        kw = {"params": params} if method == "GET" else {"data": params}
        try:
            r = requests.request(method, f"{self.base}/{path}", headers=self.headers, timeout=60, **kw)
            if r.ok:
                return r.json()
        except requests.RequestException as e:          # no answer, or one that cannot be read
            lost = isinstance(e, (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError,
                                  requests.exceptions.JSONDecodeError))
            raise InstagramError(call, f"no usable answer ({type(e).__name__})", temporary=lost) from None
        try:
            error = r.json()["error"]
        except (ValueError, KeyError, TypeError):
            error = r.text or r.reason
        if not isinstance(error, dict):
            error = {"message": error}
        text = ": ".join(dict.fromkeys(str(error[k]) for k in ("message", "error_user_msg") if error.get(k)))
        raise InstagramError(call, self._clean(text), r.status_code, error.get("code"), error.get("error_subcode"),
                             is_temporary(r.status_code, error.get("code"), error.get("error_subcode"),
                                          error.get("is_transient")))

    def _clean(self, text):
        """One line without the token, which Meta can quote. This text ends up in public files."""
        text = " ".join(str(text).replace(self.token, "***").split())
        return re.sub(r"(access_token=|\bEAA|\bIG[A-Z]{2})[\w%-]{8,}", "***", text)[:300]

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
            answer = self._call("GET", container, {"fields": "status_code,status"})
            status = answer["status_code"]
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):          # "status" then holds one of Meta's subcodes
                subcode = re.search(r"2207\d{3}", str(answer.get("status")))
                subcode = int(subcode[0]) if subcode else None
                raise InstagramError("GET ID", self._clean(f"Instagram could not process an image: {status} {answer.get('status') or ''}"),
                                     200, None, subcode, status == "EXPIRED" or subcode in RETRY_SUBCODES)
            time.sleep(10)
        raise InstagramError("GET ID", "Instagram took too long to process an image", temporary=True)

    def find(self, caption):
        """ID of a recent post with this caption, so a re-run never posts twice."""
        recent = self._call("GET", f"{self.user}/media", {"fields": "id,caption", "limit": 10})
        plain = lambda c: " ".join((c or "").replace("@", "").split())      # Instagram can leave out the @
        same = lambda c: plain(c) == plain(caption)
        return next((m["id"] for m in recent["data"] if same(m.get("caption"))), None)

    def publish(self, urls, caption, alt_texts):
        """Post once. Safe to call again after an error: it never repeats media_publish without looking first."""
        found = self.find(caption)
        if found:
            return found
        if self.carousel:               # an earlier try got as far as media_publish
            status = self._call("GET", self.carousel, {"fields": "status_code"}).get("status_code")
            if status in ("PUBLISHED", "IN_PROGRESS"):
                raise InstagramError("GET ID", f"the post was sent ({status}), but Instagram does not list it yet", temporary=True)
            if status != "FINISHED":
                self.carousel = None
        carousel = self.carousel or self._prepare(urls, caption, alt_texts)
        self.carousel = carousel
        try:
            return self._call("POST", f"{self.user}/media_publish", {"creation_id": carousel})["id"]
        except InstagramError:
            time.sleep(20)                      # it may have gone out despite the error
            try:
                found = self.find(caption)
            except InstagramError:
                found = None                    # the first error is the one to report
            if found:
                return found
            raise

    def _prepare(self, urls, caption, alt_texts):
        """Upload everything. Nothing is visible on Instagram yet."""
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
        return carousel
